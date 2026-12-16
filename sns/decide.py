"""GitHub Copilot decision models (public preview, 2026-12-12), used only where a wrong answer is cheap.

Calls `decisions.ask` through the Python Copilot SDK (pip: microsoft-copilot-sdk, checked with 2.0.15).
Every call can fall back: no SDK, no COPILOT_GITHUB_TOKEN, an error, a timeout, a tie or a probability
under the threshold all return None, and the caller keeps its existing rule. Nothing here posts,
sends, buys or deletes anything, and the token and the context text are never logged.

python -m sns.decide models    # decision models this account can call (needs COPILOT_GITHUB_TOKEN)
"""
import asyncio
import os
import sys
import tempfile
import time

from .common import load_config, log

DEFAULTS = {"enabled": False, "model": None, "min_probability": 0.7, "timeout_ms": 8000}
STATS = {"calls": 0, "answered": 0, "low_confidence": 0, "failed": 0, "ms": 0.0, "tokens": 0}


def settings(cfg=None):
    cfg = cfg if cfg is not None else load_config()
    return {**DEFAULTS, **{k: v for k, v in (cfg.get("decisions") or {}).items() if k in DEFAULTS}}


def available():
    """True when a call can be tried: the SDK is installed and a Copilot token is in the environment."""
    if not os.environ.get("COPILOT_GITHUB_TOKEN"):
        return False
    try:
        import copilot  # noqa: F401
    except ImportError:
        return False
    return True


async def _with_client(fn):
    from copilot import CopilotClient
    from copilot.client import RuntimeConnection

    with tempfile.TemporaryDirectory() as home:  # keep the runtime's state out of the repo and ~/.copilot
        client = CopilotClient(mode="empty", runtime=RuntimeConnection.for_default(base_directory=home))
        await client.start()
        try:
            return await fn(client)
        finally:
            await client.stop()


async def _ask(client, request, timeout_s):
    from copilot._generated.rpc import DecisionsAskRequest

    return await client.rpc.decisions.ask(DecisionsAskRequest.from_dict(request), timeout=timeout_s)


def ask_choices(items, question, options, cfg=None, client_runner=None):
    """Ask one pick-one question about each text in `items`.

    options: {value: description}; values must be ASCII (letters, digits, ._:/@-, 1-64 chars). Returns one entry per item, in order:
    {"value": str|None, "probability": float|None, "status": "ok"|"low"|"failed"|"off"}.
    value is None unless the top option is not tied and its probability is at least min_probability.
    """
    s = settings(cfg)
    if not s["enabled"] or (client_runner is None and not available()):
        return [{"value": None, "probability": None, "status": "off"} for _ in items]
    opts = [{"value": v, "description": d} if d else {"value": v} for v, d in options.items()]
    timeout_s = s["timeout_ms"] / 1000 + 5

    async def run_all(client):
        out = []
        for text in items:
            req = {"context": {"kind": "text", "text": text}, "timeoutMs": s["timeout_ms"], "purpose": "sns.hook_label",
                   "questions": [{"name": "q", "kind": "choice", "instructions": question, "options": opts}]}
            if s["model"]:
                req["model"] = s["model"]
            t0 = time.perf_counter()
            STATS["calls"] += 1
            try:
                res = await _ask(client, req, timeout_s)
            except Exception as e:  # noqa: BLE001 - any failure falls back to the existing rule
                STATS["failed"] += 1
                log(f"decision call failed: {type(e).__name__}")  # no message: it could echo the request
                out.append({"value": None, "probability": None, "status": "failed"})
                continue
            finally:
                STATS["ms"] += (time.perf_counter() - t0) * 1000
            usage = getattr(res, "usage", None)
            STATS["tokens"] += (int(usage.input_tokens or 0) + int(usage.output_tokens or 0)) if usage else 0
            a = res.answers[0]
            p = a.probability if a.probability is not None else max((x.probability for x in a.probabilities or []), default=0.0)
            p, tied = float(p), bool(a.tied)
            if tied or p < s["min_probability"]:
                STATS["low_confidence"] += 1
                out.append({"value": None, "probability": p, "status": "low", "top": a.value})
            else:
                STATS["answered"] += 1
                out.append({"value": a.value, "probability": p, "status": "ok", "top": a.value})
        return out

    runner = client_runner or (lambda fn: asyncio.run(_with_client(fn)))
    try:
        return runner(run_all)
    except Exception as e:  # noqa: BLE001 - client start failed (auth, network): fall back for every item
        STATS["failed"] += len(items)
        log(f"decision client failed: {type(e).__name__}")
        return [{"value": None, "probability": None, "status": "failed"} for _ in items]


def list_models():
    from copilot._generated.rpc import ModelsListRequest

    async def run(client):
        r = await client.rpc.models.list(ModelsListRequest(), timeout=60)
        return [(m.id, m.is_default, m.limits.max_questions) for m in (getattr(r, "decision_models", None) or [])]

    return asyncio.run(_with_client(run))


if __name__ == "__main__":
    if sys.argv[1:] == ["models"]:
        if not available():
            raise SystemExit("set COPILOT_GITHUB_TOKEN and pip install microsoft-copilot-sdk first")
        for mid, default, maxq in list_models():
            print(f"{mid}{'  (default)' if default else ''}  max_questions={maxq}")
    else:
        raise SystemExit(__doc__)
