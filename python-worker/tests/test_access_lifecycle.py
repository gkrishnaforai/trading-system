"""Access + user-lifecycle contract — session revocation, the
verify-deadline enforcement job, and admin guards (delete/role).

Everything runs against a FakeDb — the functions under test resolve
`from app.database import db` at call time, so patching the module
attr intercepts every query while we assert on the SQL contract.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.utils import auth as A


class FakeDb:
    """execute_query → first matching substring wins; every call is
    journaled so tests assert on the SQL contract, not just results."""

    def __init__(self, rows=()):
        self._rows = list(rows)      # [(substring, [dict,...]), ...]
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

    def execute_update_positional(self, q, p=None):
        return self.execute_update(q, p)

    def updated_matching(self, needle):
        return [u for u in self.updates if needle in u[0]]


def _uid():
    return str(uuid.uuid4())


def _creds(token):
    return SimpleNamespace(credentials=token)


def _session_token(uid, jti=None):
    return A.create_access_token(
        data={"sub": uid, "email": f"{uid[:8]}@x.io", "jti": jti})


# --- get_current_user: revocation contract -------------------------

def _gcu(token, db):
    import app.database as dbmod
    dbmod.db = db          # module attr swap — resolved at call time
    return asyncio.run(A.get_current_user(_creds(token)))


def test_healthy_session_passes():
    uid, jti = _uid(), "jt" + uuid.uuid4().hex[:6]
    db = FakeDb(rows=[("WHERE id = CAST(:u AS uuid)",
                       [{"is_active": True,
                         "sessions_invalidated_at": None,
                         "sess_revoked": None}])])
    out = _gcu(_session_token(uid, jti), db)
    assert out["id"] == uid


def test_inactive_account_rejected():
    uid = _uid()
    db = FakeDb(rows=[("FROM users",
                       [{"is_active": False,
                         "sessions_invalidated_at": None,
                         "sess_revoked": None}])])
    with pytest.raises(HTTPException) as ei:
        _gcu(_session_token(uid, "j1"), db)
    assert ei.value.status_code == 401


def test_watermark_kills_pre_revocation_tokens():
    """Token minted BEFORE sessions_invalidated_at dies — the whole
    point of 'revoke all'."""
    uid = _uid()
    db = FakeDb(rows=[("FROM users",
                       [{"is_active": True,
                         "sessions_invalidated_at":
                             datetime.now() + timedelta(minutes=1),
                         "sess_revoked": None}])])
    with pytest.raises(HTTPException) as ei:
        _gcu(_session_token(uid, "j2"), db)
    assert ei.value.status_code == 401


def test_revoked_jti_kills_one_session():
    uid = _uid()
    db = FakeDb(rows=[("FROM users",
                       [{"is_active": True,
                         "sessions_invalidated_at": None,
                         "sess_revoked": datetime.now()}])])
    with pytest.raises(HTTPException):
        _gcu(_session_token(uid, "j3"), db)


def test_fresh_login_after_revoke_survives():
    """Re-login mints iat AFTER the watermark — revoke all signs the
    user out, it does not ban them (is_active is the ban)."""
    uid = _uid()
    db = FakeDb(rows=[("FROM users",
                       [{"is_active": True,
                         "sessions_invalidated_at":
                             datetime.now() - timedelta(days=1),
                         "sess_revoked": None}])])
    out = _gcu(_session_token(uid, "j4"), db)
    assert out["id"] == uid


def test_purpose_token_is_not_a_session():
    uid = _uid()
    vt = A.create_verify_token(uid, "a@b.c")
    db = FakeDb()
    with pytest.raises(HTTPException) as ei:
        _gcu(vt, db)
    assert ei.value.status_code == 401
    assert db.queries == []        # rejected before any DB lookup


# --- verify_deadline job -------------------------------------------

def _run_deadline(db, sent):
    import app.database as dbmod
    dbmod.db = db
    import app.utils.mailer as M
    M.send = lambda *a, **k: (sent.append(a) or True)
    import app.utils.auth as AU
    AU.audit_event = lambda *a, **k: None
    AU.create_verify_token = lambda u, e: "tok"
    from app.support.verify_deadline import run
    return run()


def test_deadline_reminder_and_deactivate():
    uid1, uid2 = _uid(), _uid()
    db = FakeDb(rows=[
        ("verify_reminded_at IS NULL",
         [{"id": uid1, "email": "due@x.io", "first_name": "D",
           "verify_deadline": datetime.now()}]),
        ("verify_deadline <= now()",
         [{"id": uid2, "email": "old@x.io", "first_name": "O"}]),
    ])
    sent = []
    out = _run_deadline(db, sent)
    assert out == {"reminded": 1, "deactivated": 1}
    # reminder: fresh link + deadline stamp
    assert len(sent) == 2                          # reminder + notice
    assert db.updated_matching("verify_reminded_at")
    # deactivate: is_active off, watermark bumped, sessions revoked,
    # audit journaled
    act = db.updated_matching("is_active = false")
    assert act and "sessions_invalidated_at = now()" in act[0][0]
    assert db.updated_matching("UPDATE user_sessions SET revoked_at")


def test_deadline_queries_only_touch_unverified_active():
    """The job's WHERE clauses are the safety net — verified or
    already-inactive rows must be structurally out of scope."""
    db = FakeDb()
    _run_deadline(db, [])
    due_q, exp_q = db.queries[0][0], db.queries[1][0]
    for q in (due_q, exp_q):
        assert "email_verified = false" in q
        assert "is_active = true" in q


# --- admin guards ---------------------------------------------------

def _patch_user(uid, body, admin_id, db):
    import app.database as dbmod
    dbmod.db = db
    import app.utils.auth as AU
    AU.audit_event = lambda *a, **k: None
    from app.api.board_api import access_user_patch
    return asyncio.run(access_user_patch(uid, body, {"id": admin_id}))


def test_self_patch_blocked():
    uid = _uid()
    with pytest.raises(HTTPException) as ei:
        _patch_user(uid, {"role": "basic"}, uid, FakeDb())
    assert ei.value.status_code == 400


def test_role_change_invalidates_sessions():
    """Privilege changes kill live sessions — the old JWT keeps stale
    role/surfaces claims for up to ~7d otherwise."""
    uid, admin = _uid(), _uid()
    db = FakeDb(rows=[("FROM roles WHERE name", [{"x": 1}])])
    _patch_user(uid, {"role": "advanced"}, admin, db)
    role_upd = db.updated_matching("SET role = :r")
    assert role_upd and "sessions_invalidated_at = now()" in role_upd[0][0]
    assert db.updated_matching("UPDATE user_sessions SET revoked_at")


def test_last_admin_cannot_be_deleted():
    uid, admin = _uid(), _uid()
    db = FakeDb(rows=[
        ("count(*) AS n", [{"n": 0}]),
        ("FROM users",
         [{"id": uid, "email": "a@x.io", "role": "admin",
           "is_active": True}]),
    ])
    import app.database as dbmod
    dbmod.db = db
    from app.api.board_api import access_user_delete
    with pytest.raises(HTTPException) as ei:
        asyncio.run(access_user_delete(uid, {"id": admin}))
    assert ei.value.status_code == 400
    assert "last active admin" in ei.value.detail


def test_delete_removes_sessions_and_row():
    uid, admin = _uid(), _uid()
    db = FakeDb(rows=[
        ("FROM users",
         [{"id": uid, "email": "g@x.io", "role": "basic",
           "is_active": True}]),
    ])
    import app.database as dbmod
    dbmod.db = db
    from app.api.board_api import access_user_delete
    out = asyncio.run(access_user_delete(uid, {"id": admin}))
    assert out["deleted"] == "g@x.io"
    assert db.updated_matching("DELETE FROM user_sessions")
    assert db.updated_matching("DELETE FROM users")


def test_self_delete_blocked():
    uid = _uid()
    import app.database as dbmod
    dbmod.db = FakeDb()
    from app.api.board_api import access_user_delete
    with pytest.raises(HTTPException) as ei:
        asyncio.run(access_user_delete(uid, {"id": uid}))
    assert ei.value.status_code == 400


# --- role permission edits -----------------------------------------

def _role_put(name, body, db):
    import app.database as dbmod
    dbmod.db = db
    from app.api.board_api import access_role_put
    return asyncio.run(access_role_put(name, body))


def test_role_surface_change_invalidates_holders():
    """Narrowing a role's surfaces must kill sessions for every user
    holding it — JWTs stamp surfaces at login, so a holder would keep
    the OLD broader set until expiry otherwise."""
    db = FakeDb(rows=[("FROM roles WHERE name",
                       [{"permissions": {"surfaces": ["chart"]},
                         "description": "d"}])])
    _role_put("basic", {"surfaces": ["themes"]}, db)
    mark = db.updated_matching("UPDATE users SET sessions_invalidated_at")
    assert mark and "WHERE role = :r" in mark[0][0]
    rev = db.updated_matching("UPDATE user_sessions SET revoked_at")
    assert rev and "WHERE role = :r" in rev[0][0]


def test_role_notifications_change_keeps_sessions():
    """Notifications are checked server-side at send time — no JWT
    claim, no reason to sign holders out."""
    db = FakeDb(rows=[("FROM roles WHERE name",
                       [{"permissions": {"surfaces": ["chart"]},
                         "description": "d"}])])
    _role_put("basic", {"notifications": {"alerts": True}}, db)
    assert not db.updated_matching("sessions_invalidated_at")


def test_unknown_surface_rejected():
    db = FakeDb(rows=[("FROM roles WHERE name",
                       [{"permissions": {}, "description": "d"}])])
    with pytest.raises(HTTPException) as ei:
        _role_put("basic", {"surfaces": ["teleport"]}, db)
    assert ei.value.status_code == 400
    assert not db.updates
