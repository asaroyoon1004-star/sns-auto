import asyncio
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from sns import decide, hook_label

ON = {"decisions": {"enabled": True, "min_probability": 0.7}}


def runner(fn):
    return asyncio.run(fn(object()))


def fake_ask(answers):
    """answers: list of (value, probability, tied) or an Exception, one per call."""
    it = iter(answers)
    sent = []

    async def ask(client, req, timeout_s):
        sent.append(req)
        a = next(it)
        if isinstance(a, Exception):
            raise a
        v, p, tied = a
        return NS(answers=[NS(value=v, probability=p, tied=tied, probabilities=None)], usage=NS(input_tokens=40, output_tokens=2))
    return ask, sent


class Decide(unittest.TestCase):
    def setUp(self):
        decide.STATS.update(calls=0, answered=0, low_confidence=0, failed=0, ms=0.0, tokens=0)

    def test_off_by_default_never_calls(self):
        ask, sent = fake_ask([])
        with mock.patch.object(decide, "_ask", ask):
            out = decide.ask_choices(["x"], "q", {"a": "", "b": ""}, {}, runner)
        self.assertEqual(out[0]["status"], "off")
        self.assertEqual(sent, [])

    def test_threshold_tie_and_failure_fall_back(self):
        ask, sent = fake_ask([("a", 0.9, False), ("a", 0.55, False), ("b", 0.8, True), RuntimeError("boom")])
        with mock.patch.object(decide, "_ask", ask):
            out = decide.ask_choices(["1", "2", "3", "4"], "q", {"a": "A", "b": ""}, ON, runner)
        self.assertEqual([o["status"] for o in out], ["ok", "low", "low", "failed"])
        self.assertEqual([o["value"] for o in out], ["a", None, None, None])
        self.assertEqual(sent[0]["questions"][0]["options"], [{"value": "a", "description": "A"}, {"value": "b"}])
        self.assertEqual(sent[0]["context"], {"kind": "text", "text": "1"})
        self.assertNotIn("model", sent[0])
        self.assertEqual(decide.STATS["tokens"], 126)

    def test_client_start_failure_falls_back_for_all(self):
        def broken(fn):
            raise RuntimeError("Not authenticated")
        out = decide.ask_choices(["1", "2"], "q", {"a": "", "b": ""}, ON, broken)
        self.assertEqual([o["status"] for o in out], ["failed", "failed"])

    def test_option_values_are_ascii(self):
        import re
        for v in hook_label.OPTIONS:
            self.assertRegex(v, r"^[A-Za-z0-9._:/@-]{1,64}$")
        self.assertTrue(all(not re.search(r"[A-Za-z]", jp) for jp, _ in hook_label.OPTIONS.values()))


class HookLabel(unittest.TestCase):
    def test_decision_label_or_regex(self):
        ask, _ = fake_ask([("loss", 0.92, False), ("scene", 0.4, False)])
        with mock.patch.object(decide, "_ask", ask):
            out = hook_label.label_many(["年1万円の払いすぎ、気づいてますか？", "年30万円の買い物、還元率で1,500円の差。"], ON, runner)
        self.assertEqual(out[0][:2], ("損失回避", "decision"))
        self.assertEqual(out[1][:2], ("数字", "regex"))  # under the threshold: the existing rule's label


if __name__ == "__main__":
    unittest.main()
