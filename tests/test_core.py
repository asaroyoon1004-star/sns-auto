"""Unit tests for the pure logic and the file-handling paths that have broken or could break.

Run from the project root:  python -m unittest discover -s tests -v
No network, no API keys, no ffmpeg needed. Anything that would touch real data/ is redirected to a temp dir.
"""
import csv
import json
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from sns import analytics, landing, pipeline, revenue_model, upload_tiktok, upload_youtube
from sns.render import split_chunks, wrap
from sns.tts import _edge_rate
from sns.common import ROOT



def good_script(**over):
    s = {
        "title": "72の法則",
        "hook": "お金が2倍になるまで何年かかるか、知っていますか？",
        "hook_type": "疑問",
        "lines": ["答えはとても簡単な計算で出せます。"] * 6,
        "cta": "保存して後で見返してください。",
        "hashtags": ["お金", "節約", "投資", "豆知識"],
        "affiliate": None,
        "fact_check_notes": "金融庁",
        "category": "fixed_cost",
    }
    s.update(over)
    return s


class TextLayoutTests(unittest.TestCase):
    def test_split_chunks_keeps_all_text(self):
        text = "お金の話をします、今日は三つだけ。まず固定費を見直しましょう！"
        chunks = split_chunks(text)
        self.assertEqual("".join(chunks), text)
        self.assertGreater(len(chunks), 1)

    def test_split_chunks_never_empty(self):
        self.assertEqual(split_chunks("はい"), ["はい"])

    def test_edge_rate_formats_signed_percent(self):
        self.assertEqual(_edge_rate("+12%", 1.0), "+12%")
        self.assertEqual(_edge_rate("+0%", 0.9), "-10%")
        self.assertEqual(_edge_rate(None, 1.0), "+0%")

    def test_wrap_respects_width(self):
        from PIL import ImageFont
        from sns.render import _font
        font = _font(80)
        rows = wrap("あ" * 60, font, 500)
        self.assertGreater(len(rows), 1)
        self.assertTrue(all(font.getlength(r) <= 500 for r in rows))


class ChannelHelperTests(unittest.TestCase):
    def test_tiktok_source_info_covers_whole_file(self):
        size = 25 * 1024 * 1024
        src, chunk, count = upload_tiktok._source_info(size)
        self.assertEqual(src["video_size"], size)
        self.assertEqual(count * chunk <= size, True)
        self.assertGreaterEqual(count, 1)

    def test_tiktok_caption_has_pr_and_dedupes_tags(self):
        s = good_script(hashtags=["お金", "お金"], affiliate="furusato")
        cap = upload_tiktok.caption(s)
        self.assertTrue(cap.startswith("【PR】"))
        self.assertEqual(cap.split().count("#お金"), 1)

    def test_youtube_metadata_discloses_synthetic_and_pr(self):
        s = good_script(affiliate="furusato")
        title, desc, tags = upload_youtube.build_metadata({}, s)
        self.assertIn("PR", desc)
        self.assertIn("AI音声", desc)
        self.assertTrue(desc.endswith("#Shorts"))
        self.assertLessEqual(len(title), 95)

    def test_youtube_title_falls_back_when_too_long(self):
        s = good_script(title="あ" * 90)
        title, _, _ = upload_youtube.build_metadata({}, s)
        self.assertEqual(title, s["title"])


