import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from sns import slot_gate

RULE = slot_gate.DEFAULTS


def utc(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)


class Decide(unittest.TestCase):
    def test_outside_windows(self):
        go, _ = slot_gate.decide(utc("2026-12-12 23:15"), [], RULE)  # 08:15 JST
        self.assertFalse(go)

    def test_one_late_night_post(self):
        go, _ = slot_gate.decide(utc("2026-12-13 16:20"), [], RULE)  # 01:20 JST 12/14
        self.assertTrue(go)
        go, why = slot_gate.decide(utc("2026-12-13 18:30"), [utc("2026-12-13 16:20")], RULE)
        self.assertFalse(go)
        self.assertIn("late", why)

    def test_two_evening_posts_with_gap(self):
        go, _ = slot_gate.decide(utc("2026-12-14 06:10"), [utc("2026-12-13 16:20")], RULE)  # 15:10 JST
        self.assertTrue(go)
        posts = [utc("2026-12-13 16:20"), utc("2026-12-14 06:10")]
        go, why = slot_gate.decide(utc("2026-12-14 06:50"), posts, RULE)
        self.assertFalse(go)
        self.assertIn("min ago", why)
        go, _ = slot_gate.decide(utc("2026-12-14 07:20"), posts, RULE)
        self.assertTrue(go)
        go, why = slot_gate.decide(utc("2026-12-14 09:30"), posts + [utc("2026-12-14 07:20")], RULE)
        self.assertFalse(go)
        self.assertIn("evening", why)

    def test_previous_day_does_not_count(self):
        go, _ = slot_gate.decide(utc("2026-12-14 16:10"), [utc("2026-12-13 16:20")], RULE)
        self.assertTrue(go)


class PostedTimes(unittest.TestCase):
    def test_reads_only_uploaded(self):
        with tempfile.TemporaryDirectory() as t:
            q = Path(t)
            for name, uploads in [("a", [{"platform": "youtube", "id": "x"}]),
                                  ("b", []),
                                  ("c", [{"platform": "tiktok", "skipped": "no link"}])]:
                (q / name).mkdir()
                (q / name / "meta.json").write_text(json.dumps({"created_at": "20261203-193218", "uploads": uploads}))
            self.assertEqual(slot_gate.posted_times(q), [utc("2026-12-03 19:32").replace(second=18)])


if __name__ == "__main__":
    unittest.main()
