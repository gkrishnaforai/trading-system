"""Portfolio CRUD — the full write surface, not just the caps.

test_portfolio_tier_limits.py pins the tier walls; this pins
everything around them:

  A. reads         — admin sees ALL books (unfiltered), basic is
                     scoped to their own
  B. delete book   — ownership before delete, FK cascade is the
                     DB's job; audit records it
  C. update        — 404 on missing holding; a successful PUT
                     rewrites holdings AND the positions mirror —
                     the signal layer must stay in step
  D. delete hold   — holdings row + positions mirror both removed,
                     scoped to the caller's book ONLY — the
                     universe book keeps the symbol (additive-only)
  E. duplicates    — re-adding an existing symbol 400s, not dupes
  F. role edge     — role-less dict degrades to basic caps; admin
                     bypasses ownership; super-user's real numbers
"""
from __future__ import annotations

from datetime import datetime

import pytest
from fastapi import HTTPException

from app.api import portfolio_api_v2 as P


class FakeDB:
    """Positional FakeDB covering every query the write surface
    issues. `owns` drives the ownership check; `existing` drives
    the duplicate/existence lookups; `book_row`/`holding_row` are
    the pre-write reads."""
    def __init__(self, owns=True, existing=False, book_row=None,
                 holding_row=None, limits=None,
                 portfolios_n=0, holdings_n=0, known_symbol=True):
        self.owns = owns
        self.existing = existing
        self.known_symbol = known_symbol
        self.book_row = book_row or {
            "id": "p-1", "name": "book"}
        self.holding_row = holding_row
        self.limits = limits or {
            "basic": {"max_portfolios": 2,
                      "max_holdings_per_portfolio": 15},
            "super-user": {"max_portfolios": 10,
                           "max_holdings_per_portfolio": 100},
            "admin": {"max_portfolios": None,
                      "max_holdings_per_portfolio": None},
        }
        self.portfolios_n = portfolios_n
        self.holdings_n = holdings_n
        self.updates: list[tuple] = []

    def execute_query_positional(self, sql, params=None):
        if "FROM role_limits" in sql:
            role = (params or ["basic"])[0]
            row = self.limits.get(role) or self.limits.get("basic")
            return [row] if row else []
        if "SELECT 1 FROM portfolios WHERE id" in sql:
            return [{"?column?": 1}] if self.owns else []
        if "SELECT id, name FROM portfolios WHERE id" in sql:
            return [self.book_row] if self.book_row else []
        if "SELECT id, name, is_default, user_id" in sql:
            return [{**self.book_row, "is_default": False,
                     "user_id": "u-1"}] if self.book_row else []
        if "SELECT id FROM portfolio_holdings WHERE portfolio_id" in sql:
            return [{"id": "h-1"}] if self.existing else []
        if "COUNT(*) AS n FROM portfolios" in sql:
            return [{"n": self.portfolios_n}]
        if "COUNT(*) AS n FROM portfolio_holdings" in sql:
            return [{"n": self.holdings_n}]
        if "FROM portfolio_holdings ph" in sql or \
                "FROM portfolio_holdings_enriched" in sql:
            return [self.holding_row] if self.holding_row else []
        if "FROM portfolio_summary" in sql:
            return []
        if "FROM stocks WHERE symbol" in sql:
            return [{"id": "stk-1"}] if self.known_symbol else []
        return []

    def execute_update_positional(self, sql, params=None):
        self.updates.append((sql, params))
        return 1

    def execute_query(self, sql, params=None):
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params))
        return 1


def _user(role="basic"):
    return {"id": "u-1", "role": role, "username": "u",
            "email": "u@x.com"}


def _holding(sym="NVDA", shares=1, cost=100):
    return P.HoldingCreate(symbol=sym, asset_type="stock",
                           shares_held=shares, average_cost=cost)


_HOLDING_ROW = {
    "id": "h-1", "portfolio_id": "p-1", "symbol": "NVDA",
    "asset_type": "stock", "shares_held": 5, "average_cost": 120,
    "total_cost": 600,
    "status": "active", "created_at": datetime(2025, 1, 1),
    "updated_at": datetime(2025, 1, 2), "notes": "n",
    "company_name": "NVIDIA", "exchange": "NASDAQ",
    "sector": "Tech", "industry": "Semi", "stock_currency": "USD",
}


def _writes(fake, needle):
    return [(sql, p) for sql, p in fake.updates if needle in sql]


# -- A. reads — who sees which books ----------------------------------------------

