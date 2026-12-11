"""Tier limits on portfolio writes — the soft-wall contract.

Migration 256 makes per-tier caps data (role_limits); the worker
enforces at request time on the two write paths. Pinned here:

  A. _limits       — role row wins, basic fallback for unknown roles,
                     hardcoded fallback when the table is empty,
                     NULL means unlimited
  B. create        — at-cap → 403 with the upgrade-shaped detail;
                     under-cap → writes; NULL → no cap check at all
  C. add_holding   — per-book cap → 403; under-cap proceeds past the
                     count check
  D. 403 shape     — {error, message, used, limit, role, upgrade_to}
                     so the UI can render the next tier's gain
"""
from __future__ import annotations

from datetime import datetime

import pytest
from fastapi import HTTPException

from app.api import portfolio_api_v2 as P


class FakeDB:
    """Positional FakeDB — routes on SQL substrings; per-role
    role_limits rows simulate the IN/ORDER BY lookup, counters are
    canned numbers, writes record."""
    def __init__(self, limits=None, portfolios_n=0, holdings_n=0,
                 owns=True, summary_row=None, known_symbol=True):
        self.limits = limits if limits is not None else {
            "basic": {"role": "basic", "max_portfolios": 2,
                      "max_holdings_per_portfolio": 15},
            "advanced": {"role": "advanced", "max_portfolios": 5,
                         "max_holdings_per_portfolio": 50},
            "super-user": {"role": "super-user", "max_portfolios": 10,
                           "max_holdings_per_portfolio": 100},
            "admin": {"role": "admin", "max_portfolios": None,
                      "max_holdings_per_portfolio": None},
        }
        self.portfolios_n = portfolios_n
        self.holdings_n = holdings_n
        self.owns = owns
        self.summary_row = summary_row
        self.known_symbol = known_symbol
        self.updates: list[tuple] = []

    def execute_query_positional(self, sql, params=None):
        if "FROM role_limits" in sql:
            role = (params or ["basic"])[0]
            row = self.limits.get(role) or self.limits.get("basic")
            return [row] if row else []
        if "COUNT(*) AS n FROM portfolios" in sql:
            return [{"n": self.portfolios_n}]
        if "COUNT(*) AS n FROM portfolio_holdings" in sql:
            return [{"n": self.holdings_n}]
        if "SELECT 1 FROM portfolios WHERE id" in sql:
            return [{"?column?": 1}] if self.owns else []
        if "SELECT id FROM portfolio_holdings WHERE portfolio_id" in sql:
            return []   # no duplicate
        if "FROM portfolio_summary" in sql:
            return [self.summary_row] if self.summary_row else []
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


_SUMMARY = {
    "id": "p-1", "name": "book", "description": None,
    "portfolio_type": "custom", "initial_capital": 10000,
    "currency": "USD", "is_active": True,
    "created_at": datetime(2025, 1, 1), "updated_at": datetime(2025, 1, 1),
    "holdings_count": 0, "total_invested": 0,
}


# -- A. _limits -----------------------------------------------------------------

def test_limits_role_row_wins():
    lim = P._limits(FakeDB(), "advanced")
    assert lim["max_portfolios"] == 5 \
        and lim["max_holdings_per_portfolio"] == 50


def test_limits_unknown_role_degrades_to_basic():
    lim = P._limits(FakeDB(), "ghost-tier")
    assert lim["max_portfolios"] == 2


def test_limits_empty_table_uses_hardcoded_fallback():
    lim = P._limits(FakeDB(limits={}), "basic")
    assert lim == dict(P._LIMITS_FALLBACK)


def test_limits_admin_is_unlimited():
    lim = P._limits(FakeDB(), "admin")
    assert lim["max_portfolios"] is None \
        and lim["max_holdings_per_portfolio"] is None


# -- D. the 403 contract ---------------------------------------------------------

def test_limit_403_carries_upgrade_shape():
    with pytest.raises(HTTPException) as ei:
        P._limit_403("portfolio", 2, 2, "basic")
    assert ei.value.status_code == 403
    d = ei.value.detail
    assert d["error"] == "portfolio_limit"
    assert d["used"] == 2 and d["limit"] == 2 and d["role"] == "basic"
    assert d["upgrade_to"] == "advanced"
    # the why + the way out — both must survive into the copy
    assert "2" in d["message"] and "basic" in d["message"]
    assert "advanced" in d["message"] and "admin" in d["message"]


def test_limit_403_top_tier_says_contact_admin():
    """super-user's next tier IS admin — no self-serve upgrade exists,
    so the copy must point at the admin directly."""
    with pytest.raises(HTTPException) as ei:
        P._limit_403("portfolio", 10, 10, "super-user")
    d = ei.value.detail
    assert d["upgrade_to"] == "admin"
    assert "Contact your admin" in d["message"]
    assert "Upgrade" not in d["message"]


def test_limit_403_holdings_speaks_positions():
    with pytest.raises(HTTPException) as ei:
        P._limit_403("holdings", 15, 15, "basic")
    d = ei.value.detail
    assert d["error"] == "holdings_limit"
    assert "position" in d["message"] and "advanced" in d["message"]


def test_limit_403_upgrade_chain():
    assert P._NEXT_TIER == {"basic": "advanced",
                            "advanced": "super-user",
                            "super-user": "admin"}


