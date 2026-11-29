"""Universe book — ops' single-book window onto every symbol.

`track_in_universe` fans every symbol that enters the system into an
admin-owned 'universe' portfolio (migration-free, lazy-created —
the futureStocks convention). Pinned here:

  A. book create   — lazy-created once, owned by the first active
                     admin; fallback = most-positioned book owner;
                     no owner → no-op
  B. member write  — holdings row (browsable) + positions tracking
                     unit (engine membership), both ON CONFLICT-safe
  C. never breaks  — a tracking failure must never propagate into
                     the caller's write path
  D. fan-out hooks — add_holding, mover promote, and symbol-tier
                     promote all route through it
"""
from __future__ import annotations

import pytest

from app.signals import symbol_tiers as ST


class FakeDB:
    """Named-param FakeDB routing the book lookup on params['b'] —
    'universe' and 'futureStocks' share the same SQL shape."""
    def __init__(self, books=None, admin="admin-1", owner="owner-1",
                 stock_id="stk-1"):
        self.books = books or {}          # {"universe": "pid-u"}
        self.admin = admin
        self.owner = owner
        self.stock_id = stock_id
        self.updates: list[tuple] = []

    def execute_query(self, sql, params=None):
        p = params or {}
        if "FROM portfolios WHERE name" in sql:
            pid = self.books.get(p.get("b"))
            return [{"id": pid}] if pid else []
        if "FROM users WHERE role" in sql:
            return [{"id": self.admin}] if self.admin else []
        if "FROM portfolios p" in sql:
            return [{"id": self.owner, "user_id": self.owner,
                     "n": 5}] if self.owner else []
        if "FROM stocks WHERE symbol" in sql:
            return [{"id": self.stock_id}] if self.stock_id else []
        if "JOIN portfolio_positions" in sql:
            return []   # not already a member
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params))
        return 1


def patch_db(monkeypatch, fake: FakeDB) -> FakeDB:
    import app.database
    monkeypatch.setattr(app.database, "db", fake)
    return fake


def _inserts(fake, table):
    return [p for sql, p in fake.updates
            if f"INSERT INTO {table}" in sql]


# -- A. lazy book creation --------------------------------------------------------

def test_first_track_creates_book_owned_by_admin(monkeypatch):
    fake = patch_db(monkeypatch, FakeDB(admin="the-admin"))
    ST.track_in_universe("NVDA", "user-add")
    books = _inserts(fake, "portfolios")
    assert len(books) == 1
    assert books[0]["u"] == "the-admin"
    assert books[0]["n"] == "universe"


def test_no_admin_falls_back_to_book_owner(monkeypatch):
    fake = patch_db(monkeypatch,
                    FakeDB(admin=None, owner="top-holder"))
    ST.track_in_universe("NVDA", "user-add")
    assert _inserts(fake, "portfolios")[0]["u"] == "top-holder"


def test_existing_book_not_recreated(monkeypatch):
    fake = patch_db(monkeypatch,
                    FakeDB(books={"universe": "pid-u"}))
    ST.track_in_universe("NVDA", "user-add")
    assert _inserts(fake, "portfolios") == []


def test_no_owner_is_a_noop(monkeypatch):
    fake = patch_db(monkeypatch, FakeDB(admin=None, owner=None))
    ST.track_in_universe("NVDA", "user-add")
    assert _inserts(fake, "portfolio_holdings") == []
    assert _inserts(fake, "portfolio_positions") == []


# -- B. member writes --------------------------------------------------------------

def test_track_writes_holdings_and_positions(monkeypatch):
    fake = patch_db(monkeypatch,
                    FakeDB(books={"universe": "pid-u"},
                           stock_id="stk-9"))
    ST.track_in_universe("nvda", "user-add")
    h = _inserts(fake, "portfolio_holdings")
    assert len(h) == 1 and h[0]["p"] == "pid-u" \
        and h[0]["s"] == "NVDA" and "user-add" in h[0]["n"]
    pos = _inserts(fake, "portfolio_positions")
    assert len(pos) == 1 and pos[0]["p"] == "pid-u" \
        and pos[0]["i"] == "stk-9"
    assert '"user-add"' in pos[0]["m"]
    # idempotent by construction — conflicts are no-ops, not errors
    assert all("ON CONFLICT" in sql for sql, _ in fake.updates
               if "INSERT INTO" in sql)


