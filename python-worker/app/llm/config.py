"""Effective LLM configuration — DB admin override layered over env.

Every call site resolves its model as `admin override → env → fallback`;
provider keys resolve the same way and are pushed into os.environ so
litellm (which reads OPENAI_API_KEY/ANTHROPIC_API_KEY from env at call
time) routes on the admin-set key without a redeploy.

The DB read is cached for _TTL seconds — llm_completion is on the hot
path of every extraction job, so this must not add a round-trip per
call. Admin saves call invalidate() to take effect immediately.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gpt-4o-mini"
_TTL = 60.0

_cache: dict = {"checked_at": 0.0, "row": None, "err": None}


def _admin_row() -> dict:
    """The single llm_admin_config row, cached. A missing table (older
    schema) or a DB hiccup degrades to {} — env config keeps working."""
    now = time.monotonic()
    if now - _cache["checked_at"] < _TTL:
        return _cache["row"] or {}
    try:
        from app.database import db
        rows = db.execute_query(
            "SELECT enabled, model, openai_api_key, anthropic_api_key,"
            " litellm_proxy_url, litellm_master_key, updated_by,"
            " updated_at, notes FROM llm_admin_config WHERE id = 1")
        _cache["row"] = dict(rows[0]) if rows else {}
        _cache["err"] = None
    except Exception as exc:                       # table missing etc.
        _cache["row"] = _cache.get("row") or {}
        _cache["err"] = str(exc)[:200]
    _cache["checked_at"] = now
    return _cache["row"] or {}


def invalidate() -> None:
    """Drop the cached row — called after admin saves so the next
    llm_completion picks the new config up immediately."""
    _cache["checked_at"] = 0.0


def _env(name: str) -> Optional[str]:
    """Env-layer lookup: process env first, then the same-named
    (lowercased) pydantic settings attr — .env file values land on
    settings, NOT in os.environ."""
    v = os.environ.get(name)
    if v:
        return v
    try:
        from app.config import settings
        v = getattr(settings, name.lower(), None)
        if v:
            return v
    except Exception:
        pass
    return None


def effective() -> dict:
    """Resolved config with per-field provenance.

    sources[field] ∈ 'db' | 'env' | 'default' | 'unset' — the admin UI
    shows WHY a value is in effect, not just what it is."""
    row = _admin_row()
    out: dict[str, Any] = {"sources": {}}

    def pick(field: str, *env_names: str,
             default: Optional[str] = None) -> Optional[str]:
        v = row.get(field)
        if v:
            out["sources"][field] = "db"
            return v
        for n in env_names:
            v = _env(n)
            if v:
                out["sources"][field] = "env"
                return v
        if default is not None:
            out["sources"][field] = "default"
            return default
        out["sources"][field] = "unset"
        return None

    out["enabled"] = bool(row.get("enabled", True))
    out["model"] = pick("model", "LITELLM_MODEL", "LLM_MODEL",
                        default=DEFAULT_MODEL)
    out["openai_api_key"] = pick("openai_api_key", "OPENAI_API_KEY")
    out["anthropic_api_key"] = pick("anthropic_api_key",
                                   "ANTHROPIC_API_KEY")
    out["litellm_proxy_url"] = pick("litellm_proxy_url",
                                   "LITELLM_PROXY_URL")
    out["litellm_master_key"] = pick("litellm_master_key",
                                   "LITELLM_MASTER_KEY")
    out["updated_by"] = row.get("updated_by")
    out["updated_at"] = row.get("updated_at")
    out["notes"] = row.get("notes")
    if _cache.get("err"):
        out["config_read_error"] = _cache["err"]
    return out


def route(cfg: Optional[dict] = None) -> str:
    """'direct' | 'proxy' | 'none' — how calls should actually route.

    The proxy is honored ONLY when it's the sole credential: a stale
    LITELLM_PROXY_URL sitting next to a working OPENAI_API_KEY must not
    hijack calls (a dead proxy + live key would read 'configured' yet
    fail every call if proxy won by default)."""
    c = cfg or effective()
    if c["openai_api_key"] or c["anthropic_api_key"]:
        return "direct"
    if c["litellm_proxy_url"]:
        return "proxy"
    return "none"


def configured(cfg: Optional[dict] = None) -> bool:
    """Any credential path that would actually route a call."""
    return route(cfg) != "none"


def apply_env(cfg: Optional[dict] = None) -> None:
    """Push effective credentials into os.environ for litellm. Only
    overrides when a value is actually resolved — a missing DB/env key
    never clobbers a pre-existing process env."""
    c = cfg or effective()
    for field, env_name in (("openai_api_key", "OPENAI_API_KEY"),
                            ("anthropic_api_key", "ANTHROPIC_API_KEY"),
                            ("litellm_master_key", "LITELLM_MASTER_KEY")):
        v = c.get(field)
        if v:
            os.environ[env_name] = v


def resolve_model(requested: Optional[str],
                  cfg: Optional[dict] = None) -> str:
    """Model for a completion call. Call sites that pass a real model
    keep it; the ubiquitous 'gpt-4o-mini' fallback is advisory and loses
    to an admin/env override — that is what 'admin controls the model'
    means when ~15 call sites share the same fallback."""
    c = cfg or effective()
    if requested and requested != DEFAULT_MODEL:
        return requested
    return c["model"] or DEFAULT_MODEL


def _mask(v: Optional[str]) -> Optional[str]:
    if not v:
        return None
    if len(v) <= 8:
        return "…" + v[-4:]
    return v[:4] + "…" + v[-4:]


def masked_view(cfg: Optional[dict] = None) -> dict:
    """API-safe copy — keys become last-4 hints, everything else intact."""
    src = cfg or effective()
    c = dict(src)
    for f in ("openai_api_key", "anthropic_api_key",
              "litellm_master_key"):
        c[f] = _mask(c.get(f))
    c["route"] = route(src)
    return c


_FIELD_COLS = ("enabled", "model", "openai_api_key", "anthropic_api_key",
               "litellm_proxy_url", "litellm_master_key", "notes")


def update(fields: dict, updated_by: Optional[str] = None) -> dict:
    """Upsert the single admin row. Key semantics: absent = keep,
    empty-string = clear, value = set. Returns the saved row."""
    from app.database import db
    db.execute_update(
        "INSERT INTO llm_admin_config (id) VALUES (1)"
        " ON CONFLICT (id) DO NOTHING")
    sets, params = [], {"by": updated_by}
    for f in _FIELD_COLS:
        if f not in fields:
            continue
        v = fields[f]
        if f == "enabled":
            v = bool(v)
        elif v == "":
            v = None
        sets.append(f"{f} = :{f}")
        params[f] = v
    sets.append("updated_at = now()")
    sets.append("updated_by = :by")
    db.execute_update(
        f"UPDATE llm_admin_config SET {', '.join(sets)} WHERE id = 1",
        params)
    invalidate()
    return _admin_row()
