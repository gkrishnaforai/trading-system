"""sec-filings params seam — the backfill path. The same job serves
the cron sweep (bare call, defaults) and admin kicks
(params.symbols/days/max_filings). Parsing bugs here either widen
the LLM spend beyond what the operator asked or silently ignore
their scope — both are real-money outcomes, so the contract is
pinned."""
import asyncio
import app.api.board_api as ba


def _captured(monkeypatch):
    got = {}

    def fake_run(symbols, days=120, max_filings=3):
        got.update(symbols=symbols, days=days,
                   max_filings=max_filings)
        return {"analyzed": 0}

    async def fake_tracked():
        return ["AAA", "BBB"]

    import app.signals.earnings_release as er
    monkeypatch.setattr(er, "run", fake_run)
    monkeypatch.setattr(ba, "_tracked_symbols", fake_tracked)
    return got


def test_symbols_csv_splits_and_uppercases(monkeypatch):
    got = _captured(monkeypatch)
    asyncio.run(ba._j_sec_filings(
        {"symbols": "nvda, cohr ,", "days": 1500,
         "max_filings": 12}))
    assert got["symbols"] == ["NVDA", "COHR"]
    assert got["days"] == 1500 and got["max_filings"] == 12


def test_blank_symbols_falls_back_to_tracked(monkeypatch):
    got = _captured(monkeypatch)
    asyncio.run(ba._j_sec_filings({"symbols": "  "}))
    assert got["symbols"] == ["AAA", "BBB"]


def test_list_symbols_normalized(monkeypatch):
    got = _captured(monkeypatch)
    asyncio.run(ba._j_sec_filings({"symbols": [" nvda ", "x"]}))
    assert got["symbols"] == ["NVDA", "X"]


def test_no_params_cron_path_unchanged(monkeypatch):
    got = _captured(monkeypatch)
    asyncio.run(ba._j_sec_filings())
    assert got["symbols"] == ["AAA", "BBB"]
    assert got["days"] == 120 and got["max_filings"] == 3


def test_days_and_filings_clamped(monkeypatch):
    """Unbounded values are the LLM-spend footgun — a typo'd
    days=99999 or max_filings=99 must clamp, not multiply spend."""
    got = _captured(monkeypatch)
    asyncio.run(ba._j_sec_filings(
        {"symbols": "NVDA", "days": 99999, "max_filings": 99}))
    assert got["days"] == 2500 and got["max_filings"] == 20
    got = _captured(monkeypatch)
    asyncio.run(ba._j_sec_filings(
        {"symbols": "NVDA", "days": 0, "max_filings": 0}))
    assert got["days"] == 7 and got["max_filings"] == 1


def test_sec_filings_in_jobs_and_timeout():
    assert "sec-filings" in ba.JOBS
    assert ba._JOB_TIMEOUT["sec-filings"] >= 20 * 60
