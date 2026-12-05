import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from sns import slot_gate

RULE = {"window_jst": [1, 6], "per_night": 3, "min_gap_min": 60}


def utc(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)


class Decide(unittest.TestCase):
    def test_outside_window(self):
        go, _ = slot_gate.decide(utc("2026-12-04 23:15"), [], RULE)  # 08:15 JST, the late Dec 5 run
        self.assertFalse(go)

    def test_first_post_of_night(self):
        go, _ = slot_gate.decide(utc("2026-12-04 16:20"), [utc("2026-12-03 20:19")], RULE)  # 01:20 JST
        self.assertTrue(go)

    def test_gap(self):
        go, why = slot_gate.decide(utc("2026-12-04 17:00"), [utc("2026-12-04 16:20")], RULE)
        self.assertFalse(go)
        self.assertIn("min ago", why)
        go, _ = slot_gate.decide(utc("2026-12-04 17:25"), [utc("2026-12-04 16:20")], RULE)
        self.assertTrue(go)

    def test_cap(self):
        posts = [utc("2026-12-04 16:10"), utc("2026-12-04 17:20"), utc("2026-12-04 18:30")]
        go, why = slot_gate.decide(utc("2026-12-04 20:40"), posts, RULE)
        self.assertFalse(go)
        self.assertIn("already 3", why)

    def test_previous_night_does_not_count(self):
        posts = [utc("2026-12-03 16:10"), utc("2026-12-03 17:20"), utc("2026-12-03 18:30")]
        go, _ = slot_gate.decide(utc("2026-12-04 16:10"), posts, RULE)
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
