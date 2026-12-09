"""Decide whether this scheduled run should post (stdlib only, runs before any install).

GitHub's schedule on this repo is late by 0.5-13 hours and sometimes skips a whole night
(Dec 3-6 JST: 0, 2, 0 and 0 posts landed in 01-06 JST out of 3 a night). So the workflow is
started every 10 minutes around the clock and this gate lets a run post only when:
  - it is inside the window (JST hours, end exclusive),
  - fewer than per_night videos have been posted in tonight's window,
  - the last post was at least min_gap_min minutes ago.
Manual runs (workflow_dispatch) always post.

python -m sns.slot_gate   # prints go=true|false and writes it to $GITHUB_OUTPUT
"""
import os
from datetime import datetime, timedelta, timezone

from .common import QUEUE, load_config, log, read_json

JST = timezone(timedelta(hours=9))
DEFAULTS = {"window_jst": [1, 6], "per_night": 3, "min_gap_min": 60}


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


def decide(now, posts, rule):
    """Return (go, reason). now and posts are aware datetimes."""
    start, end = rule["window_jst"]
    local = now.astimezone(JST)
    if not start <= local.hour < end:
        return False, f"{local:%H:%M} JST is outside {start:02d}-{end:02d} JST"
    tonight = [p for p in posts
               if p.astimezone(JST).date() == local.date() and start <= p.astimezone(JST).hour < end and p <= now]
    if len(tonight) >= rule["per_night"]:
        return False, f"already {len(tonight)} posts in tonight's window"
    past = [p for p in posts if p <= now]
    if past and now - max(past) < timedelta(minutes=rule["min_gap_min"]):
        return False, f"last post {int((now - max(past)).total_seconds() // 60)} min ago"
    return True, f"{local:%H:%M} JST, post {len(tonight) + 1} of {rule['per_night']} tonight"


def main():
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        go, reason = True, "manual run"
    else:
        rule = {**DEFAULTS, **load_config().get("slot_gate", {})}
        go, reason = decide(datetime.now(timezone.utc), posted_times(), rule)
    log(f"slot gate: {'post' if go else 'skip'} ({reason})")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"go={'true' if go else 'false'}\n")
    print(f"go={'true' if go else 'false'}")


if __name__ == "__main__":
    main()
