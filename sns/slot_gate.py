"""Decide whether this scheduled run should post (stdlib only, runs before any install).

GitHub's schedule on this repo starts runs 1.5-16 hours late (Dec 3-13), so a fixed time can't be
aimed at a slot: the 01:17/03:17/04:47 JST runs went out from morning to evening, and 01-06 JST got
2 posts in 11 nights. So the workflow is started every 10 minutes around the clock and this gate
lets a run post only when, for one of the windows in config.json slot_gate.windows:
  - it is inside that window (JST hours, end exclusive),
  - that window has fewer than `count` posts today (JST date),
  - the last post was at least min_gap_min minutes ago.
Manual runs (workflow_dispatch) always post.

python -m sns.slot_gate   # prints go=true|false and writes it to $GITHUB_OUTPUT
"""
import os
from datetime import datetime, timedelta, timezone

from .common import QUEUE, load_config, log, read_json

JST = timezone(timedelta(hours=9))
DEFAULTS = {
    "windows": [{"name": "late", "jst": [1, 6], "count": 1},
                {"name": "evening", "jst": [15, 20], "count": 2}],
    "min_gap_min": 60,
}


def posted_times(queue=QUEUE):
    """UTC times (from the queue folder's created_at stamp) of videos that reached at least one platform."""
    out = []
    if not queue.exists():
        return out
    for d in queue.iterdir():
        meta = read_json(d / "meta.json", None)
        if not meta or not any("platform" in u and "skipped" not in u for u in meta.get("uploads", [])):
            continue
        try:
            out.append(datetime.strptime(meta["created_at"], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc))
        except (KeyError, ValueError):
            continue
    return out


def _in(t, w, day):
    local = t.astimezone(JST)
    start, end = w["jst"]
    return local.date() == day and start <= local.hour < end


def decide(now, posts, rule):
    """Return (go, reason). now and posts are aware datetimes."""
    local = now.astimezone(JST)
    past = [p for p in posts if p <= now]
    win = next((w for w in rule["windows"] if _in(now, w, local.date())), None)
    if not win:
        spans = ", ".join(f"{w['jst'][0]:02d}-{w['jst'][1]:02d}" for w in rule["windows"])
        return False, f"{local:%H:%M} JST is outside {spans} JST"
    done = sum(1 for p in past if _in(p, win, local.date()))
    if done >= win["count"]:
        return False, f"{win['name']} window already has {done} post(s) today"
    if past and now - max(past) < timedelta(minutes=rule["min_gap_min"]):
        return False, f"last post {int((now - max(past)).total_seconds() // 60)} min ago"
    return True, f"{local:%H:%M} JST, {win['name']} post {done + 1} of {win['count']}"


def main():
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        go, reason = True, "manual run"
    else:
        rule = {**DEFAULTS, **{k: v for k, v in load_config().get("slot_gate", {}).items() if k in DEFAULTS}}
        go, reason = decide(datetime.now(timezone.utc), posted_times(), rule)
    log(f"slot gate: {'post' if go else 'skip'} ({reason})")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"go={'true' if go else 'false'}\n")
    print(f"go={'true' if go else 'false'}")


if __name__ == "__main__":
    main()
