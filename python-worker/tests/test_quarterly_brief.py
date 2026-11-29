"""quarterly_brief — the AI-summary input packet.

The packet is the grounding contract the future ai-quarter-brief
job feeds the LLM. These tests pin it before any flag exists:

  A. coverage   — full/partial/no_dossier honestly derived from
                  what's actually resolvable, never assumed
  B. lineage    — every fact carries an accession or packet path;
                  evidence_ids unions health-row + driver/red-flag +
                  filing + EPS/dividend accessions
  C. structure  — reported vs guidance are separate sections
                  (quarter results can never read as outlook);
                  grounding rules + output schema ride the packet
  D. serialize  — the packet survives json.dumps (prompt path);
                  no_dossier returns None packet not a crash
"""
import json
from datetime import date

from app.signals import quarterly_brief as qb


class Fake:
    def __init__(self, has_dossier=True):
        self.has_dossier = has_dossier

    def execute_query(self, sql, params=None):
        if not self.has_dossier:
            return []
        if "edgar_entities" in sql:
            return [{"cik": "1", "symbol": "T", "entity_name": "Tco",
                     "sic": "1", "sic_description": "S",
                     "fy_end": "12-31"}]
        if "company_health_quarterly" in sql:
            if "ORDER BY period_end DESC LIMIT 1" in sql:
                return [{"period_end": date(2025, 9, 30)}]
            return [{"period_end": date(2025, 9, 30), "score": 72,
                     "verdict": "ok", "coverage_pct": 88,
                     "confidence": "high", "trend": "improving",
                     "score_delta": 4, "previous_score": 68,
                     "category_scores": {},
                     "drivers": [{"metric": "rev",
                                  "evidence_accn": "accn-d"}],
                     "red_flags": [{"class": "x",
                                    "evidence_accn": "accn-f"}],
                     "filing_accn": "accn-h", "ewf_state": None,
                     "quality_score": 60,
                     "computed_at": "2025-10-01"}]
        if "income_statements" in sql:
            if "BETWEEN" in sql:
                return [{"fiscal_date_ending": date(2024, 9, 30),
                         "total_revenue": 100e6,
                         "net_income": 20e6}]
            return [{"total_revenue": 120e6, "net_income": 25e6}]
        if "fact_observations" in sql:
            return [{"period_end": params["a"],
                     "period_start": params["a"], "value": 1.9,
                     "tag": "EarningsPerShareDiluted",
                     "accn": "accn-eps", "filed_at": "2025-10-15"}]
        if "edgar_filings" in sql:
            return [{"accession_number": "accn-10q", "form": "10-Q",
                     "filing_date": "2025-10-15",
                     "report_period": "2025-09-30",
                     "is_amendment": False, "document_url": "u"}]
        if "driver_commitments" in sql:
            return [{"metric": "rev", "period": "FY26",
                     "value": 2.7e9, "value_text": "~$2.7B",
                     "direction": "at_least", "delta_dir": "raised",
                     "delta_pct": 0.05, "quote": "q",
                     "source": "8-K 2025-10-20", "status": "open",
                     "created_at": "2025-10-20"}]
        if "thesis_watches" in sql:
            return [{"metric": "driver:rev:FY26",
                     "threshold": ">=2b", "status": "confirmed",
                     "check_note": "ok", "source": "8-K"}]
        return []


def test_packet_full_coverage_shape():
    p = qb.input_packet(Fake(), "T")
    assert p["coverage"] == "full"
    assert p["period_end"] == "2025-09-30"
    for sec in ("identity", "health", "reported", "guidance",
                "filings", "evidence_ids", "grounding"):
        assert sec in p, f"missing section {sec}"


def test_evidence_ids_union_all_accessions():
    p = qb.input_packet(Fake(), "T")
    assert set(p["evidence_ids"]) == {
        "accn-h", "accn-d", "accn-f", "accn-eps", "accn-10q"}


def test_reported_and_guidance_are_separate():
    p = qb.input_packet(Fake(), "T")
    assert p["reported"]["income"]["total_revenue"] == 120e6
    assert p["reported"]["prior_year"]["total_revenue"] == 100e6
    assert p["reported"]["eps"]["evidence"] == "accn-eps"
    assert p["guidance"]["open_commitments"][0]["delta_dir"] == \
        "raised"
    assert "grounding" in p and "rules" in p["grounding"]


def test_packet_serializes_for_prompt():
    p = qb.input_packet(Fake(), "T")
    blob = json.dumps(p)            # the LLM prompt path
    assert "2025-09-30" in blob and "accn-h" in blob


def test_no_dossier_is_honest_not_crash():
    p = qb.input_packet(Fake(has_dossier=False), "T")
    assert p["coverage"] == "no_dossier" and p["packet"] is None


def test_grounding_contract_present():
    assert "evidence" in qb.GROUNDING_RULES
    assert "gaps" in qb.OUTPUT_SCHEMA
    assert "sentiment" in qb.OUTPUT_SCHEMA
