"""Filing snapshot — the deterministic 2-minute brief.

Nobody reads a full 10-Q or 8-K. The advisor job is: headline
numbers with deltas, cash & leverage, quality flags, and the
textual tells (guidance language, material weakness, layoffs) —
each with a VERBATIM clip from the filing so it's citeable, not
paraphrased. No LLM anywhere in the build.

Sources, all already in-house:
  edgar_filings      — form/items/dates/doc url (the event row)
  canonical stmts    — income/balance/cashflow data_source='sec_edgar'
  edgar_documents    — bronze text cache (exhibit_text)
  earnings_data      — consensus vs actual when journaled
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)

_ITEM_NAMES = {
    "1.01": "material agreement", "1.02": "agreement terminated",
    "2.01": "acquisition/disposal completed",
    "2.02": "results of operations",
    "2.03": "new debt obligation", "2.05": "exit costs / restructuring",
    "2.06": "material impairments", "3.01": "delisting notice",
    "3.02": "unregistered share sale", "3.03": "vote/rights change",
    "4.01": "auditor change", "4.02": "non-reliance on financials",
    "5.01": "control change", "5.02": "officer/director change",
    "5.03": "bylaw change", "5.07": "shareholder vote",
    "7.01": "reg FD disclosure", "8.01": "other events",
    "9.01": "exhibits",
}

# textual tells — regex → flag. Each match carries the verbatim
# sentence as evidence (citeable, never paraphrased).
_TEXT_FLAGS = [
    ("guidance language", r"(?i)\b(guidance|outlook|expects?\s+fiscal"
     r"|full[\s-]year\s+guidance|reaffirms?)"),
    ("dividend/buyback", r"(?i)\b(dividend|repurchase|buyback)"),
    ("material weakness", r"(?i)material\s+weakness"),
    ("going concern", r"(?i)substantial\s+doubt.{0,40}going\s+concern"
     r"|going\s+concern"),
    ("restructuring", r"(?i)restructur\w+|severance|impairment"),
    ("workforce reduction", r"(?i)reduction\s+in\s+force|workforce\s+"
     r"reduction|lay\w?off"),
    ("covenant mention", r"(?i)\bcovenants?\b"),
    ("litigation", r"(?i)material\s+litigation|legal\s+proceedings"),
]

_SEN_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_NEG = re.compile(r"(?i)\b(no|not|without|none|did\s+not|do\s+not"
                  r"|does\s+not|has\s+not|have\s+not)\b")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SEN_SPLIT.split(text or "")
            if 30 < len(s.strip()) < 400]


def _negated(sentence: str, match_start: int) -> bool:
    """A negation within ~40 chars before the keyword flips the
    meaning — 'no material weakness' must not flag 'material
    weakness'. Crude but effective for filing boilerplate."""
    return bool(_NEG.search(sentence[max(0, match_start - 40):
                                     match_start]))


def _text_flags(text: str, limit: int = 6) -> list[dict]:
    """Flag name + first verbatim sentence carrying it (negation-
    aware — a denial is not a tell)."""
    out = []
    sents = _sentences(text)
    for name, rx in _TEXT_FLAGS:
        pat = re.compile(rx)
        for s in sents:
            m = pat.search(s)
            if m and not _negated(s, m.start()):
                out.append({"flag": name, "quote": s[:300]})
                break
        if len(out) >= limit:
            break
    return out


def _money(v) -> Optional[str]:
    if v is None:
        return None
    v = float(v)
    a = abs(v)
    s = f"${a/1e9:,.2f}B" if a >= 1e9 else \
        f"${a/1e6:,.1f}M" if a >= 1e6 else f"${a/1e3:,.0f}K"
    return f"-{s}" if v < 0 else s


def _pp(a, b) -> Optional[str]:
    """Delta in percentage points between two ratio numerators."""
    if a is None or b is None:
        return None
    d = (float(a) - float(b)) * 100
    return f"{d:+.1f}pp"


def _yoy(cur, base) -> Optional[str]:
    if not cur or not base or not float(base):
        return None
    return f"{(float(cur)/float(base)-1)*100:+.0f}%"


