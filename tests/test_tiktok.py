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


if __name__ == "__main__":
    unittest.main()