class AudioTests(unittest.TestCase):
    def test_build_audio_pads_to_minimum_length(self):
        from sns.render import build_audio
        with tempfile.TemporaryDirectory() as d:
            parts = []
            for i in range(2):
                p = os.path.join(d, f"s{i}.wav")
                with wave.open(p, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(8000)
                    w.writeframes((b"\x10\x27" * 800) * (i + 1))  # loud enough to survive trimming
                parts.append(p)
            out = os.path.join(d, "voice.wav")
            durations = build_audio(parts, out, pause=0.1, min_total=5.0)
            self.assertGreaterEqual(sum(durations), 5.0 - 1e-6)
            with wave.open(out) as w:
                self.assertEqual(w.getframerate(), 8000)


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.queue = Path(self.tmp.name) / "queue"
        self.queue.mkdir()
        for pt in (mock.patch.object(pipeline, "QUEUE", self.queue),
                   mock.patch.object(pipeline.products, "get", return_value=None),
                   mock.patch.object(upload_tiktok, "note_draft")):
            pt.start()
            self.addCleanup(pt.stop)

    def make_item(self, name, status="rendered", video=True):
        d = self.queue / name
        d.mkdir()
        (d / "script.json").write_text(json.dumps(good_script()), encoding="utf-8")
        (d / "meta.json").write_text(json.dumps({"status": status, "uploads": []}), encoding="utf-8")
        if video:
            (d / "video.mp4").write_bytes(b"fake")
        return d

    def cfg(self):
        return {"upload": {"youtube": {"enabled": True}, "tiktok": {"enabled": True, "mode": "inbox"}}}

    def run_publish(self, yt_fn, tt_fn):
        with mock.patch.object(upload_youtube, "configured", return_value=True), \
             mock.patch.object(upload_tiktok, "configured", return_value=True), \
             mock.patch.object(upload_youtube, "upload", side_effect=yt_fn), \
             mock.patch.object(upload_tiktok, "upload", side_effect=tt_fn):
            return pipeline.publish(self.cfg())

    @staticmethod
    def yt_ok(cfg, s, v):
        return {"platform": "youtube", "id": "x"}

    @staticmethod
    def tt_inbox(cfg, s, v):
        return {"platform": "tiktok", "id": "p", "mode": "inbox", "caption": "c"}

    def meta(self, name):
        return json.loads((self.queue / name / "meta.json").read_text(encoding="utf-8"))

    def test_both_platforms_done_marks_posted(self):
        self.make_item("a")
        self.run_publish(self.yt_ok, self.tt_inbox)
        self.assertEqual(self.meta("a")["status"], "posted")

    def test_one_platform_failing_keeps_item_for_retry(self):
        self.make_item("a")

        def tt_fail(cfg, s, v):
            raise RuntimeError("token expired")

        failures = self.run_publish(self.yt_ok, tt_fail)
        meta = self.meta("a")
        self.assertEqual(meta["status"], "rendered")
        self.assertEqual([u["platform"] for u in meta["uploads"]], ["youtube"])
        self.assertEqual(failures, ["a -> tiktok"])

        # the retry must upload only the missing platform
        calls = []
        self.run_publish(lambda c, s, v: calls.append("yt") or self.yt_ok(c, s, v),
                         lambda c, s, v: calls.append("tt") or self.tt_inbox(c, s, v))
        self.assertEqual(calls, ["tt"])

    def test_done_and_missing_items_are_skipped(self):
        self.make_item("posted", status="posted")
        self.make_item("nofile", video=False)
        calls = []
        self.run_publish(lambda c, s, v: calls.append(v) or self.yt_ok(c, s, v), self.tt_inbox)
        self.assertEqual(calls, [])
        self.assertEqual(self.meta("nofile")["status"], "missing_video")

    def test_stray_file_in_queue_is_ignored(self):
        (self.queue / "README.txt").write_text("not an item", encoding="utf-8")
        self.make_item("a")
        self.assertEqual(self.run_publish(self.yt_ok, self.tt_inbox), [])
        self.assertEqual(self.meta("a")["status"], "posted")

    def test_make_continues_after_a_render_failure(self):
        cfg = {"posts_per_run": 2, "phase": "growth", "video": {}}
        calls = {"n": 0}

        def fake_render(cfg, s, d):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("ffmpeg crashed")
            d.mkdir(parents=True, exist_ok=True)
            (d / "video.mp4").write_bytes(b"fake")
            return d / "video.mp4", 30.0, ["openjtalk"]

        with mock.patch.object(pipeline, "QUEUE", self.queue), \
             mock.patch.object(pipeline, "next_script", side_effect=lambda *a, **k: good_script(id="s1")), \
             mock.patch.object(pipeline, "assign_variant", return_value=""), \
             mock.patch.object(pipeline, "assign_design", return_value="v2"), \
             mock.patch("sns.render.render", side_effect=fake_render):
            made = pipeline.make(cfg, 2)
        self.assertEqual(len(made), 1)


class AnalyticsTests(unittest.TestCase):
    def test_learn_ranks_better_category_higher(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            metrics = d / "metrics.csv"
            with open(metrics, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["platform", "video_id", "category", "hook", "views", "likes",
                                                  "comments", "shares"])
                w.writeheader()
                for i in range(6):
                    w.writerow(dict(platform="tiktok", video_id=f"a{i}", category="a", hook=f"hook a{i}",
                                    views=5000, likes=200, comments=10, shares=5))
                    w.writerow(dict(platform="tiktok", video_id=f"b{i}", category="b", hook=f"hook b{i}",
                                    views=200, likes=1, comments=0, shares=0))
            cfg = {"categories": {"a": {}, "b": {}}}
            with mock.patch.object(analytics, "METRICS", metrics), \
                 mock.patch.object(analytics, "WEIGHTS", d / "weights.json"), \
                 mock.patch.object(analytics, "DATA", d):
                weights = analytics.learn(cfg)
            self.assertGreater(weights["a"], weights["b"])
            self.assertTrue(all(0.0 < v < 10 for v in weights.values()))
            self.assertTrue((d / "top_hooks.json").exists())

    def test_length_bucket_boundaries(self):
        self.assertEqual(analytics._length_bucket({"duration": "29.9"}), "〜29秒")
        self.assertEqual(analytics._length_bucket({"duration": "30"}), "30〜44秒")
        self.assertEqual(analytics._length_bucket({"duration": "61"}), "61秒〜")
        self.assertEqual(analytics._length_bucket({"duration": ""}), "")


class LandingTests(unittest.TestCase):
    def test_landing_escapes_labels_and_skips_empty_urls(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(landing, "ROOT", Path(d)):
                cfg = {"channel_name": "x<y", "landing": {"title": "t", "disclosure": "PR"},
                       "affiliates": {"a": {"label": "<b>", "url": "https://example.com/?a=1&b=2"},
                                      "b": {"label": "HIDDEN_LABEL", "url": ""}}}
                out = landing.build(cfg)
            html_text = out.read_text(encoding="utf-8")
        self.assertIn("&lt;b&gt;", html_text)
        self.assertIn("a=1&amp;b=2", html_text)
        self.assertNotIn("HIDDEN_LABEL", html_text)


class RevenueModelTests(unittest.TestCase):
    def test_scenarios_are_ordered(self):
        totals = {n: sum(r["total"] for r in revenue_model.run(n)) for n in revenue_model.SCENARIOS}
        self.assertLess(totals["conservative"], totals["base"])
        self.assertLess(totals["base"], totals["optimistic"])


if __name__ == "__main__":
    unittest.main()