@pytest.mark.asyncio
async def test_list_scope_flag_by_role():
    """The same statement serves both: adm flag decides whether the
    user_id predicate applies."""
    captured = []

    class SpyDB(FakeDB):
        def execute_query(self, sql, params=None):
            captured.append(params)
            return []

    await P.get_user_portfolios(_user("admin"), SpyDB())
    assert captured[-1]["adm"] is True
    await P.get_user_portfolios(_user("basic"), SpyDB())
    assert captured[-1]["adm"] is False


def test_owns_book_admin_bypass():
    db = FakeDB(owns=False)
    assert P._owns_book(db, "anyone-elses", _user("admin")) is True
    assert P._owns_book(db, "anyone-elses", _user("basic")) is False


# -- B. delete book -----------------------------------------------------------------

@pytest.mark.asyncio
async def test_delete_book_requires_ownership():
    db = FakeDB(owns=False)
    with pytest.raises(HTTPException) as ei:
        await P.delete_portfolio("p-1", None, _user(), db)
    assert ei.value.status_code == 404
    assert _writes(db, "DELETE FROM portfolios") == []


@pytest.mark.asyncio
async def test_delete_book_owner_deletes():
    db = FakeDB(owns=True)
    out = await P.delete_portfolio("p-1", None, _user(), db)
    assert "deleted" in out["message"]
    sql, params = _writes(db, "DELETE FROM portfolios")[0]
    assert params == ["p-1"]


@pytest.mark.asyncio
async def test_rename_returns_str_id():
    """portfolio_summary hands back a UUID object — the response
    model types id as str, and pydantic won't coerce for you.
    Regression: PATCH used to 500 on ResponseValidationError."""
    import uuid as _uuid
    class DB(FakeDB):
        def execute_query_positional(self, sql, params=None):
            if "FROM portfolio_summary" in sql:
                return [{
                    "id": _uuid.uuid4(), "name": "renamed",
                    "description": None, "portfolio_type": "custom",
                    "initial_capital": 0, "currency": "USD",
                    "is_active": True,
                    "created_at": datetime(2025, 1, 1),
                    "updated_at": datetime(2025, 1, 1),
                    "holdings_count": 0, "total_invested": 0,
                    "is_default": False,
                }]
            return super().execute_query_positional(sql, params)
    db = DB(owns=True)
    out = await P.patch_portfolio(
        "p-1", P.PortfolioPatch(name="renamed"), None, _user(), db)
    assert isinstance(out["id"], str) and out["name"] == "renamed"


@pytest.mark.asyncio
async def test_rename_empty_name_400s():
    db = FakeDB(owns=True)
    with pytest.raises(HTTPException) as ei:
        await P.patch_portfolio(
            "p-1", P.PortfolioPatch(name="  "), None, _user(), db)
    assert ei.value.status_code == 400


@pytest.mark.asyncio
async def test_delete_book_admin_deletes_any():
    db = FakeDB(owns=False)   # not the admin's book — bypass wins
    out = await P.delete_portfolio("p-1", None,
                                   _user("admin"), db)
    assert "deleted" in out["message"]


# -- C. update holding ---------------------------------------------------------------

@pytest.mark.asyncio
async def test_update_missing_holding_404s():
    db = FakeDB(existing=False)
    with pytest.raises(HTTPException) as ei:
        await P.update_holding("p-1", "nvda", _holding(),
                               None, _user(), db)
    assert ei.value.status_code == 404
    assert _writes(db, "UPDATE portfolio_holdings") == []


@pytest.mark.asyncio
async def test_update_rewrites_holdings_and_mirror():
    """A PUT must keep the signal-layer mirror in step — one write
    to portfolio_holdings, one to portfolio_positions."""
    db = FakeDB(existing=True, holding_row=_HOLDING_ROW)
    out = await P.update_holding("p-1", "nvda",
                                 _holding(shares=5, cost=120),
                                 None, _user(), db)
    assert out.shares_held == 5
    upd = _writes(db, "UPDATE portfolio_holdings")
    mir = _writes(db, "UPDATE portfolio_positions")
    assert len(upd) == 1 and upd[0][1][:2] == [5, 120]
    assert len(mir) == 1 and mir[0][1][:2] == [5.0, 120.0]


# -- D. delete holding — and what it must NOT touch --------------------------------

@pytest.mark.asyncio
async def test_delete_holding_missing_404s():
    db = FakeDB(existing=False)
    with pytest.raises(HTTPException) as ei:
        await P.delete_holding("p-1", "nvda", None, _user(), db)
    assert ei.value.status_code == 404
    assert _writes(db, "DELETE") == []


