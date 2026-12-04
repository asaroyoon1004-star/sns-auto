"""One-time: connect TikTok and save the three keys straight into this repo's GitHub Actions secrets.

    gh auth login            # once, if the GitHub CLI isn't signed in yet
    python -m sns.auth_tiktok

It asks for the app's Client key and Client secret (typing is hidden; or set TIKTOK_CLIENT_KEY /
TIKTOK_CLIENT_SECRET), opens TikTok's allow page in the browser, takes the URL you land on after allowing,
and stores TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET and TIKTOK_REFRESH_TOKEN with `gh secret set`.
No key or token is printed. `--print` prints the refresh token instead of saving (when gh can't be used).

App setup (developers.tiktok.com): Login Kit + Content Posting API (Upload to inbox), scopes user.info.basic,
user.info.stats, video.upload, video.list, redirect URI https://<owner>.github.io/sns-auto/ (TIKTOK_REDIRECT
overrides the default derived from the repo).

video.publish (Direct Post) is not requested: TikTok's audit does not approve tools that post only to the
operator's own account (2026-12-02 rejection). If TikTok refuses a scope, the script asks again with fewer
scopes (see SCOPE_FALLBACKS); TIKTOK_SCOPES pins an exact list instead.
"""
import argparse
import getpass
import os
import re
import secrets
import shutil
import subprocess
import sys
import urllib.parse
import webbrowser

import requests

DEFAULT_SCOPES = "user.info.basic,user.info.stats,video.upload,video.list"
SCOPE_FALLBACKS = [DEFAULT_SCOPES, "user.info.basic,video.upload,video.list", "user.info.basic,video.upload"]
SECRET_NAMES = ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REFRESH_TOKEN")
AUTHORIZE = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN = "https://open.tiktokapis.com/v2/oauth/token/"


def scopes():
    raw = os.environ.get("TIKTOK_SCOPES") or DEFAULT_SCOPES
    return ",".join(x.strip() for x in raw.split(",") if x.strip())


def scope_attempts():
    """Scope lists to try in order: the pinned one only, or the default and then smaller ones."""
    if os.environ.get("TIKTOK_SCOPES"):
        return [scopes()]
    return list(SCOPE_FALLBACKS)


def repo_from_remote(url):
    """'owner/name' from a GitHub remote URL (https or ssh), else None."""
    m = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", (url or "").strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def detect_repo():
    if os.environ.get("GITHUB_REPO"):
        return os.environ["GITHUB_REPO"]
    try:
        url = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        url = ""
    return repo_from_remote(url)


def default_redirect(repo):
    owner, name = repo.split("/", 1)
    return f"https://{owner.lower()}.github.io/{name}/"


def parse_redirect(raw):
    """Return ('code', value) or ('error', message) from the URL TikTok sent the browser to."""
    params = urllib.parse.parse_qs(urllib.parse.urlparse(raw.strip()).query)
    if params.get("code"):
        return "code", params["code"][0]
    err = (params.get("error_description") or params.get("error") or ["no code in the URL"])[0]
    return "error", err


def is_scope_error(message):
    return "scope" in (message or "").lower()


def gh_ready():
    """None if `gh` can set secrets here, else a message saying what to do."""
    if not shutil.which("gh"):
        return ("GitHub CLI (gh) が見つかりません。https://cli.github.com からインストールして "
                "`gh auth login` を済ませてから、もう一度実行してください。")
    r = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True)
    if r.returncode != 0:
        return "GitHub CLI にログインしていません。`gh auth login` を実行してから、もう一度実行してください。"
    return None


def set_secret(repo, name, value, run=subprocess.run):
    # The value goes through stdin, never the command line, so it doesn't show in the process list or logs.
    r = run(["gh", "secret", "set", name, "--repo", repo], input=value, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"{name} を保存できませんでした: {(r.stderr or '').strip()[:300]}")


def ask(name, label, hidden):
    v = os.environ.get(name)
    if v:
        return v.strip()
    prompt = f"{label}（入力は表示されません）: " if hidden else f"{label}: "
    v = (getpass.getpass(prompt) if hidden else input(prompt)).strip()
    if not v:
        raise SystemExit(f"{label} が空です。")
    return v


def authorize_url(key, redirect, scope, state):
    return AUTHORIZE + "?" + urllib.parse.urlencode({"client_key": key, "scope": scope, "response_type": "code",
                                                     "redirect_uri": redirect, "state": state})


def get_code(key, redirect, read=input, open_url=webbrowser.open):
    """Run the allow step, retrying with fewer scopes if TikTok refuses one. Returns (code, scope)."""
    attempts = scope_attempts()
    for i, scope in enumerate(attempts):
        url = authorize_url(key, redirect, scope, secrets.token_hex(8))
        print(f"\nブラウザでTikTokの許可画面を開きます（権限: {scope}）。開かないときは下のURLを開いてください。\n{url}\n")
        open_url(url)
        kind, value = parse_redirect(read("許可したあとに表示されたページのURLを、アドレスバーからまるごと貼り付けてください: "))
        if kind == "code":
            return value, scope
        if is_scope_error(value) and i + 1 < len(attempts):
            print(f"TikTokが権限を受け付けませんでした（{value}）。権限を減らしてもう一度開きます。")
            continue
        raise SystemExit(f"TikTokから許可コードが返りませんでした: {value}")
    raise SystemExit("TikTokから許可コードが返りませんでした。")


def exchange(key, secret, code, redirect, post=requests.post):
    r = post(TOKEN, data={"client_key": key, "client_secret": secret, "code": code,
                          "grant_type": "authorization_code", "redirect_uri": redirect},
             headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
    j = r.json()
    if "refresh_token" not in j:
        # Only the error fields: never echo the whole response.
        raise SystemExit(f"トークンの取得に失敗しました: {j.get('error', '')} {j.get('error_description', '')}".strip())
    return j


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--print", dest="print_only", action="store_true",
                    help="GitHubに保存せず、リフレッシュトークンを画面に表示する")
    a = ap.parse_args(argv)

    repo = detect_repo()
    if not a.print_only:
        problem = gh_ready()
        if problem:
            raise SystemExit(problem)
        if not repo:
            repo = input("GitHubのリポジトリ（例: yourname/sns-auto）: ").strip()
        print(f"保存先: {repo} の Actions secrets")

    key = ask("TIKTOK_CLIENT_KEY", "TikTokアプリの Client key", hidden=True)
    secret = ask("TIKTOK_CLIENT_SECRET", "TikTokアプリの Client secret", hidden=True)
    redirect = os.environ.get("TIKTOK_REDIRECT") or (default_redirect(repo) if repo else
                                                     input("Redirect URI（アプリに登録したもの）: ").strip())

    code, scope = get_code(key, redirect)
    tok = exchange(key, secret, code, redirect)
    granted = tok.get("scope", scope)

    if a.print_only:
        print("\nTIKTOK_REFRESH_TOKEN =", tok["refresh_token"])
    else:
        for name, value in zip(SECRET_NAMES, (key, secret, tok["refresh_token"])):
            set_secret(repo, name, value)
        print(f"\n完了: {', '.join(SECRET_NAMES)} を {repo} に保存しました。")
    print("許可された権限:", granted)
    if "video.upload" not in granted:
        print("注意: video.upload が許可されていないため、下書きを送れません。アプリ画面の権限を確認してください。",
              file=sys.stderr)


if __name__ == "__main__":
    main()
