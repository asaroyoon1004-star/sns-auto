"""One-time: get a TikTok refresh token.

1. developers.tiktok.com: create an app, add Login Kit + Content Posting API (Upload to inbox),
   scopes user.info.basic, user.info.stats, video.upload, video.list, redirect URI e.g. https://<you>.github.io/sns-auto/
2. TIKTOK_CLIENT_KEY=... TIKTOK_CLIENT_SECRET=... TIKTOK_REDIRECT=... python -m sns.auth_tiktok
3. Open the URL, allow, paste the redirected URL.

video.publish (Direct Post) is not requested: TikTok's audit does not approve tools that post only to the
operator's own account (2026-12-02 rejection), and asking for a scope the app was not approved for makes the
authorization fail. If TikTok still says a scope is not authorized, set TIKTOK_SCOPES to exactly the scopes the
app page lists as approved, e.g. TIKTOK_SCOPES="user.info.basic,video.upload".
"""
import os
import secrets
import urllib.parse

import requests

DEFAULT_SCOPES = "user.info.basic,user.info.stats,video.upload,video.list"


def scopes():
    raw = os.environ.get("TIKTOK_SCOPES") or DEFAULT_SCOPES
    return ",".join(x.strip() for x in raw.split(",") if x.strip())


def main():
    key, secret, redirect = os.environ["TIKTOK_CLIENT_KEY"], os.environ["TIKTOK_CLIENT_SECRET"], os.environ["TIKTOK_REDIRECT"]
    q = urllib.parse.urlencode({"client_key": key, "scope": scopes(),
                                "response_type": "code", "redirect_uri": redirect, "state": secrets.token_hex(8)})
    print("Open this URL and allow access:\n", "https://www.tiktok.com/v2/auth/authorize/?" + q)
    raw = input("Paste the full redirected URL: ").strip()
    params = urllib.parse.parse_qs(urllib.parse.urlparse(raw).query)
    if "code" not in params:
        err = params.get("error_description", params.get("error", ["no code in the URL"]))[0]
        raise SystemExit(f"TikTok did not return a code: {err}\n"
                         "If it mentions a scope, set TIKTOK_SCOPES to the scopes approved on the app page and run again.")
    code = params["code"][0]
    r = requests.post("https://open.tiktokapis.com/v2/oauth/token/", data={
        "client_key": key, "client_secret": secret, "code": code, "grant_type": "authorization_code",
        "redirect_uri": redirect}, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
    j = r.json()
    if "refresh_token" not in j:
        raise SystemExit(f"TikTok token exchange failed: {j}")
    print("\nTIKTOK_REFRESH_TOKEN =", j["refresh_token"])
    print("Granted scopes:", j.get("scope", "?"))


if __name__ == "__main__":
    main()
