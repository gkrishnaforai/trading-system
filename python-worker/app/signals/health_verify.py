"""Company-health verification — the no-swallow layer.

Two jobs:

  verify_rows(rows) — pure invariant check over persisted
  company_health_quarterly rows. Every violation is named and
  returned; nothing is dropped or warned-away.

  run(symbols) — DB-backed verify-and-repair. Reads the latest
  non-superseded row per symbol plus staleness vs income_statements;
  every violation or stale period triggers ONE bounded rescore via
  company_health.score_symbol (supersede+insert is idempotent and
  preserves the ledger), then re-verifies. Rows that still violate
  raise a data_quality alert — they surface in /admin instead of
  silently persisting.

The live test suite (pytest -m live) and this job share the same
invariant functions, so "verify 10 stocks" and "nightly verify sweep"
are the same code path.
"""
from __future__ import annotations

import json
import logging
from datetime import date
from typing import Any, Optional

from app.signals.company_health import (
    _CATEGORIES, _CRITICAL, _LEG_WEIGHTS, _MIN_COVERAGE, _VERSION,
    _alert, _j,
)

logger = logging.getLogger(__name__)

_CONFIDENCE_BANDS = ((85.0, "high"), (60.0, "medium"), (0.0, "low"))
_TRENDS = {"new", "improving", "stable", "deteriorating"}


def _f(v) -> Optional[float]:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _conf_for(coverage_pct: Optional[float]) -> Optional[str]:
    if coverage_pct is None:
        return None
    for floor, label in _CONFIDENCE_BANDS:
        if coverage_pct >= floor:
            return label
    return "low"


def _cat_scores(row: dict) -> dict:
    cs = row.get("category_scores")
    if isinstance(cs, str):
        cs = json.loads(cs)
    return cs or {}


def _legs_of(cat: dict) -> list[dict]:
    return (cat or {}).get("legs") or []


def _json_list(v) -> list:
    if isinstance(v, str):
        v = json.loads(v)
    return v or []


def verify_rows(row: dict) -> list[str]:
    """Invariants for ONE persisted row — returns violation names.

    Each check is independent so a corrupt row reports every thing
    wrong with it, not just the first."""
    v: list[str] = []
    score = _f(row.get("score"))
    verdict = row.get("verdict")
    cov = _f(row.get("coverage_pct"))
    conf = row.get("confidence")
    cs = _cat_scores(row)
    avail = set(_json_list(row.get("available_legs")))
    missing = set(_json_list(row.get("missing_legs")))
    missing_cats = {m[4:] for m in missing
                    if isinstance(m, str) and m.startswith("cat:")}
    missing_legs = missing - {f"cat:{c}" for c in missing_cats}

    # -- scalar contracts ------------------------------------------
    if verdict == "scored":
        if score is None:
            v.append("scored_null_score")
        elif not 0 <= score <= 100:
            v.append("score_out_of_bounds")
        if cov is not None and cov < _MIN_COVERAGE * 100:
            v.append("scored_below_gate_coverage")
        for c in _CRITICAL:
            if (cs.get(c) or {}).get("score") is None:
                v.append(f"scored_missing_critical:{c}")
    elif verdict == "insufficient_data":
        if score is not None:
            v.append("insufficient_with_score")
    else:
        v.append(f"verdict_unknown:{verdict}")

    if cov is None:
        v.append("coverage_null")
    elif not 0 <= cov <= 100:
        # fractions (0-1) land here too — the units bug this job exists
        # to catch: a stored ratio renders as ~1% on the page
        v.append("coverage_out_of_bounds")
    if conf not in {"high", "medium", "low"}:
        v.append("confidence_unknown")
    elif cov is not None and _conf_for(cov) != conf:
        v.append("confidence_band_mismatch")

    # -- category math ----------------------------------------------
    scored_cats: dict[str, float] = {}
    scored_leg_names: set[str] = set()
    for cat, weight in _CATEGORIES.items():
        entry = cs.get(cat)
        if entry is None:
            if cat not in missing_cats:
                v.append(f"category_absent:{cat}")
            continue
        legs = _legs_of(entry)
        named = [lg for lg in legs if lg.get("name")]
        scored = [lg for lg in named
                  if _f(lg.get("score")) is not None]
        scored_leg_names.update(lg["name"] for lg in scored)
        for lg in scored:
            if not 0 <= _f(lg["score"]) <= 100:
                v.append(f"leg_score_bounds:{cat}:{lg['name']}")
        c_score = _f(entry.get("score"))
        if not named:
            if cat not in missing_cats:
                v.append(f"category_unmarked:{cat}")
        if c_score is None:
            if scored:
                v.append(f"cat_unscored_but_has_legs:{cat}")
        else:
            if not scored:
                v.append(f"cat_score_without_legs:{cat}")
            else:
                w = sum(_LEG_WEIGHTS.get(lg["name"], 1.0)
                        for lg in scored)
                recomputed = (sum(_f(lg["score"])
                                  * _LEG_WEIGHTS.get(lg["name"], 1.0)
                                  for lg in scored) / w if w else None)
                if recomputed is not None \
                        and abs(c_score - recomputed) > 0.15:
                    v.append(f"cat_score_math:{cat}")
            scored_cats[cat] = c_score

    # -- composite score recomputation -------------------------------
    if verdict == "scored" and score is not None and scored_cats:
        resolved_w = sum(_CATEGORIES[c] for c in scored_cats)
        recomputed = (sum(scored_cats[c] * _CATEGORIES[c]
                          for c in scored_cats) / resolved_w
                      if resolved_w else None)
        if recomputed is not None and abs(score - recomputed) > 1.5:
            v.append("score_math")
        exp_cov = resolved_w / sum(_CATEGORIES.values()) * 100 \
            if _CATEGORIES else None
        if cov is not None and exp_cov is not None \
                and abs(cov - exp_cov) > 0.6:
            v.append("coverage_math")

    # -- leg-name consistency ----------------------------------------
    # scored cats persist only scored legs; unscored cats persist all
    # theirs. So available_legs must equal the scored-name set exactly,
    # and no name may be both scored and missing.
    if avail != scored_leg_names:
        v.append("available_legs_mismatch")
    overlap = missing_legs & scored_leg_names
    if overlap:
        v.append(f"leg_scored_and_missing:{','.join(sorted(overlap))[:60]}")

    # -- journal chain -----------------------------------------------
    trend = row.get("trend")
    if trend is not None and trend not in _TRENDS:
        v.append(f"trend_unknown:{trend}")
    prev_s = _f(row.get("previous_score"))
    delta = _f(row.get("score_delta"))
    if score is not None and prev_s is not None and delta is not None:
        if abs(delta - (score - prev_s)) > 0.51:
            v.append("score_delta_math")
        exp = ("improving" if delta >= 5
               else "deteriorating" if delta <= -5 else "stable")
        if trend in _TRENDS and trend != exp:
            v.append("trend_delta_mismatch")
    elif score is not None and prev_s is None and trend not in (None, "new"):
        v.append("trend_without_prev")

    if row.get("score_version") != _VERSION:
        v.append("version_stale")
    return v


