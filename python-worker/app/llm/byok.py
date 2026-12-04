"""Bring-your-own-key + per-user model choice.

user_llm_prefs holds one row per user:
- mode 'platform' — user's model pick rides the platform key
- mode 'byok'     — user's api_key/base_url pass straight through to
                    litellm, so spend lands on their provider account

creds() is called from the LLM door when a user-triggered call
carries user_id; None → platform resolution unchanged.
"""
import logging
import os
import time
from typing import Optional

logger = logging.getLogger(__name__)

_TTL = 60
_cache: dict[str, tuple[float, Optional[dict]]] = {}

# offered models — litellm ids; `vision` marks image-capable models
# (chart-read needs one). Platform mode additionally requires the
# platform to hold a key for that provider, exposed via
# platform_providers() so the picker can mark choices.
MODEL_CATALOG = [
    # ── OpenAI ─────────────────────────────────────────────────
    {"id": "gpt-5.2-pro",      "label": "GPT-5.2 Pro — deep reasoning",
     "provider": "openai",    "vision": True},
    {"id": "gpt-5.2",          "label": "GPT-5.2 — strong general",
     "provider": "openai",    "vision": True},
    {"id": "gpt-5-mini",       "label": "GPT-5 mini — cheap capable",
     "provider": "openai",    "vision": True},
    {"id": "gpt-5-nano",       "label": "GPT-5 nano — cheapest",
     "provider": "openai",    "vision": True},
    {"id": "o3",               "label": "o3 — reasoning flagship",
     "provider": "openai",    "vision": True},
    {"id": "o4-mini",          "label": "o4-mini — fast reasoning",
     "provider": "openai",    "vision": True},
    {"id": "gpt-4.1",          "label": "GPT-4.1 — big-context value",
     "provider": "openai",    "vision": True},
    {"id": "gpt-4o",           "label": "GPT-4o — reliable vision",
     "provider": "openai",    "vision": True},
    {"id": "gpt-4o-mini",      "label": "GPT-4o mini — default cheap",
     "provider": "openai",    "vision": True},
    # ── Anthropic ──────────────────────────────────────────────
    {"id": "claude-sonnet-5",  "label": "Claude Sonnet 5.5 — best writer",
     "provider": "anthropic", "vision": True},
    {"id": "claude-opus-5",    "label": "Claude Opus 5.5 — deep analysis",
     "provider": "anthropic", "vision": True},
    {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5 — cheap fast",
     "provider": "anthropic", "vision": True},
    {"id": "claude-opus-4-6",  "label": "Claude Opus 4.6",
     "provider": "anthropic", "vision": True},
    {"id": "claude-sonnet-4-6","label": "Claude Sonnet 4.6",
     "provider": "anthropic", "vision": True},
    {"id": "claude-opus-4-5-20251101", "label": "Claude Opus 4.5",
     "provider": "anthropic", "vision": True},
    {"id": "claude-sonnet-4-5-20250929", "label": "Claude Sonnet 4.5",
     "provider": "anthropic", "vision": True},
    {"id": "claude-haiku-4-5-20251001",  "label": "Claude Haiku 4.5",
     "provider": "anthropic", "vision": True},
    # ── Google ─────────────────────────────────────────────────
    {"id": "gemini-3-pro-preview",  "label": "Gemini 3 Pro — 1M context",
     "provider": "gemini",    "vision": True},
    {"id": "gemini-3-flash-preview","label": "Gemini 3 Flash — fast 1M",
     "provider": "gemini",    "vision": True},
    {"id": "gemini-2.5-pro",   "label": "Gemini 2.5 Pro",
     "provider": "gemini",    "vision": True},
    {"id": "gemini-2.5-flash", "label": "Gemini 2.5 Flash — cheap fast",
     "provider": "gemini",    "vision": True},
    # ── DeepSeek ───────────────────────────────────────────────
    {"id": "deepseek-chat",    "label": "DeepSeek V3.2 — cheapest strong",
     "provider": "deepseek",  "vision": False},
    {"id": "deepseek-reasoner","label": "DeepSeek R — cheap reasoning",
     "provider": "deepseek",  "vision": False},
]

PROVIDERS = ["openai", "anthropic", "gemini", "deepseek",
             "openrouter", "custom"]


def _hint(key: str) -> str:
    return "…" + key[-4:]