def _stmts(db, sym: str) -> dict:
    """Latest canonical quarters — idx 0 newest, ~4 YoY match."""
    def q(sql):
        return db.execute_query(sql, {"s": sym}) or []
    return {
        "income": q(
            "SELECT fiscal_date_ending AS p, total_revenue AS rev,"
            " gross_profit AS gp, operating_income AS oi,"
            " net_income AS ni, research_and_development AS rd,"
            " interest_expense AS iexp FROM income_statements"
            " WHERE symbol=:s AND data_source='sec_edgar'"
            " ORDER BY fiscal_date_ending DESC LIMIT 8"),
        "balance": q(
            "SELECT fiscal_date_ending AS p, total_assets AS ta,"
            " total_liabilities AS tl, total_shareholder_equity AS eq,"
            " cash_and_cash_equivalents AS cash,"
            " short_term_investments AS sti, long_term_debt AS ltd,"
            " net_receivables AS recv, inventory AS inv"
            " FROM balance_sheets WHERE symbol=:s"
            " AND data_source='sec_edgar'"
            " ORDER BY fiscal_date_ending DESC LIMIT 8"),
        "cashflow": q(
            "SELECT fiscal_date_ending AS p, operating_cash_flow AS ocf,"
            " investing_cash_flow AS icf, financing_cash_flow AS fcf_,"
            " free_cash_flow AS fcf, capital_expenditures AS capex"
            " FROM cash_flow_statements WHERE symbol=:s"
            " AND data_source='sec_edgar'"
            " ORDER BY fiscal_date_ending DESC LIMIT 8"),
    }


def _at(rows: list, i: int) -> dict:
    return rows[i] if len(rows) > i else {}


def _metric_lines(stmts: dict) -> tuple[list[str], list[str]]:
    """The print + quality flags — deterministic advisor read."""
    inc = stmts["income"]
    cur, prev, yr = _at(inc, 0), _at(inc, 1), _at(inc, 4)
    cf, bal = stmts["cashflow"], stmts["balance"]
    ccf, cbal = _at(cf, 0), _at(bal, 0)
    pbal = _at(bal, 4)
    lines, flags = [], []
    if cur.get("rev") is not None:
        line = f"revenue {_money(cur['rev'])}"
        dy = _yoy(cur["rev"], yr.get("rev"))
        if dy:
            line += f" ({dy} yoy"
            dq = _yoy(cur["rev"], prev.get("rev"))
            line += f", {dq} qoq)" if dq else ")"
        lines.append(line)
    if cur.get("gp") is not None and cur.get("rev"):
        gm = float(cur["gp"]) / float(cur["rev"])
        line = f"gross margin {gm*100:.1f}%"
        if yr.get("gp") and yr.get("rev"):
            d = _pp(gm, float(yr["gp"]) / float(yr["rev"]))
            if d:
                line += f" ({d} yoy)"
        lines.append(line)
    if cur.get("oi") is not None and cur.get("rev"):
        om = float(cur["oi"]) / float(cur["rev"])
        line = f"operating margin {om*100:.1f}%"
        if yr.get("oi") and yr.get("rev"):
            d = _pp(om, float(yr["oi"]) / float(yr["rev"]))
            if d:
                line += f" ({d} yoy)"
                if float(d.rstrip("pp")) < -3:
                    flags.append(
                        "operating margin compressed >3pp yoy")
        lines.append(line)
    if cur.get("ni") is not None:
        lines.append(f"net income {_money(cur['ni'])}"
                     + (f" ({_yoy(cur['ni'], yr.get('ni'))} yoy)"
                        if yr.get("ni") else ""))
    if ccf.get("ocf") is not None:
        lines.append(f"operating cash flow {_money(ccf['ocf'])}")
    if ccf.get("fcf") is not None:
        lines.append(f"free cash flow {_money(ccf['fcf'])}"
                     + (f" (capex {_money(ccf['capex'])})"
                        if ccf.get("capex") else ""))
    if cbal.get("cash") is not None:
        cash = float(cbal["cash"] or 0) + float(cbal.get("sti") or 0)
        line = f"cash + short-term {_money(cash)}"
        if cbal.get("ltd") is not None:
            line += f" vs debt {_money(cbal['ltd'])}"
            if pbal.get("ltd") is not None and \
                    float(cbal["ltd"]) > float(pbal["ltd"]) * 1.25:
                flags.append("debt up >25% yoy")
        lines.append(line)
    # quality rules — the advisor's eyebrow checks
    if cur.get("ni") and float(cur["ni"]) > 0 and \
            ccf.get("ocf") is not None and float(ccf["ocf"]) < 0:
        flags.append("profitable on paper but burning cash — "
                     "earnings not converting")
    if ccf.get("fcf") is not None and float(ccf["fcf"]) < 0 and \
            ccf.get("ocf") is not None and float(ccf["ocf"]) > 0:
        flags.append("FCF negative — capex absorbing operating cash")
    if cur.get("rev") and yr.get("rev") and cbal.get("recv") and \
            pbal.get("recv"):
        rv = float(cur["rev"]) / float(yr["rev"]) - 1
        rr = float(cbal["recv"]) / float(pbal["recv"]) - 1
        if rr - rv > 0.15:
            flags.append("receivables outpacing revenue growth — "
                         "check collections/channel")
    return lines, flags


