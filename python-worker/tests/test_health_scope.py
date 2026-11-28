"""Company-health access scope — non-open roles only read symbols in
their own book (holdings ∪ watchlist); admin/open roles unrestricted.
The gate exists because the board API is reachable directly: URL-
hacking a ticker outside your book must return nothing."""
import asyncio

import pytest

from app.api import board_api as B


class FakeDB:
    """execute_query dispatches on SQL substrings, like the spine
    suite's fake — holdings for the scope query, health rows for the
    board query."""

    def __init__(self, holdings=("NVDA", "SMCI"), health_rows=()):
        self.holdings = holdings
        self.health_rows = health_rows
        self.health_sql_seen: list = []

    def execute_query(self, sql, params=None):
        if "portfolio_holdings" in sql:
            return [{"symbol": s} for s in self.holdings]
        if "company_health_quarterly" in sql:
            self.health_sql_seen.append((sql, params))
            return list(self.health_rows)
        return []

    def execute_update(self, sql, params=None):
        return 1

    def execute_many(self, sql, params_list):
        return len(params_list)


@pytest.fixture
def fake_db(monkeypatch):
    import app.database
    fake = FakeDB()
    monkeypatch.setattr(app.database, "db", fake)
    return fake


def test_open_role_unrestricted():
    assert B._health_scope(FakeDB(), {"id": "u1", "role": "admin"}) is None


def test_basic_scoped_to_book():
    scope = B._health_scope(FakeDB(), {"id": "u1", "role": "basic"})
    assert scope == {"NVDA", "SMCI"}


def test_empty_book_empty_scope():
    assert B._health_scope(
        FakeDB(holdings=()), {"id": "u1", "role": "basic"}) == set()


def test_board_scoped_filters_symbols(fake_db):
    """Mixed request keeps only in-book names; the health query itself
    must carry the filtered list — never an unfiltered table scan."""
    user = {"id": "u1", "role": "basic"}
    asyncio.run(B.company_health_board("NVDA,MSFT", user))
    assert fake_db.health_sql_seen
    params = fake_db.health_sql_seen[0][1]
    assert params == [["NVDA"]]


def test_board_fully_foreign_returns_empty(fake_db):
    """Every requested name out of scope → empty items, no query run."""
    res = asyncio.run(
        B.company_health_board("MSFT,AAPL", {"id": "u1", "role": "basic"}))
    assert res["items"] == []
    assert not fake_db.health_sql_seen


def test_board_no_param_scopes_to_book(fake_db):
    """No ?symbols → the board is the caller's whole book (scoped)."""
    asyncio.run(B.company_health_board(None, {"id": "u1", "role": "basic"}))
    assert fake_db.health_sql_seen[0][1] == [["NVDA", "SMCI"]]


def test_detail_403_outside_book(fake_db):
    with pytest.raises(Exception) as exc:
        asyncio.run(B.company_health_symbol(
            "MSFT", 8, {"id": "u1", "role": "basic"}))
    assert "403" in str(exc.value) or "add MSFT" in str(exc.value)


def test_detail_admin_passes_gate(fake_db):
    """Admin scope is None → the 403 branch is skipped; downstream
    queries return empty on the fake, not an exception."""
    res = asyncio.run(B.company_health_symbol(
        "MSFT", 8, {"id": "u1", "role": "admin"}))
    assert res["symbol"] == "MSFT"
    assert res["entity"] is None
