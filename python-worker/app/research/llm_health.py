"""LLM extraction-tier health — classified, journaled probe.

Every evidence extractor (products, design_wins, doc_extract,
challenge, relationships) is fail-soft: a dead tier returns [] and
the run looks like 'thin evidence' instead of 'extraction offline'.
This module answers 'is the tier actually reachable, and if not WHY'
once per TTL so the run can journal `llm_tier` and the board can show
the classified reason — auth vs quota vs outage are different fixes.

status() keeps its contract for existing callers ('up'|'down'|
'unconfigured'|'disabled'); probe() returns the full classified
result and journals to llm_probe_log."""
from __future__ import annotations

import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

_cache: dict = {"checked_at": 0.0, "result": None}
_TTL = 300.0        # re-probe ≤ every 5 min — a tier can recover
                    # mid-sweep; a permanently dead tier costs one
                    # ~10s probe per 5 min, not per symbol×extractor

_AUTH = ("authenticationerror", "invalid api key", "invalid_api_key",
         "incorrect api key", "expired", "401", "403",
         "permissiondenied", "unauthorized", "api key")
_QUOTA = ("insufficient_quota", "quota", "billing",
          "exceeded your current quota", "credit balance")
_RATE = ("rate_limit", "ratelimit", "rate limit", "429",
         "too many requests")
_TIMEOUT = ("timeout", "timed out", "deadline")
_NET = ("connection", "network", "dns", "refused",
        "service unavailable", "503", "502", "bad gateway")


def classify_error(exc: Exception | str) -> str:
    """Bucket a litellm/provider error into an actionable kind —
    the admin fixes differ: auth → rotate key, quota → billing,
    rate_limit → wait/slowdown, timeout/network → provider issue."""
    s = str(exc).lower()
    if any(k in s for k in _AUTH):
        return "auth"
    if any(k in s for k in _QUOTA):
        return "quota"
    if any(k in s for k in _RATE):
        return "rate_limit"
    if any(k in s for k in _TIMEOUT):
        return "timeout"
    if any(k in s for k in _NET):
        return "network"
    return "unknown"


def configured() -> bool:
    """Provider credentials exist on any resolution layer."""
    from app.llm import config as _c
    return _c.configured()


def _journal(result: dict, source: str) -> None:
    """Append the probe to llm_probe_log — best effort, never raises."""
    try:
        from app.database import db
        db.execute_update(
            "INSERT INTO llm_probe_log (model, status, error_kind,"
            " error, latency_ms, source)"
            " VALUES (:m,:s,:k,:e,:l,:src)",
            {"m": result.get("model"), "s": result.get("status"),
             "k": result.get("error_kind"),
             "e": (result.get("error") or "")[:400],
             "l": result.get("latency_ms"), "src": source})
    except Exception as exc:
        logger.debug("llm_probe_log write failed: %s", exc)


def probe(model: Optional[str] = None, source: str = "auto",
          journal: bool = True) -> dict:
    """Live probe — a 1-token completion against the effective config.
    Classifies failures so 'token expired' (auth) is distinguishable
    from 'provider down' (network) on the admin surface."""
    from app.llm import config as _c
    cfg = _c.effective()
    mdl = model or cfg["model"]
    base = {"model": mdl, "checked_at": time.time()}

    if not cfg["enabled"]:
        res = {**base, "status": "disabled", "error_kind": "disabled",
               "error": "llm disabled by admin"}
        if journal:
            _journal(res, source)
        return res
    if not _c.configured(cfg):
        res = {**base, "status": "unconfigured",
               "error_kind": "unconfigured",
               "error": "no provider key or proxy configured"}
        if journal:
            _journal(res, source)
        return res
    from app.utils.http_resilience import breaker
    if not breaker("llm").allow():
        res = {**base, "status": "down", "error_kind": "breaker_open",
               "error": "circuit open — too many consecutive failures"}
        if journal:
            _journal(res, source)
        return res

    _c.apply_env(cfg)
    proxy = {}
    if _c.route(cfg) == "proxy":
        proxy = {"api_base": cfg["litellm_proxy_url"],
                 "api_key": cfg["litellm_master_key"]}
    t0 = time.monotonic()
    try:
        from litellm import completion
        completion(
            model=mdl, temperature=0, max_tokens=1, timeout=10,
            num_retries=0, **proxy,
            messages=[{"role": "user", "content": "ok"}])
        res = {**base, "status": "up", "error_kind": None,
               "error": None,
               "latency_ms": int((time.monotonic() - t0) * 1000)}
    except Exception as exc:
        kind = classify_error(exc)
        res = {**base, "status": "down", "error_kind": kind,
               "error": str(exc)[:300],
               "latency_ms": int((time.monotonic() - t0) * 1000)}
        logger.info("llm tier probe %s (%s): %s", mdl, kind, exc)
    if journal:
        _journal(res, source)
    return res


def status(refresh: bool = False) -> str:
    """'up' | 'down' | 'unconfigured' | 'disabled' — cached for _TTL.
    Existing callers (research board, extractors) keep this contract."""
    from app.llm import config as _c
    if not _c.effective()["enabled"]:
        _cache.update(checked_at=time.monotonic(),
                      result={"status": "disabled"})
        return "disabled"
    now = time.monotonic()
    r = _cache.get("result")
    if (not refresh and r and now - _cache["checked_at"] < _TTL):
        return r["status"]
    res = probe(source="auto")
    _cache.update(checked_at=now, result=res)
    return res["status"]


def last_result() -> Optional[dict]:
    """The cached probe result, if any — detail for the status API."""
    return _cache.get("result")
