"""Default-book lifecycle — first book becomes default, deleting the
default promotes the oldest survivor, the list orders default first.

Same convention as test_access_lifecycle: FakeDb records queries and
updates; endpoint functions are invoked directly with a fake user.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from decimal import Decimal

import pytest

from app.api import portfolio_api_v2 as api
from tests.test_access_lifecycle import FakeDb


def _user():
    return {"id": str(uuid.uuid4()), "role": "basic", "email": "u@x.io"}


@pytest.fixture(autouse=True)
def _patch(monkeypatch):
    monkeypatch.setattr(api, "audit_event", lambda *a, **k: None)
    monkeypatch.setattr(api, "_owns_book", lambda *a, **k: True)
    monkeypatch.setattr(api, "_limits",
                        lambda *a, **k: {"max_portfolios": None,
                                         "default_initial_capital": 10000,
                                         "max_holdings_per_portfolio": None})
    monkeypatch.setattr(api, "_admin_override", lambda u: u.get("role"))


def _create(db, name="book"):
    return asyncio.run(api.create_portfolio(
        api.PortfolioCreate(name=name), request=None,
        current_user=_user(), db=db))


def test_first_book_becomes_default():
    db = FakeDb(rows=[("COUNT(*) AS n", [{"n": 0}]),
                      ("FROM portfolio_summary",
                       [{"id": uuid.uuid4(), "name": "book",
                         "description": None, "portfolio_type": "custom",
                         "initial_capital": Decimal("0"),
                         "currency": "USD", "is_active": True,
                         "created_at": datetime.now(), "updated_at": datetime.now(),
                         "holdings_count": 0, "total_invested": 0,
                         "is_default": True}])])
    _create(db)
    ins = db.updated_matching("INSERT INTO portfolios")
    assert ins and ins[0][1][6] is True          # $7 = is_default


def test_second_book_not_default():
    db = FakeDb(rows=[("COUNT(*) AS n", [{"n": 1}]),
                      ("FROM portfolio_summary",
                       [{"id": uuid.uuid4(), "name": "book",
                         "description": None, "portfolio_type": "custom",
                         "initial_capital": Decimal("0"),
                         "currency": "USD", "is_active": True,
                         "created_at": datetime.now(), "updated_at": datetime.now(),
                         "holdings_count": 0, "total_invested": 0,
                         "is_default": False}])])
    _create(db)
    ins = db.updated_matching("INSERT INTO portfolios")
    assert ins and ins[0][1][6] is False


def test_deleting_default_promotes_oldest():
    db = FakeDb(rows=[("SELECT id, name, is_default, user_id",
                       [{"id": "x", "name": "old default",
                         "is_default": True, "user_id": "u1"}])])
    asyncio.run(api.delete_portfolio("x", request=None,
                                     current_user=_user(), db=db))
    promo = db.updated_matching("SET is_default = TRUE")
    assert promo and "ORDER BY created_at ASC" in promo[0][0]


def test_deleting_non_default_promotes_nothing():
    db = FakeDb(rows=[("SELECT id, name, is_default, user_id",
                       [{"id": "x", "name": "plain book",
                         "is_default": False, "user_id": "u1"}])])
    asyncio.run(api.delete_portfolio("x", request=None,
                                     current_user=_user(), db=db))
    assert not db.updated_matching("SET is_default = TRUE")


def test_list_orders_default_first():
    db = FakeDb(rows=[("FROM portfolio_summary", [])])
    asyncio.run(api.get_user_portfolios(current_user=_user(), db=db))
    q = db.queries[0][0]
    assert "is_default" in q
    assert "is_default AND user_id" in q      # scoped to own books
