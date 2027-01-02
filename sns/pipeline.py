"""Entry point.

python -m sns.pipeline make [--count N] [--seed-only]   # script -> voice -> video into data/queue/
python -m sns.pipeline publish                          # upload every rendered-but-unposted video
python -m sns.pipeline daily [--count N]                # make + publish (what the scheduler runs)
python -m sns.pipeline daily --seed-id s011             # re-make one seed script and publish it
python -m sns.pipeline analyze                          # collect stats -> learn weights -> report
python -m sns.pipeline landing                          # rebuild the link-in-bio page
python -m sns.pipeline stock [--count 24]               # top up the Claude script stock (data/stock/scripts.json)
python -m sns.pipeline sample                           # render one stock script to data/sample/ (never uploaded)
"""
import argparse
import os
from datetime import datetime, timezone

from . import analytics, landing, products, upload_tiktok, upload_youtube
from .common import DATA, QUEUE, load_config, read_json, write_json, log
from .scriptgen import HOOK_ARMS, assign_design, assign_variant, next_script, refill_stock, seed_by_id


def make(cfg, count, seed_only=False, seed_id=None):
    from .render import render  # heavy (Pillow/ffmpeg); not needed by analyze/landing
    made = []
    top_hooks = read_json(DATA / "top_hooks.json", [])
    for _ in range(count):
        # one failed render must not stop the rest of the run, or the publish step after it
        try:
            arm = assign_variant(cfg)
            s = seed_by_id(seed_id) if seed_id else next_script(cfg, top_hooks=top_hooks, seed_only=seed_only,
                                                                 hook_type=HOOK_ARMS.get(arm))
            s["variant"] = arm if s.get("hook_type") else ""
            s["product"] = products.match(cfg, s)  # own article on the same topic, pointed to in the outro
            cfg["video"]["design"] = assign_design(cfg)  # may differ per video when video.design_arms is set
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            d = QUEUE / f"{stamp}-{s['id']}"
            d.mkdir(parents=True, exist_ok=True)
            write_json(d / "script.json", s)
            video, secs, engines = render(cfg, s, d)
            write_json(d / "meta.json", {"status": "rendered", "duration": round(secs, 2), "tts": engines,
                                         "created_at": stamp, "uploads": [], "design": cfg["video"].get("design", "v2")})
            made.append(d)
        except Exception as e:
            log(f"render failed, skipping this video: {e!r}")
    return made


def sample(cfg):
    """Render one script from the stock (without taking it out) into data/sample/, outside the queue, so publish() never sees it."""
    import json
    import subprocess
    from .common import STOCK
    from .render import render
    stock = read_json(STOCK, [])
    if not stock:
        raise SystemExit("stock is empty; run `stock` first")
    s = dict(stock[0], variant="")
    cfg["video"]["design"] = assign_design(cfg)
    d = DATA / "sample"
    d.mkdir(parents=True, exist_ok=True)
    write_json(d / "script.json", s)
    video, secs, engines = render(cfg, s, d)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(video)],
                           capture_output=True, text=True)
    dur = float(json.loads(probe.stdout)["format"]["duration"])
    chars = len(s["hook"]) + sum(map(len, s["lines"])) + len(s["cta"])
    log(f"sample: {s['title']} / {chars} chars / ffprobe {dur:.2f}s / design {cfg['video']['design']} / tts {engines}")
    return dur


def publish(cfg):
    targets = []
    if cfg["upload"]["youtube"]["enabled"] and upload_youtube.configured():
        targets.append(("youtube", upload_youtube.upload))
    if cfg["upload"]["tiktok"]["enabled"] and upload_tiktok.configured():
        targets.append(("tiktok", upload_tiktok.upload))
    if not targets:
        log("no platform credentials set; videos stay in data/queue (dry run)")
        return []
    n = 0
    failures = []  # upload errors from this run only, so the workflow can show a failed run instead of a green one
    for d in sorted(QUEUE.iterdir()):
        if not d.is_dir():
            continue  # stray file in the queue
        meta = read_json(d / "meta.json", None)
        if not meta or meta["status"] in ("posted", "missing_video"):
            continue
        script = read_json(d / "script.json", {})
        if not (d / "video.mp4").exists():
            meta["status"] = "missing_video"
            write_json(d / "meta.json", meta)
            continue
        done = {u["platform"] for u in meta["uploads"]}
        for name, fn in targets:
            if name in done:
                continue
            p = products.get(cfg, script)
            if name == "tiktok" and p and not p.get("tiktok", True):
                # the video points to a link that the TikTok profile does not have
                meta["uploads"].append({"platform": "tiktok", "skipped": f"product {script['product']} has no TikTok link"})
                log(f"skipped {d.name} on tiktok (points to a link TikTok does not have)")
                continue
            try:
                res = fn(cfg, script, str(d / "video.mp4"))
                meta["uploads"].append(res)
                log(f"uploaded {d.name} to {name}")
                if name == "tiktok" and res.get("mode") == "inbox":
                    upload_tiktok.note_draft(d.name, res["caption"])
            except Exception as e:
                meta.setdefault("errors", []).append(f"{name}: {e!r}"[:500])
                failures.append(f"{d.name} -> {name}")
                log(f"upload to {name} failed: {e!r}")
        if {t for t, _ in targets} <= {u["platform"] for u in meta["uploads"]}:
            meta["status"] = "posted"
            if os.environ.get("SNS_DELETE_AFTER_POST") == "1":
                (d / "video.mp4").unlink(missing_ok=True)
        write_json(d / "meta.json", meta)
        n += 1
    return failures


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["make", "publish", "daily", "analyze", "landing", "stock", "sample"])
    ap.add_argument("--count", type=int)
    ap.add_argument("--seed-only", action="store_true")
    ap.add_argument("--seed-id", help="render this seed script (e.g. s011) instead of picking the next one")
    a = ap.parse_args()
    cfg = load_config()
    count = a.count or cfg.get("posts_per_run", 1)
    if a.cmd in ("make", "daily"):
        make(cfg, 1 if a.seed_id else count, a.seed_only, a.seed_id)
    failures = []
    if a.cmd in ("publish", "daily"):
        failures = publish(cfg)
    if a.cmd == "analyze":
        analytics.collect()
        analytics.learn(cfg)
        analytics.maybe_switch_phase(cfg)
        analytics.report(cfg)
    if a.cmd == "landing":
        landing.build(cfg)
    if a.cmd == "stock":
        refill_stock(cfg, a.count or cfg.get("stock", {}).get("target", 24), read_json(DATA / "top_hooks.json", []))
    if a.cmd == "sample":
        sample(cfg)
    if failures:
        # state is still saved by the workflow (if: always()); the non-zero exit is what turns the run red
        log(f"{len(failures)} upload(s) failed: " + ", ".join(failures))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
