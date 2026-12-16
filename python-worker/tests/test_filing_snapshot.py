"""filing_snapshot — the deterministic 2-minute brief.

Pinned behaviours:
  A. metric lines compose from canonical rows with yoy/qoq deltas
  B. quality rules fire on the advisor eyebrow-checks (FCF<0,
     receivables outpacing, margin compression, profit w/o cash)
  C. text flags carry verbatim sentences and respect negation —
     'no material weakness' is not a material-weakness tell
"""
from app.signals import filing_snapshot as FS


def _stmts():
    return {
        "income": [
            {"p": "2026-08", "rev": 13.6e9, "gp": 5.1e9,
             "oi": 4.2e9, "ni": 3.9e9},
            {"p": "2026-05", "rev": 11.3e9, "gp": 4.0e9,
             "oi": 3.1e9, "ni": 3.0e9},
            {"p": "2026-02", "rev": 10e9},
            {"p": "2025-11", "rev": 9e9},
            {"p": "2025-08", "rev": 8.7e9, "gp": 2.8e9,
             "oi": 2.1e9, "ni": 2.0e9}],
        "balance": [
            {"p": "2026-08", "cash": 9e9, "sti": 2e9, "ltd": 14e9,
             "recv": 9.5e9},
            {}, {}, {},
            {"p": "2025-08", "recv": 5e9, "ltd": 13e9}],
        "cashflow": [{"p": "2026-08", "ocf": 5.0e9, "fcf": 3.1e9,
                      "capex": 1.9e9}],
    }


def test_metric_lines_deltas_and_flags():
    lines, flags = FS._metric_lines(_stmts())
    assert any("revenue $13.60B" in l and "+56%" in l for l in lines)
    assert any("operating margin 30.9%" in l for l in lines)
    assert any("free cash flow $3.10B" in l for l in lines)
    assert any("cash + short-term $11.00B vs debt $14.00B" in l
               for l in lines)
    assert any("receivables outpacing" in f for f in flags)


def test_quality_flag_rules():
    # profit without cash conversion
    st = {"income": [{"p": "a", "rev": 1e9, "ni": 1e8}],
          "cashflow": [{"p": "a", "ocf": -5e7, "fcf": -9e7}],
          "balance": []}
    _, flags = FS._metric_lines(st)
    assert any("burning cash" in f for f in flags)
    # positive OCF eaten by capex
    st["cashflow"] = [{"p": "a", "ocf": 5e7, "fcf": -9e7}]
    _, flags = FS._metric_lines(st)
    assert any("FCF negative" in f for f in flags)


def test_text_flags_verbatim_and_negation():
    out = FS._text_flags(
        "The Company reaffirms its full-year guidance. "
        "We announced a workforce reduction affecting staff. "
        "There is no material weakness in controls.")
    names = [f["flag"] for f in out]
    assert "guidance language" in names
    assert "workforce reduction" in names
    assert "material weakness" not in names     # negated → not a tell
    pos = FS._text_flags(
        "Management identified a material weakness in controls.")
    assert "material weakness" in [f["flag"] for f in pos]
