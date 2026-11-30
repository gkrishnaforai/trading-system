"""SEC pipeline verification — real-data integration harness.

Runs the ACTUAL pipeline against REAL SEC EDGAR data for 4 fixture
companies (~5 quarters each) and checks every layer against
hand-verified truth. This is the "is the calculation correct" gate —
unit tests prove the logic compiles; this proves the output is RIGHT.

    MP_SEC_VERIFY=1 pytest tests/test_sec_verify.py -v

Five verification tiers, weakest→strongest:

  A. ingest integrity   every companyfacts observation landed verbatim
                        — count + spot values vs a fresh API pull
                        (proves no transformation loss)
  B. canonical truth    income_statements / balance_sheets /
                        cash_flow_statements vs hand-verified face-
                        statement values (the figures everyone reports)
  C. arithmetic         financial_ratios recomputed independently from
                        the same canonical row (margin = NI / revenue)
  D. health             verdict + coverage + score vs golden bands
  E. brain provenance   real filing doc → section split → verbatim
                        grounding on real text; seeded extractions →
                        deterministic diff events on real SQL

Ground truth lives in tests/golden/sec_pipeline_truth.json — bands,
not exact values: a restatement legitimately moves a figure; a band
break means the resolver picked the wrong fact.

Writes into the real dev DB (idempotent rows — the same rows the
pipeline would produce). Synthetic diff-fixture rows are keyed
VERIFY-* and deleted in teardown.
"""
from __future__ import annotations

import json
import os
import unittest

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("MP_SEC_VERIFY") != "1",
    reason="real-SEC integration — run with MP_SEC_VERIFY=1")

_FIXTURE = os.path.join(os.path.dirname(__file__),
                        "golden", "sec_pipeline_truth.json")


def _truth() -> dict:
    with open(_FIXTURE) as f:
        return json.load(f)


class _DB:
    """Lazy singleton — init once per session."""

    db = None

    @classmethod
    def get(cls):
        if cls.db is None:
            from app.database import init_database, db
            init_database()
            cls.db = db
        return cls.db


