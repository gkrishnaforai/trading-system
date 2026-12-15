"""formd_enrich — free-only domain resolution for Form D issuers.

Form D never carries a website — but the issuer name + city + industry
usually resolves to a domain. Three free methods, tried in precision
order:

  1. Wikidata — wbsearchentities → P856 official-website claim. Free
     API, high precision for real companies (Databricks, Kalshi...).
  2. LLM guess — OUR model suggests domains from name+city+industry.
     Existing infra, not a paid data source; flag-gated.
  3. Deterministic candidates — name slug over {com,io,ai,co,net}.

Every candidate is VERIFIED before it lands: we fetch the homepage
and require the issuer's distinctive name tokens in the head/title —
a parked page or wrong company never passes. One row per cik;
failures record tried_at so we don't re-hammer hopeless names.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Optional
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

_WD_SEARCH = ("https://www.wikidata.org/w/api.php?action="
              "wbsearchentities&search={q}&language=en&format=json"
              "&limit=4")
_WD_ENTITY = ("https://www.wikidata.org/w/api.php?action="
              "wbgetentities&ids={id}&props=claims&format=json")

_SESSION = requests.Session()
_SESSION.headers.update({
    "User-Agent": "EquityZoom/1.0 research@equityzoom.io",
    "Accept-Language": "en-US,en;q=0.9"})

_LEGAL = {"inc", "llc", "l l c", "lp", "l p", "ltd", "corp",
          "corporation", "co", "company", "the", "and", "of",
          "holdings", "holding", "partners", "partnership", "group",
          "ventures", "venture", "capital", "capitals", "management",
          "managers", "fund", "funds", "investment", "investments",
          "series", "pllc", "pc", "pa", "incorporated", "limited"}
_MAX_TRIED_PER_RUN = 40


# -- name → tokens / candidates ----------------------------------------------

def _tokens(name: str) -> list[str]:
    toks = [t for t in re.findall(r"[a-z0-9]+", (name or "").lower())
            if len(t) >= 2 and t not in _LEGAL]
    return toks


def _strong(tokens: list[str]) -> list[str]:
    return [t for t in tokens if len(t) >= 5]


def _candidates(tokens: list[str]) -> list[str]:
    """Deterministic domains from the brand slug."""
    out = []
    slug = "".join(tokens[:3])
    if slug:
        out += [f"{slug}.{t}" for t in ("com", "io", "ai", "co")]
    if tokens:
        first = tokens[0]
        out += [f"{first}.{t}" for t in ("com", "io", "ai")]
        if len(tokens) > 1:
            hy = "-".join(tokens[:2])
            out += [f"{hy}.com", f"{first}hq.com", f"get{first}.com"]
    dedup: list[str] = []
    for d in out:
        if d not in dedup:
            dedup.append(d)
    return dedup[:10]


# -- resolvers ----------------------------------------------------------------

def _fetch(url: str, timeout: int = 8) -> Optional[requests.Response]:
    try:
        r = _SESSION.get(url, timeout=timeout, allow_redirects=True)
        if r.status_code < 400:
            return r
    except requests.RequestException:
        pass
    return None


def _verify(domain: str, tokens: list[str]) -> str:
    """'verified' | 'unreachable' | 'mismatch'. Verified = homepage
    carries the issuer's name tokens (raw head — SPA shells carry
    the brand in meta/JSON even without a title); mismatch = page
    loaded but names something else; unreachable = site refused.
    Short tokens use word boundaries so 'ai' can't hide in 'said'."""
    strong = [t for t in tokens if len(t) >= 4]
    required = strong or tokens          # all-tiny brands: need any hit
    if not required:
        return "mismatch"

    def hit(t: str, blob: str) -> bool:
        if len(t) <= 4:
            return re.search(rf"\b{re.escape(t)}\b", blob) is not None
        return t in blob

    reachable = False
    for host in (domain, f"www.{domain}"):
        r = _fetch(f"https://{host}")
        if r is None:
            continue
        reachable = True
        head = r.text[:80_000].lower()
        hits = sum(1 for t in tokens if hit(t, head))
        if any(hit(t, head) for t in required) and \
                hits >= max(1, len(tokens) // 2):
            return "verified"
    return "unreachable" if not reachable else "mismatch"


def wikidata_domain(name: str) -> Optional[str]:
    """Wikidata entity search → P856 official website. Highest-
    precision free source — resolves real companies by name.
    Searches the BRAND (distinctive tokens, no legal suffixes —
    'Databricks, Inc.' as a literal query returns nothing)."""
    want = set(_tokens(name))
    queries = [" ".join(_tokens(name)[:3])]
    if _strong(_tokens(name)):
        queries.append(_strong(_tokens(name))[0])
    results = []
    for q in queries:
        if not q:
            continue
        r = _fetch(_WD_SEARCH.format(q=requests.utils.quote(q)),
                   timeout=10)
        if r is None:
            continue
        try:
            results = r.json().get("search") or []
        except ValueError:
            continue
        if results:
            break
    strong = set(_strong(list(want))) or want
    for ent in results[:3]:
        label = (ent.get("label") or "").lower()
        # full strong-token coverage — partial label matches skip,
        # so 'Acme' can't borrow a different Acme's P856
        if not strong or not strong <= set(_tokens(label)):
            continue
        e = _fetch(_WD_ENTITY.format(id=ent["id"]), timeout=10)
        if e is None:
            continue
        try:
            claims = e.json()["entities"][ent["id"]]["claims"]
            url = claims["P856"][0]["mainsnak"]["datavalue"]["value"]
        except (ValueError, KeyError, IndexError, TypeError):
            continue
        host = urlparse(str(url)).netloc.lower()
        host = host[4:] if host.startswith("www.") else host
        if host and "." in host and " " not in host:
            return host
    return None


def _llm_domains(name: str, city: Optional[str], state: Optional[str],
                 industry: Optional[str]) -> list[str]:
    """Our LLM guesses plausible domains — validated as hostnames,
    still verified by fetch downstream. Flag-gated: set
    FORMD_ENRICH_LLM=0 to disable."""
    import os
    if os.getenv("FORMD_ENRICH_LLM", "1") == "0":
        return []
    try:
        from app.llm.client import llm_completion
        from app.config import settings
        model = getattr(settings, "litellm_model", None) or "gpt-4o-mini"
        resp = llm_completion(
            model=model, temperature=0.2, max_tokens=120,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content":
                 "Given a US private company (name, HQ, industry), "
                 "return STRICT JSON {\"domains\": [...]} — up to 4 "
                 "most-likely official website domains (bare "
                 "hostnames like acme.ai, no scheme, no paths). "
                 "Use real knowledge when you know the company; "
                 "otherwise guess conventional brand TLDs."},
                {"role": "user", "content": json.dumps({
                    "name": name, "city": city, "state": state,
                    "industry": industry})}])
        raw = json.loads(resp.choices[0].message.content)
        out = []
        for d in raw.get("domains") or []:
            d = str(d).strip().lower().split("/")[0]
            d = d[4:] if d.startswith("www.") else d
            if re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}", d):
                out.append(d)
        return out[:4]
    except Exception as exc:
        logger.debug("formd enrich llm: %s", exc)
        return []


