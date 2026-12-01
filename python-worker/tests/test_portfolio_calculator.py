"""portfolio_calculator — the live metrics path.

provider.refresh_prices → update_portfolio_holdings reads the real
schema (portfolio_positions JOIN stocks) and writes back via
INSERT ... ON CONFLICT (portfolio_id, stock_id). Pins:

  A. happy path    — every position upserts computed metrics
  B. math          — current_value / unrealized P&L / percent are
                     derived, not stored inputs
  C. price failure — a fetch error writes NULL metrics, never
                     crashes the batch
  D. row failure   — one bad position can't abort the rest
  E. single        — update_holding_metrics targets one row and
                     404s-style raises when it isn't there
"""
from __future__ import annotations

import pytest

from app.exceptions import DatabaseError
from app.services import portfolio_calculator as pc


class FakeDB:
    """Covers the two queries the metrics path issues: the positions
    read and the upsert write. `rows` is the positions result;
    `writes` captures every upsert for assertion."""
    def __init__(self, rows=None, fail_on_write=False):
        self.rows = rows or []
        self.fail_on_write = fail_on_write
        self.writes: list[tuple] = []

    def execute_query(self, sql, params=None):
        if "FROM portfolio_positions" in sql:
            return self.rows
        return []

    def execute_update(self, sql, params=None):
        self.writes.append((sql, params))
        if self.fail_on_write:
            raise RuntimeError("boom")
        return 1


class FakePrices:
    """data_source seam — dict of symbol → price (or exception)."""
    def __init__(self, prices=None):
        self.prices = prices or {}

    def fetch_current_price(self, symbol):
        v = self.prices.get(symbol)
        if isinstance(v, Exception):
            raise v
        return {"price": v} if v is not None else None


def _svc(monkeypatch, fake_db, prices=None):
    # patch the factory BEFORE construction — the real one eagerly
    # initializes provider adapters (network/config we don't need)
    monkeypatch.setattr(pc, "get_data_source",
                        lambda: FakePrices(prices))
    svc = pc.PortfolioCalculatorService()
    monkeypatch.setattr(pc, "db", fake_db)
    return svc


def _pos(symbol="NVDA", qty=10, avg=100.0, stock_id="s-1"):
    return {"holding_id": "h-1", "symbol": symbol, "quantity": qty,
            "avg_price": avg, "stock_id": stock_id}


def _upsert_params(fake_db):
    return [p for sql, p in fake_db.writes
            if "INSERT INTO portfolio_positions" in sql]


# -- A+B. happy path + derived math -------------------------------------------------

def test_updates_every_position_with_computed_metrics(monkeypatch):
    fake = FakeDB(rows=[_pos("NVDA", qty=10, avg=100.0),
                        _pos("AAPL", qty=5, avg=200.0, stock_id="s-2")])
    svc = _svc(monkeypatch, fake, {"NVDA": 110.0, "AAPL": 180.0})

    assert svc.update_portfolio_holdings("p-1") == 2
    upserts = _upsert_params(fake)
    assert len(upserts) == 2
    nvda, aapl = upserts
    # 10×110 = 1100 value; cost 1000 → +100 (+10%)
    assert nvda["current_value"] == 1100.0
    assert nvda["unrealized_gain_loss"] == pytest.approx(100.0)
    assert nvda["unrealized_gain_loss_percent"] == pytest.approx(10.0)
    # a loss round-trips too: 5×180 = 900 vs cost 1000 → −100 (−10%)
    assert aapl["current_value"] == 900.0
    assert aapl["unrealized_gain_loss"] == pytest.approx(-100.0)
    assert aapl["unrealized_gain_loss_percent"] == pytest.approx(-10.0)


# -- C. price failure — NULL metrics, batch survives --------------------------------

def test_price_fetch_error_writes_null_metrics_and_continues(
        monkeypatch):
    fake = FakeDB(rows=[_pos("NVDA"),
                        _pos("AAPL", stock_id="s-2")])
    svc = _svc(monkeypatch, fake,
               {"NVDA": RuntimeError("provider down"),
                "AAPL": 200.0})

    assert svc.update_portfolio_holdings("p-1") == 2
    upserts = _upsert_params(fake)
    assert upserts[0]["current_price"] is None
    assert upserts[0]["current_value"] is None
    assert upserts[0]["unrealized_gain_loss"] is None
    assert upserts[1]["current_price"] == 200.0


def test_none_price_payload_also_nulls_metrics(monkeypatch):
    fake = FakeDB(rows=[_pos("NVDA")])
    svc = _svc(monkeypatch, fake, {"NVDA": None})
    svc.update_portfolio_holdings("p-1")
    assert _upsert_params(fake)[0]["current_value"] is None


# -- D. row failure — one bad position can't abort the batch ------------------------

def test_upsert_failure_continues_with_other_rows(monkeypatch):
    calls = []

    class FlakyDB(FakeDB):
        def execute_update(self, sql, params=None):
            calls.append(params["stock_id"])
            if params["stock_id"] == "s-1":
                raise RuntimeError("constraint")
            return 1

    fake = FlakyDB(rows=[_pos("NVDA", stock_id="s-1"),
                         _pos("AAPL", stock_id="s-2")])
    svc = _svc(monkeypatch, fake, {"NVDA": 1.0, "AAPL": 1.0})

    # s-1's upsert raised → not counted; s-2 still written
    assert svc.update_portfolio_holdings("p-1") == 1
    assert calls == ["s-1", "s-2"]


# -- E. single-holding path -----------------------------------------------------------

def test_update_holding_metrics_unknown_holding_raises(monkeypatch):
    svc = _svc(monkeypatch, FakeDB(rows=[]))
    with pytest.raises(DatabaseError):
        svc.update_holding_metrics("h-missing")


def test_update_holding_metrics_upserts_that_row(monkeypatch):
    fake = FakeDB(rows=[{**_pos("NVDA", qty=4, avg=50.0),
                         "portfolio_id": "p-9"}])
    svc = _svc(monkeypatch, fake, {"NVDA": 75.0})

    assert svc.update_holding_metrics("h-1") is True
    p = _upsert_params(fake)[0]
    assert p["portfolio_id"] == "p-9"
    # 4×75 = 300 value; cost 200 → +100 (+50%)
    assert p["current_value"] == 300.0
    assert p["unrealized_gain_loss_percent"] == pytest.approx(50.0)
