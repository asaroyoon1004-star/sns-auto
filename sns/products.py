"""The operator's own paid articles (config.products), pointed to from videos on the same topic.

Not advertising: no PR label. A video points to an article only while the article has a URL,
its `until` date (JST) has not passed, and the script is about one of its keywords.
"""
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))


def _text(script):
    return script.get("title", "") + script.get("hook", "") + "".join(script.get("lines", [])) + script.get("cta", "")


def match(cfg, script, today=None):
    """Key of the first live product whose keyword is in the script, else None."""
    today = today or datetime.now(JST).strftime("%Y-%m-%d")
    text = _text(script)
    for key, p in (cfg.get("products") or {}).items():
        if not p.get("url") or (p.get("until") and today > p["until"]):
            continue
        if any(k in text for k in p.get("keywords", [])):
            return key
    return None


def get(cfg, script):
    """The product a made video points to, or None (also when it was removed from config since)."""
    return (cfg.get("products") or {}).get(script.get("product") or "")


def live(cfg, today=None):
    """Products to list on the link page: with a URL and not past `until`."""
    today = today or datetime.now(JST).strftime("%Y-%m-%d")
    return {k: p for k, p in (cfg.get("products") or {}).items()
            if p.get("url") and not (p.get("until") and today > p["until"])}
