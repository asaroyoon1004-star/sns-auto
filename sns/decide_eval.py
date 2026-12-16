"""Compare the decision-model hook labels with the existing regex (hook_style) on scripts whose hook type
is known (the type the script was written to: generated and hand-written scripts carry hook_type).

python -m sns.decide_eval [--limit N] [--out data/decision_eval.csv]

Works without a token too: it then prints the regex baseline only. Nothing is posted or changed.
"""
import argparse
import csv
import glob
import statistics
import time

from . import decide, hook_label
from .common import DATA, STOCK, load_config, read_json
from .scriptgen import hook_style

JP = {jp: k for k, (jp, _) in hook_label.OPTIONS.items()}
COARSE = {"警告": "警告", "疑問": "疑問", "数字の衝撃": "数字", "言い切り": "言い切り"}  # types the regex can name


def labelled():
    out = []
    for p in sorted(glob.glob(str(DATA / "queue" / "*" / "script.json"))):
        s = read_json(p, {})
        if s.get("hook") and s.get("hook_type") in JP:
            out.append((s["hook"], s["hook_type"]))
    out += [(s["hook"], s["hook_type"]) for s in read_json(STOCK, []) if s.get("hook") and s.get("hook_type") in JP]
    seen, uniq = set(), []
    for h, t in out:
        if h not in seen:
            seen.add(h)
            uniq.append((h, t))
    return uniq


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out")
    a = ap.parse_args()
    rows = labelled()[: a.limit] if a.limit else labelled()
    n = len(rows)
    comp = [(h, t) for h, t in rows if t in COARSE]
    rx_ok = sum(hook_style(h) == COARSE[t] for h, t in comp)
    print(f"labelled hooks: {n} (types the regex can name: {len(comp)})")
    print(f"regex  : {rx_ok}/{len(comp)} correct on its 4 types; 0/{n - len(comp)} on the other 4 types it has no label for")

    cfg = load_config()
    cfg["decisions"] = {**decide.settings(cfg), "enabled": True}  # the evaluation always tries, whatever config says
    if not decide.available():
        print("decision: skipped (no COPILOT_GITHUB_TOKEN or microsoft-copilot-sdk not installed)")
        return
    t0 = time.perf_counter()
    res = hook_label.label_many([h for h, _ in rows], cfg)
    wall = time.perf_counter() - t0
    raw = decide.STATS
    dec = [(t, lab) for (h, t), (lab, src, p) in zip(rows, res) if src == "decision"]
    combined = sum(lab == t for (h, t), (lab, src, p) in zip(rows, res))
    print(f"decision: answered {len(dec)}/{n} above threshold {decide.settings(cfg)['min_probability']}, "
          f"{sum(t == lab for t, lab in dec)}/{len(dec)} correct")
    print(f"combined (decision, else regex) on all 8 types: {combined}/{n} correct")
    print(f"failures {raw['failed']}/{raw['calls']}, low confidence {raw['low_confidence']}, "
          f"mean {raw['ms'] / max(raw['calls'], 1):.0f} ms/call, wall {wall:.1f}s, tokens {raw['tokens']}")
    ps = [p for _, (_, _, p) in zip(rows, res) if p is not None]
    if ps:
        print(f"probability median {statistics.median(ps):.2f}, min {min(ps):.2f}")
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["hook", "known_type", "label", "source", "probability", "regex"])
            for (h, t), (lab, src, p) in zip(rows, res):
                w.writerow([h, t, lab, src, "" if p is None else f"{p:.3f}", hook_style(h)])
        print(f"rows written to {a.out} (check the low-confidence and wrong ones by hand)")


if __name__ == "__main__":
    main()