# -- B. create_portfolio -----------------------------------------------------------

@pytest.mark.asyncio
async def test_create_at_cap_403s_before_insert():
    db = FakeDB(portfolios_n=2)
    with pytest.raises(HTTPException) as ei:
        await P.create_portfolio(
            P.PortfolioCreate(name="book3"), None, _user("basic"), db)
    assert ei.value.status_code == 403
    assert ei.value.detail["error"] == "portfolio_limit"
    # nothing was written — the wall precedes the INSERT
    assert not any("INSERT INTO portfolios" in sql
                   for sql, _ in db.updates)


@pytest.mark.asyncio
async def test_create_under_cap_writes():
    db = FakeDB(portfolios_n=1, summary_row=_SUMMARY)
    out = await P.create_portfolio(
        P.PortfolioCreate(name="book2"), None, _user("basic"), db)
    assert out.name == "book"
    assert any("INSERT INTO portfolios" in sql
               for sql, _ in db.updates)


@pytest.mark.asyncio
async def test_create_admin_ignores_count():
    """NULL cap → the count result is irrelevant; a huge existing
    count must not block."""
    db = FakeDB(portfolios_n=999, summary_row=_SUMMARY)
    out = await P.create_portfolio(
        P.PortfolioCreate(name="ops"), None, _user("admin"), db)
    assert out.name == "book"


@pytest.mark.asyncio
async def test_create_advanced_has_five():
    db = FakeDB(portfolios_n=4, summary_row=_SUMMARY)
    await P.create_portfolio(
        P.PortfolioCreate(name="book5"), None,
        _user("advanced"), db)          # 4/5 — allowed
    db2 = FakeDB(portfolios_n=5)
    with pytest.raises(HTTPException) as ei:
        await P.create_portfolio(
            P.PortfolioCreate(name="book6"), None,
            _user("advanced"), db2)     # 5/5 — denied
    assert ei.value.detail["limit"] == 5
    assert ei.value.detail["upgrade_to"] == "super-user"


# -- C. add_holding ----------------------------------------------------------------

def _holding(sym="NVDA"):
    return P.HoldingCreate(symbol=sym, asset_type="stock",
                           shares_held=1, average_cost=100)


@pytest.mark.asyncio
async def test_add_holding_at_cap_403s():
    db = FakeDB(holdings_n=15)
    with pytest.raises(HTTPException) as ei:
        await P.add_holding("p-1", _holding(), None,
                            _user("basic"), db)
    assert ei.value.status_code == 403
    assert ei.value.detail["error"] == "holdings_limit"
    assert ei.value.detail["limit"] == 15
    assert not any("INSERT INTO portfolio_holdings" in sql
                   for sql, _ in db.updates)


@pytest.mark.asyncio
async def test_add_holding_under_cap_proceeds():
    """14/15 — passes the wall and reaches the stocks vivify write."""
    db = FakeDB(holdings_n=14)
    try:
        await P.add_holding("p-1", _holding(), None,
                            _user("basic"), db)
    except Exception:
        pass    # downstream fakes aren't the point — the wall is
    assert any("INSERT INTO stocks" in sql or
               "INSERT INTO portfolio_holdings" in sql
               for sql, _ in db.updates)


@pytest.mark.asyncio
async def test_add_holding_admin_ignores_count():
    db = FakeDB(holdings_n=500)
    try:
        await P.add_holding("p-1", _holding(), None,
                            _user("admin"), db)
    except Exception:
        pass
    assert any("INSERT INTO portfolio_holdings" in sql or
               "INSERT INTO stocks" in sql
               for sql, _ in db.updates)


@pytest.mark.asyncio
async def test_add_holding_ownership_checked_first():
    """A 404 for someone else's book must fire before any limit
    talk — the wall never reveals other users' usage."""
    db = FakeDB(holdings_n=999, owns=False)
    with pytest.raises(HTTPException) as ei:
        await P.add_holding("p-1", _holding(), None,
                            _user("basic"), db)
    assert ei.value.status_code == 404


# -- limits read surface ------------------------------------------------------------

@pytest.mark.asyncio
async def test_limits_endpoint_reports_usage():
    db = FakeDB(portfolios_n=1)
    out = await P.portfolio_limits(_user("basic"), db)
    assert out["role"] == "basic"
    assert out["used_portfolios"] == 1
    assert out["max_portfolios"] == 2
    assert out["max_holdings_per_portfolio"] == 15
    assert out["upgrade_to"] == "advanced"


def test_limits_carries_capital_preset():
    """289 — the create form's prefilled capital is data, not a
    hardcoded 100000 for every tier."""
    lim = P._limits(FakeDB(limits={
        "basic": {"role": "basic", "max_portfolios": 2,
                  "max_holdings_per_portfolio": 15,
                  "default_initial_capital": 10000},
        "advanced": {"role": "advanced", "max_portfolios": 5,
                     "max_holdings_per_portfolio": 50,
                     "default_initial_capital": 100000},
    }), "advanced")
    assert lim["default_initial_capital"] == 100000


def test_limits_missing_preset_falls_back():
    lim = P._limits(FakeDB(limits={
        "basic": {"role": "basic", "max_portfolios": 2,
                  "max_holdings_per_portfolio": 15,
                  "default_initial_capital": None},
    }), "basic")
    assert lim["default_initial_capital"] == 10000
