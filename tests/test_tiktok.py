import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sns import auth_tiktok, upload_tiktok


class Scopes(unittest.TestCase):
    def test_default_does_not_ask_for_direct_post(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TIKTOK_SCOPES", None)
            self.assertNotIn("video.publish", auth_tiktok.scopes())
            self.assertIn("video.upload", auth_tiktok.scopes())

    def test_override(self):
        with mock.patch.dict(os.environ, {"TIKTOK_SCOPES": " user.info.basic , video.upload "}):
            self.assertEqual(auth_tiktok.scopes(), "user.info.basic,video.upload")


class DraftCaptions(unittest.TestCase):
    def test_newest_first_and_capped(self):
        with tempfile.TemporaryDirectory() as t:
            path, summary = Path(t) / "drafts.md", Path(t) / "summary.md"
            for i in range(upload_tiktok.DRAFTS_KEEP + 3):
                upload_tiktok.note_draft(f"v{i:02d}", f"cap {i} #お金の知識", path=path, summary=str(summary))
            text = path.read_text(encoding="utf-8")
            self.assertTrue(text.startswith(upload_tiktok.DRAFTS_HEADER))
            names = [line[3:] for line in text.splitlines() if line.startswith("## ")]
            self.assertEqual(len(names), upload_tiktok.DRAFTS_KEEP)
            self.assertEqual(names[0], f"v{upload_tiktok.DRAFTS_KEEP + 2:02d}")
            self.assertIn("cap 32 #お金の知識", text)
            self.assertNotIn("cap 0 ", text)
            self.assertIn("cap 32 #お金の知識", summary.read_text(encoding="utf-8"))

    def test_caption_marks_pr(self):
        c = upload_tiktok.caption({"hook": "電気代は会社で変わる", "hashtags": ["節約"], "affiliate": "enechange"})
        self.assertTrue(c.startswith("【PR】電気代は会社で変わる"))
        self.assertIn("#お金の知識", c)


class OneShotAuth(unittest.TestCase):
    def test_repo_from_remote(self):
        self.assertEqual(auth_tiktok.repo_from_remote("https://github.com/me/sns-auto.git\n"), "me/sns-auto")
        self.assertEqual(auth_tiktok.repo_from_remote("git@github.com:me/sns-auto.git"), "me/sns-auto")
        self.assertEqual(auth_tiktok.repo_from_remote("https://github.com/me/sns-auto"), "me/sns-auto")
        self.assertIsNone(auth_tiktok.repo_from_remote("https://gitlab.com/me/x.git"))

    def test_default_redirect(self):
        self.assertEqual(auth_tiktok.default_redirect("Me-Star/sns-auto"), "https://me-star.github.io/sns-auto/")

    def test_parse_redirect(self):
        self.assertEqual(auth_tiktok.parse_redirect("https://x.github.io/sns-auto/?code=abc&scopes=a&state=1"),
                         ("code", "abc"))
        kind, msg = auth_tiktok.parse_redirect("https://x.github.io/sns-auto/?error=invalid_scope&error_description=scope+not+authorized")
        self.assertEqual(kind, "error")
        self.assertTrue(auth_tiktok.is_scope_error(msg))

    def test_scope_fallback_retries_with_fewer_scopes(self):
        answers = iter(["https://x/?error=invalid_scope", "https://x/?code=ok"])
        opened = []
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TIKTOK_SCOPES", None)
            with mock.patch("builtins.print"):
                code, scope = auth_tiktok.get_code("k", "https://x/", read=lambda _: next(answers),
                                                   open_url=opened.append)
        self.assertEqual(code, "ok")
        self.assertEqual(scope, auth_tiktok.SCOPE_FALLBACKS[1])
        self.assertEqual(len(opened), 2)
        self.assertTrue(all("video.publish" not in u for u in opened))

    def test_pinned_scopes_do_not_fall_back(self):
        with mock.patch.dict(os.environ, {"TIKTOK_SCOPES": "user.info.basic,video.upload"}):
            with mock.patch("builtins.print"), self.assertRaises(SystemExit):
                auth_tiktok.get_code("k", "https://x/", read=lambda _: "https://x/?error=invalid_scope",
                                     open_url=lambda u: None)

    def test_secret_goes_through_stdin_not_args(self):
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw))
            return mock.Mock(returncode=0, stderr="")
        auth_tiktok.set_secret("me/sns-auto", "TIKTOK_REFRESH_TOKEN", "s3cret-value", run=run)
        cmd, kw = calls[0]
        self.assertEqual(cmd, ["gh", "secret", "set", "TIKTOK_REFRESH_TOKEN", "--repo", "me/sns-auto"])
        self.assertNotIn("s3cret-value", " ".join(cmd))
        self.assertEqual(kw["input"], "s3cret-value")

    def test_failed_save_does_not_echo_value(self):
        run = lambda cmd, **kw: mock.Mock(returncode=1, stderr="HTTP 404")
        with self.assertRaises(SystemExit) as cm:
            auth_tiktok.set_secret("me/sns-auto", "TIKTOK_CLIENT_SECRET", "s3cret-value", run=run)
        self.assertNotIn("s3cret-value", str(cm.exception))

    def test_exchange_error_does_not_echo_response(self):
        post = lambda *a, **kw: mock.Mock(json=lambda: {"error": "invalid_grant", "error_description": "bad code",
                                                         "echo": "s3cret-value"})
        with self.assertRaises(SystemExit) as cm:
            auth_tiktok.exchange("k", "s3cret-value", "c", "https://x/", post=post)
        self.assertIn("invalid_grant", str(cm.exception))
        self.assertNotIn("s3cret-value", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