def get_prefs(user_id: str) -> Optional[dict]:
    """Raw row — internal use only (carries api_key)."""
    if not user_id:
        return None
    hit = _cache.get(user_id)
    if hit and time.monotonic() - hit[0] < _TTL:
        return hit[1]
    try:
        from app.database import db
        rows = db.execute_query(
            "SELECT mode, model, provider, api_key, base_url,"
            " key_hint, enabled, updated_at, last_used_at"
            " FROM user_llm_prefs WHERE user_id = :u",
            {"u": user_id})
        row = dict(rows[0]) if rows else None
    except Exception as exc:
        logger.warning("byok prefs read: %s", exc)
        row = None
    _cache[user_id] = (time.monotonic(), row)
    return row


def public_prefs(user_id: str) -> dict:
    """API-safe view — key_hint instead of api_key."""
    r = get_prefs(user_id) or {}
    return {"mode": r.get("mode", "platform"),
            "model": r.get("model"),
            "provider": r.get("provider"),
            "base_url": r.get("base_url"),
            "key_hint": r.get("key_hint"),
            "has_key": bool(r.get("api_key")),
            "enabled": bool(r.get("enabled", True)),
            "last_used_at": (str(r["last_used_at"])
                             if r.get("last_used_at") else None)}


def save_prefs(user_id: str, body: dict) -> dict:
    """Upsert mode/model/provider/base_url; api_key only written when
    a new one is supplied (blank keeps the stored key).

    'platform' mode is an admin privilege — platform keys are the
    site's spend. Non-admins are coerced to byok regardless of what
    the client sends (the /settings UI hides the option; this is the
    belt behind it)."""
    from app.database import db
    rows = db.execute_query(
        "SELECT role FROM users WHERE id = CAST(:u AS uuid)",
        {"u": user_id})
    role = rows[0]["role"] if rows else ""
    mode = ("byok" if body.get("mode") == "byok" else "platform")
    if role != "admin":
        mode = "byok"
    key = (body.get("api_key") or "").strip() or None
    db.execute_update(
        "INSERT INTO user_llm_prefs (user_id, mode, model, provider,"
        " api_key, base_url, key_hint, enabled, updated_at)"
        " VALUES (:u,:m,:mo,:p,:k,:b,:h,:e,now())"
        " ON CONFLICT (user_id) DO UPDATE SET"
        " mode=:m, model=:mo, provider=:p, base_url=:b, enabled=:e,"
        " api_key=COALESCE(:k, user_llm_prefs.api_key),"
        " key_hint=COALESCE(:h, user_llm_prefs.key_hint),"
        " updated_at=now()",
        {"u": user_id, "m": mode,
         "mo": (body.get("model") or "").strip() or None,
         "p": (body.get("provider") or "").strip() or None,
         "k": key,
         "b": (body.get("base_url") or "").strip() or None,
         "h": _hint(key) if key else None,
         "e": bool(body.get("enabled", True))})
    _cache.pop(user_id, None)
    return public_prefs(user_id)


def delete_prefs(user_id: str) -> None:
    from app.database import db
    db.execute_update(
        "DELETE FROM user_llm_prefs WHERE user_id = :u",
        {"u": user_id})
    _cache.pop(user_id, None)


def creds(user_id: str) -> Optional[dict]:
    """Call-scoped credentials for a user-triggered LLM call.
    Returns {model, api_key, api_base} or None → platform path."""
    r = get_prefs(user_id)
    if not r or not r.get("enabled"):
        return None
    if r.get("mode") == "byok":
        if not r.get("api_key"):
            return None
        try:
            from app.database import db
            db.execute_update(
                "UPDATE user_llm_prefs SET last_used_at=now()"
                " WHERE user_id = :u", {"u": user_id})
        except Exception:
            pass
        return {"model": r.get("model"),
                "api_key": r["api_key"],
                "api_base": r.get("base_url")}
    # platform mode — only a model pick, key stays platform's
    return {"model": r.get("model")} if r.get("model") else None


def platform_providers() -> list[str]:
    """Providers the platform itself holds keys for — the picker
    marks catalog models usable in 'platform' mode."""
    from app.llm import config as llm_config
    cfg = llm_config.effective()
    out = []
    if cfg.get("openai_api_key"):
        out.append("openai")
    if cfg.get("anthropic_api_key"):
        out.append("anthropic")
    # gemini/deepseek have no llm_admin_config columns — env-only keys;
    # litellm reads them straight from os.environ on the call
    if os.environ.get("GEMINI_API_KEY"):
        out.append("gemini")
    if os.environ.get("DEEPSEEK_API_KEY"):
        out.append("deepseek")
    return out