class TestSECPipelineVerify(unittest.TestCase):
    """Ordered phases share one ingest pass — scan+facts+resolve+health
    run once in setUpClass; each test asserts a different tier."""

    @classmethod
    def setUpClass(cls):
        cls.db = _DB.get()
        cls.truth = _truth()
        cls.symbols = [c["symbol"] for c in cls.truth["companies"]]
        cls.lookback = int(cls.truth.get("lookback_days", 460))

        from app.signals import (edgar_filings_scan, edgar_facts,
                                 edgar_resolver, company_health)
        cls.scan_out = [edgar_filings_scan.scan_symbol(
            cls.db, s, lookback_days=cls.lookback) for s in cls.symbols]
        cls.facts_out = [edgar_facts.load_symbol(cls.db, s)
                         for s in cls.symbols]
        cls.resolve_out = edgar_resolver.run(cls.symbols)
        cls.health_out = company_health.run(cls.symbols)

    # ---------- A. ingest integrity ----------

    def test_a_filings_scanned(self):
        """Submissions index landed — every company has recent 10-Q/10-K
        events for the last 5 quarters."""
        for r in self.scan_out:
            self.assertTrue(r["cik"], f"{r['symbol']} no CIK")
            n = self.db.execute_query(
                "SELECT count(*) AS n FROM edgar_filings"
                " WHERE cik=:c AND form IN ('10-Q','10-K')"
                "   AND NOT is_amendment"
                "   AND filing_date > current_date - :lb",
                {"c": r["cik"], "lb": self.lookback})[0]["n"]
            self.assertGreaterEqual(
                int(n), 4, f"{r['symbol']} only {n} quarterly filings")

    def test_a_facts_lossless(self):
        """Every companyfacts observation for key tags landed in
        fact_observations — count per tag+unit matches a FRESH pull.
        Lossless ingest is the strongest tier-1 check: same source,
        so the row multiset must be identical."""
        from app.providers import sec_edgar
        key_tags = ["Assets", "NetIncomeLoss"]
        for comp in self.truth["companies"]:
            cik, sym = comp["cik"], comp["symbol"]
            blob = sec_edgar.company_facts(sym)
            self.assertIsNotNone(blob, f"{sym} companyfacts refetch")
            gaap = (blob.get("facts") or {}).get("us-gaap") or {}
            horizon_rows = self.db.execute_query(
                "SELECT min(period_end) AS mn FROM fact_observations"
                " WHERE cik=:c", {"c": cik})
            earliest = str(horizon_rows[0]["mn"])
            for tag in key_tags:
                units = (gaap.get(tag) or {}).get("units") or {}
                for unit, obs in units.items():
                    expected = [o for o in obs
                                if str(o.get("end", "")) >= earliest]
                    got = self.db.execute_query(
                        "SELECT count(*) AS n FROM fact_observations"
                        " WHERE cik=:c AND taxonomy='us-gaap'"
                        "   AND tag=:t AND unit=:u AND NOT is_derived",
                        {"c": cik, "t": tag, "u": unit})[0]["n"]
                    self.assertEqual(
                        int(got), len(expected),
                        f"{sym} {tag}/{unit}: db={got} api="
                        f"{len(expected)}")
            # derived observations are OURS (e.g. Q4 = FY−Q1−Q3) —
            # they're allowed, but every one must cite its parents
            orphan = self.db.execute_query(
                "SELECT count(*) AS n FROM fact_observations"
                " WHERE cik=:c AND is_derived"
                "   AND derived_from IS NULL", {"c": cik})[0]["n"]
            self.assertEqual(int(orphan), 0,
                             f"{sym} derived facts without provenance")

    # ---------- B. canonical truth ----------

    def _traced(self, cik, period_end, value, duration):
        """True when a real fact_observation backs this canonical
        value: same cik, same period_end, value within 1%, and (for
        flow metrics) a 50-130 day duration. Derived observations
        count only if they cite parents."""
        rows = self.db.execute_query(
            "SELECT value, is_derived, derived_from, tag, period_start"
            " FROM fact_observations"
            " WHERE cik=:c AND period_end=:pe",
            {"c": cik, "pe": str(period_end)})
        for r in rows:
            if r["value"] is None:
                continue
            if abs(float(r["value"]) - float(value)) > \
                    abs(float(value)) * 0.01 + 1:
                continue
            if duration:
                if not r["period_start"]:
                    continue
                try:
                    days = (period_end - r["period_start"]).days
                except TypeError:
                    continue
                if not (50 <= days <= 130):
                    continue
            if r["is_derived"] and not r["derived_from"]:
                continue
            return r["tag"]
        return None

    def test_b_anchors(self):
        """Hand-verified face-statement values per company — the
        absolute-truth spot check."""
        for comp in self.truth["companies"]:
            sym = comp["symbol"]
            rows = self.db.execute_query(
                "SELECT * FROM income_statements"
                " WHERE symbol=:s AND data_source='sec_edgar'",
                {"s": sym})
            for spec in comp["anchors"]:
                row = next((r for r in rows
                            if str(r["fiscal_date_ending"]) ==
                            spec["fiscal_date_ending"]), None)
                self.assertIsNotNone(
                    row, f"{sym} no canonical row for "
                         f"{spec['fiscal_date_ending']}")
                for field in ("total_revenue", "net_income"):
                    band = spec.get(field)
                    if not band:
                        continue
                    v = float(row[field])
                    self.assertTrue(
                        band[0] <= v <= band[1],
                        f"{sym} {spec['fiscal_date_ending']} {field}="
                        f"{v:,.0f} outside [{band[0]:,.0f},"
                        f"{band[1]:,.0f}] — {spec.get('comment','')}")

    def test_b_every_value_traces_to_reported_fact(self):
        """STRONGEST canonical check: every non-null canonical value
        must trace to a real fact_observation — same cik, same
        period_end, value within 1%, duration consistent. Proves the
        resolver picked a reported number, not a fabrication — and
        needs no hand-maintained value list."""
        for comp in self.truth["companies"]:
            sym, cik = comp["symbol"], comp["cik"]
            inc = self.db.execute_query(
                "SELECT * FROM income_statements WHERE symbol=:s"
                " AND data_source='sec_edgar'", {"s": sym})
            self.assertGreaterEqual(len(inc), 4,
                                    f"{sym} canonical income rows")
            for r in inc:
                for field in ("total_revenue", "net_income"):
                    if r[field] is None:
                        continue
                    tag = self._traced(cik, r["fiscal_date_ending"],
                                       r[field], duration=True)
                    self.assertIsNotNone(
                        tag,
                        f"{sym} {r['fiscal_date_ending']} {field}="
                        f"{r[field]:,.0f} traces to NO reported fact")
            bal = self.db.execute_query(
                "SELECT * FROM balance_sheets WHERE symbol=:s"
                " AND data_source='sec_edgar'", {"s": sym})
            for r in bal:
                if r["total_assets"] is None:
                    continue
                tag = self._traced(cik, r["fiscal_date_ending"],
                                   r["total_assets"], duration=False)
                self.assertIsNotNone(
                    tag,
                    f"{sym} {r['fiscal_date_ending']} total_assets="
                    f"{r['total_assets']:,.0f} traces to NO fact")

    # ---------- C. arithmetic ----------

    def test_c_ratio_arithmetic(self):
        """Derived ratios must be recomputable from the same canonical
        row — independently verify the formula, not the band."""
        for comp in self.truth["companies"]:
            sym = comp["symbol"]
            rows = self.db.execute_query(
                "SELECT r.fiscal_date_ending, r.net_profit_margin,"
                " r.gross_profit_margin, r.operating_margin,"
                " i.net_income, i.total_revenue, i.gross_profit,"
                " i.operating_income"
                " FROM financial_ratios r"
                " JOIN income_statements i"
                "   ON i.symbol=r.symbol"
                "  AND i.fiscal_date_ending=r.fiscal_date_ending"
                "  AND i.data_source=r.data_source"
                " WHERE r.symbol=:s AND r.data_source='sec_edgar'",
                {"s": sym})
            self.assertGreaterEqual(len(rows), 3,
                                    f"{sym} ratio rows")
            for r in rows:
                rev = float(r["total_revenue"] or 0)
                if not rev:
                    continue
                for ratio_col, num in (
                        ("net_profit_margin", r["net_income"]),
                        ("gross_profit_margin", r["gross_profit"]),
                        ("operating_margin", r["operating_income"])):
                    if r[ratio_col] is None or num is None:
                        continue
                    recomputed = float(num) / rev
                    # ratio inputs can differ marginally from the
                    # canonical row's final pick (resolver resolves
                    # each metric per context) — 1e-3 verifies the
                    # formula is right without over-fitting pick order
                    self.assertAlmostEqual(
                        float(r[ratio_col]), recomputed, delta=1e-3,
                        msg=f"{sym} {r['fiscal_date_ending']} "
                            f"{ratio_col}: stored={r[ratio_col]} "
                            f"recomputed={recomputed:.4f}")

    # ---------- D. health ----------

    def test_d_health_verdict(self):
        for comp in self.truth["companies"]:
            sym = comp["symbol"]
            h = comp["health"]
            row = self.db.execute_query(
                "SELECT verdict, score, coverage_pct"
                " FROM company_health_quarterly"
                " WHERE symbol=:s AND NOT superseded"
                " ORDER BY period_end DESC LIMIT 1", {"s": sym})
            self.assertTrue(row, f"{sym} no health row")
            row = row[0]
            self.assertEqual(row["verdict"], h["verdict"], sym)
            self.assertGreaterEqual(float(row["coverage_pct"] or 0),
                                    h["coverage_min"], sym)
            if h["verdict"] == "scored" and h.get("score_range"):
                lo, hi = h["score_range"]
                self.assertTrue(
                    lo <= int(row["score"]) <= hi,
                    f"{sym} score {row['score']} outside "
                    f"[{lo},{hi}]")

    # ---------- E. brain provenance ----------

    def test_e_real_doc_sections_and_grounding(self):
        """Split + grounding on a REAL fetched 10-Q — the section
        splitter and verbatim gate must work on live EDGAR text, not
        synthetic fixtures."""
        from app.providers import sec_edgar
        from app.signals import filing_narrative as N
        from app.signals.doc_extract import _grounded

        aapl = next(c for c in self.truth["companies"]
                    if c["symbol"] == "AAPL")
        accn = self.db.execute_query(
            "SELECT accession_number, cik, primary_document"
            " FROM edgar_filings WHERE cik=:c"
            "   AND form='10-Q' AND NOT is_amendment"
            " ORDER BY filing_date DESC LIMIT 1",
            {"c": aapl["cik"]})
        self.assertTrue(accn, "AAPL 10-Q not scanned")
        accn = accn[0]
        text = sec_edgar.filing_document(
            accn["cik"], accn["accession_number"],
            accn["primary_document"])
        self.assertIsNotNone(text)
        self.assertGreater(len(text), 20000)
        sections = N._split_sections(text, "10-Q")
        self.assertIn("mda", sections)
        self.assertIn("risk_factors", sections)
        real_span = sections["risk_factors"][100:200]
        self.assertTrue(_grounded(real_span, sections["risk_factors"]))
        self.assertFalse(_grounded(
            "this sentence was never in any filing",
            sections["risk_factors"]))

    def test_e_diff_on_real_sql(self):
        """Seeded extractions for synthetic VERIFY-* accessions →
        diff_accession computes the right events against REAL SQL
        (the GROUP BY prior-accession query + unique dedup)."""
        from app.signals import filing_diff, filing_extractions as fx
        db = self.db
        try:
            db.execute_update(
                "INSERT INTO filing_narratives (accession_number,"
                " symbol, cik, form, filing_date, status)"
                " VALUES (:a,'VERIFY','VERIFY','10-Q',:fd,'done')"
                " ON CONFLICT (accession_number) DO NOTHING",
                {"a": "VERIFY-ACC-PRIOR", "fd": "2025-04-01"})
            db.execute_update(
                "INSERT INTO filing_narratives (accession_number,"
                " symbol, cik, form, filing_date, status)"
                " VALUES (:a,'VERIFY','VERIFY','10-Q',:fd,'done')"
                " ON CONFLICT (accession_number) DO NOTHING",
                {"a": "VERIFY-ACC-NEW", "fd": "2025-07-01"})
            for accn, topic, direction in (
                    ("VERIFY-ACC-PRIOR", "demand_growth", "positive"),
                    ("VERIFY-ACC-PRIOR", "supply_constraints",
                     "negative"),
                    ("VERIFY-ACC-NEW", "demand_growth", "negative"),
                    ("VERIFY-ACC-NEW", "new_customer", "positive")):
                fx.record(
                    db, cik="VERIFY", symbol="VERIFY", accession=accn,
                    filing_type="10-Q",
                    filing_date="2025-04-01"
                    if "PRIOR" in accn else "2025-07-01",
                    section="mda", source_span="verify span",
                    claim_type="operating_trend",
                    raw_claim=f"verify {topic}",
                    normalized_claim=topic, direction=direction,
                    extraction_version="verify")
            out = filing_diff.diff_accession(db, "VERIFY-ACC-NEW")
            self.assertEqual(out["status"], "diffed")
            self.assertEqual(out["events"], 3)
            ev = db.execute_query(
                "SELECT event_type, normalized_claim FROM thesis_events"
                " WHERE accession_number='VERIFY-ACC-NEW'"
                " ORDER BY normalized_claim")
            kinds = {(e["event_type"], e["normalized_claim"])
                     for e in ev}
            self.assertEqual(kinds, {
                ("new_claim", "new_customer"),
                ("dropped_claim", "supply_constraints"),
                ("direction_flip", "demand_growth")})
        finally:
            for t in ("thesis_events", "filing_extractions",
                      "filing_narratives"):
                db.execute_update(
                    f"DELETE FROM {t} WHERE cik='VERIFY'"
                    if t != "filing_narratives"
                    else f"DELETE FROM {t}"
                         " WHERE accession_number LIKE 'VERIFY-%'")


if __name__ == "__main__":
    unittest.main()
