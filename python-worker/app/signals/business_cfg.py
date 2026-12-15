"""business_cfg — admin-editable knobs for the B2B alert engines.

One table, one read per engine run: business_config rows merge over
these defaults at run start. Namespaced keys so the admin page can
group them by engine; anything not set falls back to the code
default, so a bad/empty value never breaks a scheduled run.

Key catalog (the /admin-business edit surface):
  triggers.disabled        rule_ids to skip entirely
  triggers.cooldown_days   {rule_id: days} — presence-rule spacing
  persona.max_pairs        LLM pairs per persona-scan (cost bound)
  persona.days             trigger lookback for the scan
  formd.alert_min_sold     alert floor on amount_sold (0 = all)
  formd.alert_pooled       alert on fund raises (dry-powder signal)
  formd.states             default backfill scope
  formd_enrich.limit       domains resolved per enrich run
"""
from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "triggers.disabled": [],
    "triggers.cooldown_days": {},
    "persona.max_pairs": 25,
    "persona.days": 7,
    "persona.formd_days": 45,
    # LLM layer — off by default. Angles compose deterministically
    # from the same evidence (facts are filed data anyway); the LLM
    # is the ~0.5% escape hatch for pairs an admin wants polished.
    "persona.llm": False,
    "formd_enrich.llm": False,
    # $100K floor — a $0/dust raise is not an actionable lead.
    # NULL sold (undisclosed) still alerts: intent to raise is a
    # real forward signal; only KNOWN-small is filtered.
    "formd.alert_min_sold": 100_000,
    "formd.alert_pooled": True,
    # top-10 venture states; "ALL" disables the filter entirely
    "formd.states": ["CA", "NY", "MA", "TX", "WA",
                     "CO", "IL", "FL", "GA", "NC"],
    "formd_enrich.limit": 40,
    # lead exposure — how much person-level data the seat feed
    # ships. 'names' (default): officer names+roles stay (they are
    # the public-record substance of the filing) but filed phone
    # numbers are stripped (a Form D phone can be a personal cell —
    # TCPA surface we don't want to carry); 'none': company-only
    # lead, persons collapse to an officer count; 'full': phones
    # included — ops/debug only.
    "leads.contact_level": "names",
}


def load(db=None) -> dict[str, Any]:
    """Table rows merged over defaults — safe to call every run."""
    cfg = dict(DEFAULTS)
    if db is None:
        from app.database import db as _db
        db = _db
    try:
        rows = db.execute_query(
            "SELECT key, value FROM business_config") or []
    except Exception as exc:                 # table may not exist yet
        logger.debug("business_cfg load: %s", exc)
        return cfg
    for r in rows:
        k = r.get("key")
        if k in cfg:
            cfg[k] = r.get("value")
    return cfg


def get(db, key: str):
    """One key, default when unset — the engine call-site shape."""
    if key not in DEFAULTS:
        raise KeyError(f"unknown business_config key '{key}'")
    return load(db).get(key)


def put(db, updates: dict[str, Any]) -> int:
    """Merge-write keys; unknown keys rejected — the catalog is the
    contract, a typo'd key must not silently no-op."""
    bad = [k for k in updates if k not in DEFAULTS]
    if bad:
        raise ValueError(f"unknown business_config keys: {bad}")
    import json
    n = 0
    for k, v in updates.items():
        db.execute_update(
            "INSERT INTO business_config (key, value) VALUES"
            " (:k, CAST(:v AS jsonb))"
            " ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value,"
            " updated_at=now()",
            {"k": k, "v": json.dumps(v)})
        n += 1
    return n