def build(db, symbol: str, filing: dict) -> Optional[dict]:
    """Compose + persist one snapshot for a filing row. Returns the
    brief dict (None when nothing useful could be assembled)."""
    sym = symbol.upper()
    accn = filing.get("accession_number") or filing.get("accn")
    form = filing.get("form") or "?"
    items = [i.strip() for i in (filing.get("items") or "")
             .split(",") if i.strip()]
    stmts = _stmts(db, sym)
    metrics, quality = _metric_lines(stmts)
    text_flags: list[dict] = []
    text = ""
    try:
        from app.signals import edgar_documents
        doc = edgar_documents.exhibit_text(
            filing.get("cik") or "", accn,
            filing.get("primary_document"))
        text = (doc or {}).get("text") or ""
    except Exception as exc:                           # noqa: BLE001
        logger.debug("snapshot doc %s %s: %s", sym, accn, exc)
    if text:
        text_flags = _text_flags(text[:400_000])
    item_lines = [f"{i} { _ITEM_NAMES.get(i, i)}" for i in items
                  if i in _ITEM_NAMES and i != "9.01"]
    period = filing.get("report_period")
    sections = [
        {"title": "The print", "lines": metrics[:7]},
        {"title": "Quality flags", "lines": quality[:5]},
        {"title": "Filing flags",
         "lines": [f["flag"] for f in text_flags],
         "quotes": [f["quote"] for f in text_flags[:4]]},
        {"title": "Items disclosed", "lines": item_lines[:8]},
    ]
    sections = [s for s in sections if s.get("lines")]
    watch = []
    if quality:
        watch.append("watch: " + quality[0])
    for f in text_flags:
        if f["flag"] in ("material weakness", "going concern",
                         "non-reliance on financials"):
            watch.append("watch: " + f["flag"] + " disclosed")
    if watch:
        sections.append({"title": "Watch", "lines": watch[:3]})
    if not sections:
        return None
    headline = (f"{sym} {form}" +
                (f" — period {period}" if period else "") +
                f" · filed {filing.get('filing_date')}")
    brief = {"headline": headline, "sections": sections,
             "url": filing.get("document_url")}
    db.execute_update(
        "INSERT INTO filing_snapshots (symbol, accn, form,"
        " filing_date, report_period, brief, created_at)"
        " VALUES (:s,:a,:f,:fd,:rp,CAST(:b AS jsonb),now())"
        " ON CONFLICT (accn) DO UPDATE SET brief=EXCLUDED.brief",
        {"s": sym, "a": accn, "f": form,
         "fd": filing.get("filing_date"), "rp": period,
         "b": json.dumps(brief)})
    return brief


def run(symbols: list[str], lookback_days: int = 10) -> dict:
    """Snapshot the newest 10-Q/8-K filings per symbol — idempotent
    on accn; a filing is briefed exactly once."""
    from app.database import db
    rows = db.execute_query(
        "SELECT f.accession_number, f.form, f.filing_date,"
        " f.report_period, f.items, f.primary_document,"
        " f.document_url, f.cik, e.symbol"
        " FROM edgar_filings f"
        " JOIN edgar_entities e ON e.cik = f.cik"
        " WHERE e.symbol = ANY(:s)"
        "   AND f.form IN ('8-K','8-K/A','10-Q','10-Q/A','10-K','6-K',"
        "                '20-F','40-F','20-F/A','40-F/A')"
        "   AND f.filing_date > CURRENT_DATE - :d"
        "   AND NOT EXISTS (SELECT 1 FROM filing_snapshots fs"
        "                  WHERE fs.accn = f.accession_number)"
        " ORDER BY f.filing_date DESC LIMIT 40",
        {"s": symbols, "d": lookback_days}) or []
    built = 0
    for r in rows:
        try:
            if build(db, r["symbol"], r):
                built += 1
        except Exception as exc:                       # noqa: BLE001
            logger.warning("snapshot %s %s: %s",
                           r["symbol"], r["accession_number"], exc)
    return {"status": "ok", "candidates": len(rows), "built": built}