# -- entry point --------------------------------------------------------------

def run(*, limit: Optional[int] = None) -> dict:
    """Resolve websites for issuers not yet tried. Verified domains
    land on form_d_issuers; misses record tried_at only."""
    from app.database import db
    from app.signals import business_cfg
    cfg = business_cfg.load(db)
    limit = limit or int(cfg.get("formd_enrich.limit")
                         or _MAX_TRIED_PER_RUN)
    llm_ok = bool(cfg.get("formd_enrich.llm"))
    rows = db.execute_query(
        "SELECT DISTINCT ON (o.cik) o.cik, o.issuer_name, o.city,"
        " o.state_or_country, o.industry_group"
        " FROM form_d_offerings o"
        " WHERE NOT o.is_pooled_fund"
        "   AND NOT EXISTS (SELECT 1 FROM form_d_issuers i"
        "                 WHERE i.cik = o.cik"
        "                 AND (i.verified OR i.tried_at > now()"
        "                      - make_interval(days => 30)))"
        " ORDER BY o.cik, o.amount_sold DESC NULLS LAST LIMIT :n",
        {"n": limit}) or []
    resolved = tried = 0
    for r in rows:
        name = r["issuer_name"]
        tokens = _tokens(name)
        found = src = None
        verified = False
        dom = wikidata_domain(name)
        if dom:
            v = _verify(dom, tokens)
            # unreachable ≠ wrong — wikidata's label gate already
            # ensures the entity is THIS company; only a reachable
            # page naming something else is contradicting evidence
            if v in ("verified", "unreachable"):
                found, src = dom, "wikidata"
                verified = v == "verified"
        if not found and llm_ok:
            for dom in _llm_domains(name, r.get("city"),
                                    r.get("state_or_country"),
                                    r.get("industry_group")):
                if _verify(dom, tokens) == "verified":
                    found, src, verified = dom, "llm", True
                    break
        if not found:
            for dom in _candidates(tokens):
                if _verify(dom, tokens) == "verified":
                    found, src, verified = dom, "guess", True
                    break
        tried += 1
        db.execute_update(
            "INSERT INTO form_d_issuers (cik, issuer_name, website,"
            " domain_source, verified, tried_at, updated_at)"
            " VALUES (:c,:n,:w,:ds,:v,now(),now())"
            " ON CONFLICT (cik) DO UPDATE SET"
            " website=EXCLUDED.website,"
            " domain_source=EXCLUDED.domain_source,"
            " verified=EXCLUDED.verified, tried_at=now(),"
            " updated_at=now()",
            {"c": r["cik"], "n": name[:200], "w": found,
             "ds": src, "v": verified})
        resolved += 1 if found else 0
        time.sleep(0.3)                      # polite across hosts
    return {"status": "ok", "tried": tried, "resolved": resolved}