def test_track_without_stocks_row_writes_holdings_only(
        monkeypatch):
    """Positions need the stock_id FK; holdings don't (symbol FK) —
    a symbol with no stocks row still becomes browsable."""
    fake = patch_db(monkeypatch,
                    FakeDB(books={"universe": "pid-u"},
                           stock_id=None))
    ST.track_in_universe("ZZZZ", "user-add")
    assert len(_inserts(fake, "portfolio_holdings")) == 1
    assert _inserts(fake, "portfolio_positions") == []


# -- C. never breaks the caller ------------------------------------------------------

def test_tracking_failure_never_raises(monkeypatch):
    class BoomDB(FakeDB):
        def execute_update(self, sql, params=None):
            raise RuntimeError("db on fire")
    patch_db(monkeypatch, BoomDB())
    ST.track_in_universe("NVDA", "user-add")   # must not raise


# -- D. fan-out hooks -----------------------------------------------------------------

def test_promote_also_tracks_universe(monkeypatch):
    """A discovery promote lands in futureStocks AND universe —
    every symbol entering the system ends up in the ops book."""
    fake = patch_db(monkeypatch,
                    FakeDB(books={"futureStocks": "pid-f",
                                  "universe": "pid-u"}))

    class _Bar:
        close = 100.0
    import app.market_data.bars as bars_mod
    monkeypatch.setattr(bars_mod, "live",
                        lambda *a, **k: [_Bar()])

    assert ST.promote("NEWCO", "growth35%") is True
    pos = _inserts(fake, "portfolio_positions")
    assert any(p["p"] == "pid-u" for p in pos)
    h = _inserts(fake, "portfolio_holdings")
    assert any(p["p"] == "pid-u" for p in h)


@pytest.mark.asyncio
async def test_add_holding_fans_out_to_universe(monkeypatch):
    """The user write path calls track_in_universe after the
    positions mirror — source='user-add'."""
    from app.api import portfolio_api_v2 as P
    seen = []
    monkeypatch.setattr(ST, "track_in_universe",
                        lambda sym, src: seen.append((sym, src)))

    class PositionalFakeDB:
        def execute_query_positional(self, sql, params=None):
            if "FROM role_limits" in sql:
                return [{"max_portfolios": 2,
                         "max_holdings_per_portfolio": 15}]
            if "SELECT 1 FROM portfolios WHERE id" in sql:
                return [{"?column?": 1}]
            if "SELECT id FROM portfolio_holdings" in sql:
                return []
            if "COUNT(*) AS n" in sql:
                return [{"n": 0}]
            if "FROM stocks WHERE symbol" in sql:
                return [{"id": "stk-1"}]
            if "FROM portfolio_holdings_enriched" in sql:
                from datetime import datetime
                return [{
                    "id": "h-1", "portfolio_id": "p-1",
                    "symbol": "NVDA", "asset_type": "stock",
                    "shares_held": 1, "average_cost": 100,
                    "status": "active",
                    "created_at": datetime(2025, 1, 1),
                    "updated_at": datetime(2025, 1, 1), "notes": None,
                    "company_name": None, "exchange": None,
                    "sector": None, "industry": None,
                    "stock_currency": "USD", "total_cost": 100}]
            return []

        def execute_update_positional(self, sql, params=None):
            return 1

        def execute_query(self, sql, params=None):
            return []

        def execute_update(self, sql, params=None):
            return 1

    monkeypatch.setattr(
        "app.workers.job_producer.enqueue_fair_value_warmup",
        lambda *a, **k: None, raising=False)

    await P.add_holding(
        "p-1",
        P.HoldingCreate(symbol="nvda", shares_held=1,
                        average_cost=100),
        None, {"id": "u-1", "role": "basic"}, PositionalFakeDB())
    assert seen == [("nvda", "user-add")]
