"""app_errors journal — one row per error SIGNATURE, not per
occurrence (a repeated failure bumps the counter instead of flooding
the runbook). Mirrors custodian-watch's incident model: dedupe key,
first/last_seen, open/resolved lifecycle, and admin_note = the
human-written fix steps that persist across recurrences.

Contract: journal_error never raises — the error ledger must not
become a second failure mode.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid

logger = logging.getLogger(__name__)

# variable text that would splinter the signature into one row per
# occurrence — ids, emails, timestamps, numbers >3 digits, quoted
# strings. Order matters: replace longer patterns first.
_VOLATILE = [
    (re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}"
                r"-[0-9a-f]{12}", re.I), "<uuid>"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "<email>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?"), "<ts>"),
    (re.compile(r"'[^']{1,80}'"), "<?>"),
    (re.compile(r'"[^"]{1,80}"'), "<?>"),
    (re.compile(r"\b\d{4,}\b"), "<n>"),
]


def make_signature(kind: str, api_path: str | None,
                   detail_text: str) -> str:
    """Stable dedupe key — normalize volatile text so 'user 550e8400
    failed' and 'user 6ba7b810 failed' land on ONE row."""
    norm = (detail_text or "")[:300]
    for rx, sub in _VOLATILE:
        norm = rx.sub(sub, norm)
    raw = f"{kind}|{api_path or ''}|{norm.strip().lower()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def new_ref() -> str:
    """Short incident id the UI shows on 5xx — 'ref a3f9c2' — so a
    user's report joins to this row."""
    return uuid.uuid4().hex[:8]


def journal_error(db, *, kind: str, message: str,
                  api_path: str | None = None, page_path: str | None = None,
                  http_status: int | None = None, ref: str | None = None,
                  user_id: str | None = None, email: str | None = None,
                  role: str | None = None, user_agent: str | None = None,
                  detail: dict | None = None) -> str | None:
    """Upsert into app_errors; returns the ref for caller echo.
    A reopened signature clears resolved_at — a fix that didn't hold
    must not hide under the old resolution."""
    sig = make_signature(kind, api_path, json.dumps(detail or {})
                         if detail else message)
    ref = ref or new_ref()
    # bound each string value rather than the serialized blob — a
    # mid-string cut breaks the JSONB cast
    det = {k: (v[:4000] if isinstance(v, str) else v)
           for k, v in (detail or {}).items()}
    try:
        db.execute_update(
            """INSERT INTO app_errors
                 (signature, kind, ref, page_path, api_path,
                  http_status, message, detail, user_id, email,
                  role, user_agent)
               VALUES (:sig, :k, :r, :pp, :ap, :hs, :m,
                       CAST(:d AS jsonb), :u, :e, :ro, :ua)
               ON CONFLICT (signature) DO UPDATE SET
                 occurrences = app_errors.occurrences + 1,
                 last_seen = now(),
                 http_status = EXCLUDED.http_status,
                 message = EXCLUDED.message,
                 detail = EXCLUDED.detail,
                 resolved_at = NULL""",
            {"sig": sig, "k": kind, "r": ref,
             "pp": (page_path or "")[:200],
             "ap": (api_path or "")[:300],
             "hs": http_status, "m": (message or "")[:300],
             "d": json.dumps(det),
             "u": user_id, "e": email, "ro": role,
             "ua": (user_agent or "")[:300]})
    except Exception as exc:
        logger.warning("app_errors journal failed: %r", exc)
    return ref
