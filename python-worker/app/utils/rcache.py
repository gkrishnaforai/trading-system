"""Redis JSON cache — fail-open read/write helper.

The cache is an optimization, never a failure path: every call
degrades to a clean miss when redis_url is unset or the broker is
down. Keys are namespaced `cal:v1:` for the calendar page so a
payload-shape change is a new prefix, not a migration.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)

_client = None


def _r():
    global _client
    if _client is None:
        try:
            import redis
            from app.config import settings
            url = (getattr(settings, "redis_url", "") or "").strip()
            if not url:
                return None
            _client = redis.Redis.from_url(
                url, decode_responses=True, socket_timeout=2)
        except Exception:
            return None
    return _client


def get_json(key: str) -> Optional[Any]:
    try:
        r = _r()
        if r is None:
            return None
        raw = r.get(key)
        return json.loads(raw) if raw else None
    except Exception:
        return None


def set_json(key: str, payload: Any, ttl_s: int) -> bool:
    try:
        r = _r()
        if r is None:
            return False
        r.set(key, json.dumps(payload, default=str), ex=ttl_s)
        return True
    except Exception as e:
        logger.warning("rcache set %s failed: %s", key, e)
        return False


def cal_key(*parts: Any) -> str:
    return "cal:v1:" + ":".join(str(p) for p in parts)