def _verify_symbol(db, symbol: str) -> dict[str, Any]:
    """All non-superseded rows for one symbol + journal-chain checks
    across rows (previous_score must equal the actual prior row)."""
    rows = db.execute_query(
        "SELECT symbol, period_end, score, verdict, coverage_pct,"
        " confidence, available_legs, missing_legs, category_scores,"
        " trend, previous_score, score_delta, score_version"
        " FROM company_health_quarterly"
        " WHERE symbol=:s AND NOT superseded"
        " ORDER BY period_end", {"s": symbol})
    out: dict[str, Any] = {"symbol": symbol, "violations": {}}
    prev_row: Optional[dict] = None
    for r in rows:
        vs = verify_rows(r)
        if prev_row is not None:
            ps = _f(r.get("previous_score"))
            actual = _f(prev_row.get("score"))
            if ps is not None and actual is not None \
                    and abs(ps - actual) > 0.51:
                vs.append("previous_score_chain")
        if vs:
            out["violations"][str(r["period_end"])] = vs
        prev_row = r

    # staleness — a newer canonical period exists that was never scored
    latest_stmt = db.execute_query(
        "SELECT max(fiscal_date_ending) AS pe FROM income_statements"
        " WHERE symbol=:s AND data_source='sec_edgar'",
        {"s": symbol})
    stmt_pe = (latest_stmt or [{}])[0].get("pe")
    scored_pe = rows[-1]["period_end"] if rows else None
    if stmt_pe is not None:
        stmt_pe = stmt_pe if isinstance(stmt_pe, date) \
            else date.fromisoformat(str(stmt_pe))
        scored_pe = (scored_pe if isinstance(scored_pe, date)
                     else date.fromisoformat(str(scored_pe))
                     if scored_pe else None)
        if scored_pe is None or stmt_pe > scored_pe:
            out["stale_period"] = str(stmt_pe)
    elif not rows:
        out["no_source"] = True
    return out


def run(symbols: Optional[list[str]] = None) -> dict[str, Any]:
    """Verify-and-repair sweep. Every violation or stale period gets
    one bounded rescore, then a re-verify; rows that still violate
    raise a data_quality alert — nothing is swallowed."""
    from app.database import db
    from app.signals import company_health
    if symbols is None:
        symbols = [r["symbol"] for r in db.execute_query(
            "SELECT DISTINCT symbol FROM company_health_quarterly"
            " WHERE NOT superseded")]
    report: dict[str, Any] = {"checked": 0, "clean": 0,
                            "rescored": [], "violations": {},
                            "errors": []}
    for sym in symbols:
        try:
            res = _verify_symbol(db, sym)
            report["checked"] += 1
            bad = bool(res["violations"]) or res.get("stale_period")
            if not bad:
                report["clean"] += 1
                continue
            # bounded repair: rescore once, re-verify once
            try:
                company_health.score_symbol(db, sym)
            except Exception as exc:
                report["errors"].append(f"{sym}: rescore {exc}")
                report["violations"][sym] = {
                    "_rescore_error": [str(exc)[:160]]}
                continue
            after = _verify_symbol(db, sym)
            report["rescored"].append(sym)
            if after["violations"] or after.get("stale_period"):
                report["violations"][sym] = after["violations"] or {
                    "stale": [after["stale_period"]]}
                _alert(db, sym, "data_quality",
                       f"{sym} health rows fail verification",
                       {"violations": after["violations"],
                        "stale": after.get("stale_period")})
            else:
                report["clean"] += 1
        except Exception as exc:
            logger.warning("verify %s failed: %s", sym, exc)
            report["errors"].append(f"{sym}: {exc}")
            try:
                _alert(db, sym, "data_quality",
                       f"{sym} health verification errored",
                       {"error": str(exc)[:200]})
            except Exception:
                pass
    report["rescored_n"] = len(report["rescored"])
    report["violations_n"] = len(report["violations"])
    return report