@pytest.mark.asyncio
async def test_delete_holding_removes_row_and_mirror():
    db = FakeDB(existing=True)
    out = await P.delete_holding("p-1", "nvda", None, _user(), db)
    assert "deleted" in out["message"]
    h = _writes(db, "DELETE FROM portfolio_holdings")
    m = _writes(db, "DELETE FROM portfolio_positions")
    assert len(h) == 1 and h[0][1] == ["p-1", "NVDA"]
    assert len(m) == 1 and m[0][1] == ["NVDA", "p-1"]


@pytest.mark.asyncio
async def test_delete_never_touches_universe_book():
    """The universe semantic: a user removing THEIR holding must
    delete from their book only — every delete statement is scoped
    to the caller's portfolio_id. 'universe' never appears."""
    db = FakeDB(existing=True)
    await P.delete_holding("p-1", "nvda", None, _user(), db)
    for sql, params in _writes(db, "DELETE"):
        assert "universe" not in sql.lower()
        assert "p-1" in params


# -- E. duplicates --------------------------------------------------------------------

@pytest.mark.asyncio
async def test_add_existing_symbol_400s():
    db = FakeDB(existing=True)
    with pytest.raises(HTTPException) as ei:
        await P.add_holding("p-1", _holding(), None, _user(), db)
    assert ei.value.status_code == 400
    assert "already exists" in ei.value.detail
    assert _writes(db, "INSERT INTO portfolio_holdings") == []


@pytest.mark.asyncio
async def test_add_unknown_symbol_non_admin_404s():
    """Universe admission is admin-only — a user typing a ticker that
    isn't in stocks gets the 'ask your admin' denial, no vivify."""
    db = FakeDB(known_symbol=False)
    with pytest.raises(HTTPException) as ei:
        await P.add_holding("p-1", _holding("ANT"), None, _user(), db)
    assert ei.value.status_code == 404
    assert "isn't in the system" in ei.value.detail["message"]
    assert _writes(db, "INSERT INTO stocks") == []
    assert _writes(db, "INSERT INTO portfolio_holdings") == []


@pytest.mark.asyncio
async def test_add_unknown_symbol_admin_vivifies():
    """The admin admission path — typing a fresh ticker in an admin's
    book admits it to the universe (stocks insert runs)."""
    db = FakeDB(known_symbol=False, holding_row=_HOLDING_ROW)
    await P.add_holding("p-1", _holding("ANT"), None,
                        _user("admin"), db)
    assert _writes(db, "INSERT INTO stocks")
    assert _writes(db, "INSERT INTO portfolio_holdings")


# -- F. role edges ----------------------------------------------------------------------

def test_roleless_user_degrades_to_basic():
    """A user dict with no role gets basic's caps — the JWT gate is
    upstream, but the degrade path is still pinned."""
    lim = P._limits(FakeDB(), "basic")
    assert lim["max_portfolios"] == 2
    # _admin_override: no role key → 'basic'
    assert P._admin_override({"id": "u"}) == "basic"


@pytest.mark.asyncio
async def test_super_user_gets_ten_books():
    """The pro tier's real numbers — 9/10 creates, 10/10 denies."""
    db = FakeDB(portfolios_n=9,
                book_row={"id": "p-x", "name": "b"})
    # needs a summary row for the create response — reuse holding
    # shape via portfolio_summary route returning _SUMMARY-like row
    class DB(FakeDB):
        def execute_query_positional(self, sql, params=None):
            if "FROM portfolio_summary" in sql:
                return [{
                    "id": "p-9", "name": "b", "description": None,
                    "portfolio_type": "custom",
                    "initial_capital": 10000, "currency": "USD",
                    "is_active": True,
                    "created_at": datetime(2025, 1, 1),
                    "updated_at": datetime(2025, 1, 1),
                    "holdings_count": 0, "total_invested": 0}]
            return super().execute_query_positional(sql, params)
    await P.create_portfolio(
        P.PortfolioCreate(name="b10"), None,
        _user("super-user"), DB(portfolios_n=9))
    db2 = FakeDB(portfolios_n=10)
    with pytest.raises(HTTPException) as ei:
        await P.create_portfolio(
            P.PortfolioCreate(name="b11"), None,
            _user("super-user"), db2)
    assert ei.value.detail["limit"] == 10


@pytest.mark.asyncio
async def test_super_user_hundred_holdings():
    db = FakeDB(holdings_n=100)
    with pytest.raises(HTTPException) as ei:
        await P.add_holding("p-1", _holding(), None,
                            _user("super-user"), db)
    assert ei.value.detail["limit"] == 100
