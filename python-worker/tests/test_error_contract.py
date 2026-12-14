"""Error contract — the app_errors ledger (dedupe by signature),
the global 5xx sanitizer, and the sliding-session refresh.

Same FakeDb trick as test_access_lifecycle: functions resolve
`from app.database import db` at call time, so the module attr swap
intercepts everything while we assert on SQL + behavior.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.utils import errlog


class FakeDb:
    def __init__(self, rows=()):
        self._rows = list(rows)
        self.queries = []
        self.updates = []

    def execute_query(self, q, p=None):
        self.queries.append((q, p))
        for key, val in self._rows:
            if key in q:
                return val
        return []

    def execute_query_positional(self, q, p=None):
        return self.execute_query(q, p)

    def execute_update(self, q, p=None):
        self.updates.append((q, p))
        return 1

    def updated_matching(self, needle):
        return [u for u in self.updates if needle in u[0]]


# --- signature normalization ----------------------------------------

def test_signature_collapses_volatile_text():
    """Same error, different ids/emails/timestamps → ONE row."""
    a = errlog.make_signature(
        "api", "/x", "user 550e8400-e29b-41d4-a716-446655440000 "
        "a@x.io failed at 2025-01-01 10:00")
    b = errlog.make_signature(
        "api", "/x", "user 6ba7b810-9dad-11d1-80b4-00c04fd430c8 "
        "b@y.io failed at 2025-02-02 11:11")
    assert a == b


def test_signature_separates_real_differences():
    a = errlog.make_signature("api", "/x", "connection refused")
    b = errlog.make_signature("api", "/x", "timeout")
    c = errlog.make_signature("api", "/y", "connection refused")
    assert a != b and a != c


def test_journal_upserts_with_ref():
    db = FakeDb()
    ref = errlog.journal_error(
        db, kind="api", message="down", api_path="/p",
        http_status=500, detail={"raw": "boom"})
    assert ref and len(ref) == 8
    ins = db.updated_matching("INSERT INTO app_errors")
    assert ins and "ON CONFLICT (signature)" in ins[0][0]
    assert "resolved_at = NULL" in ins[0][0]   # recurrence reopens


def test_journal_never_raises():
    class Broken:
        def execute_update(self, *a, **k):
            raise RuntimeError("db dead")
    # a dead DB degrades to log-only — the ledger must not become a
    # second failure mode
    ref = errlog.journal_error(Broken(), kind="api", message="x")
    assert ref


# --- errors ingest ---------------------------------------------------

def _ingest(body, token=None, db=None):
    import app.database as dbmod
    dbmod.db = db or FakeDb()
    from app.api.board_api import errors_ingest
    req = SimpleNamespace(
        headers={"authorization": f"Bearer {token}"} if token else {},
        url=SimpleNamespace(path="/api/v1/board/errors"))
    return asyncio.run(errors_ingest(req, body))


def test_ingest_attributes_from_verified_token():
    """Identity comes from the bearer token — client-sent identity
    fields are ignored (no impersonation)."""
    from app.utils import auth as A
    uid = str(uuid.uuid4())
    token = A.create_access_token(
        data={"sub": uid, "email": "real@x.io", "role": "basic"})
    db = FakeDb()
    _ingest({"kind": "client", "message": "boom",
             "email": "forged@evil.io", "user_id": "forged"},
            token=token, db=db)
    ins = db.updated_matching("INSERT INTO app_errors")[0][1]
    assert ins["u"] == uid and ins["e"] == "real@x.io"


def test_ingest_anonymous_still_lands():
    db = FakeDb()
    out = _ingest({"kind": "client", "message": "anon error"}, db=db)
    assert out == {"ok": True}
    ins = db.updated_matching("INSERT INTO app_errors")[0][1]
    assert ins["u"] is None and ins["e"] is None


# --- activity ingest --------------------------------------------------

def _activity(body, token=None, db=None):
    import app.database as dbmod
    dbmod.db = db or FakeDb()
    from app.api.board_api import activity_ingest
    req = SimpleNamespace(
        headers={"authorization": f"Bearer {token}"} if token
                 else {"user-agent": "pytest"},
        client=SimpleNamespace(host="1.2.3.4"))
    return asyncio.run(activity_ingest(req, body))


def test_activity_journals_page_view_with_sym():
    from app.utils import auth as A
    uid = str(uuid.uuid4())
    token = A.create_access_token(
        data={"sub": uid, "email": "u@x.io", "role": "basic"})
    db = FakeDb()
    out = _activity({"path": "/equity", "sym": "nvda",
                     "ref": "book"}, token=token, db=db)
    assert out == {"ok": True}
    ins = db.updated_matching("INSERT INTO user_audit_log")[0][1]
    assert ins["v"] == "page_view"
    assert ins["u"] == uid and ins["e"] == "u@x.io"
    det = json.loads(ins["d"])
    assert det["path"] == "/equity" and det["sym"] == "NVDA"
    assert det["ref"] == "book"


def test_activity_anonymous_and_bad_path():
    db = FakeDb()
    out = _activity({"path": "/portfolio-equity"}, db=db)
    assert out == {"ok": True}
    ins = db.updated_matching("INSERT INTO user_audit_log")[0][1]
    assert ins["u"] is None
    assert json.loads(ins["d"])["path"] == "/portfolio-equity"
    # non-path input is refused — pings can't write arbitrary events
    assert _activity({"path": "http://evil"}, db=db) == {"ok": False}


def test_activity_invalid_sym_dropped():
    db = FakeDb()
    _activity({"path": "/equity", "sym": "'; drop table--"}, db=db)
    det = json.loads(
        db.updated_matching("INSERT INTO user_audit_log")[0][1]["d"])
    assert "sym" not in det          # SYM_RE gate dropped it


# --- session refresh --------------------------------------------------

def _refresh(user_row, token_claims):
    import app.database as dbmod
    dbmod.db = FakeDb()          # surfaces_for lookup
    db = FakeDb(rows=[("FROM users",
                       [user_row] if user_row else [])])
    from app.api.portfolio_api_v2 import session_refresh
    return asyncio.run(session_refresh(token_claims, db))


def test_refresh_mints_fresh_token_same_jti():
    """The whole point of refresh: same session row (jti), fresh iat
    + re-stamped claims — permission edits propagate without a
    re-login."""
    from app.utils import auth as A
    uid = str(uuid.uuid4())
    user = {"id": uid, "username": "u", "email": "u@x.io",
            "role": "advanced", "email_verified": True,
            "full_name": "U", "is_active": True,
            "created_at": None}
    out = _refresh(user, {"id": uid, "jti": "sess123"})
    tok = out["access_token"]
    payload = A.verify_token(tok)
    assert payload["jti"] == "sess123"
    assert payload["role"] == "advanced"
    assert "surfaces" in payload


def test_refresh_missing_user_401s():
    with pytest.raises(HTTPException) as ei:
        _refresh(None, {"id": str(uuid.uuid4()), "jti": "x"})
    assert ei.value.status_code == 401
