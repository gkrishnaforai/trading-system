"""User universe — the single seam answering "which symbols does
this user care about?".

Resolved DYNAMICALLY — never materialized — so a position added five
minutes ago joins the universe immediately; nothing to sync, nothing
to drift. Every consumer (calendar filter, alert matching, digest
email) reads this same set:

  universe(user) = portfolio_positions.symbols
                 ∪ watchlist_stocks.symbols (via the user's lists)

Auto-subscription: `ensure_portfolio_alert` lazily creates one
system-managed `universal_alerts` row per user — entity_filters
carries the {"source": "user_universe"} sentinel, resolved at match
time in universal_alert_service_enhanced._matches_entity_filters.
That is the "alert me on my holdings" feature with zero user setup;
manual symbol adds = watchlist rows (same universe, same alerts).

Role entitlements (ROLE_NOTIFICATIONS) are the ceiling — what a role
CAN receive. users.notification_prefs are the user's own switches
inside that ceiling. All roles on today; flip an entry to turn a
notification class off per-role later.
"""
from __future__ import annotations

from typing import Any

# role → notification classes the role may receive. users.
# notification_prefs toggles inside this ceiling; a class absent
# here is off for the role regardless of user prefs.
ROLE_NOTIFICATIONS: dict[str, dict[str, bool]] = {
    "basic":      {"digest": True, "alerts": True},
    "advanced":   {"digest": True, "alerts": True},
    "super-user": {"digest": True, "alerts": True},
    "admin":      {"digest": True, "alerts": True},
}

DEFAULT_PREFS: dict[str, bool] = {"digest": True, "alerts": True}

ALERT_NAME = "portfolio-universe"
ALERT_TYPE = "*"  # every event class — materiality is the filter


def symbols_for(db, user_id: str) -> set[str]:
    """The user's tracked symbols — holdings ∪ watchlists."""
    rows = db.execute_query(
        "SELECT s.symbol FROM portfolio_positions pp"
        " JOIN portfolios p ON p.id = pp.portfolio_id"
        " JOIN stocks s ON s.id = pp.stock_id"
        " WHERE p.user_id = :u"
        " UNION"
        " SELECT s.symbol FROM watchlist_stocks ws"
        " JOIN watchlists w ON w.id = ws.watchlist_id"
        " JOIN stocks s ON s.id = ws.stock_id"
        " WHERE w.user_id = :u AND NOT w.is_archived",
        {"u": user_id})
    return {r["symbol"].upper() for r in rows if r.get("symbol")}


def ensure_portfolio_alert(db, user_id: str) -> None:
    """Lazily create the system-managed 'alert me on my universe'
    subscription — one universal_alerts row per user, entity_filters
    resolved to CURRENT holdings+watchlist at match time."""
    import json
    import uuid
    exists = db.execute_query(
        "SELECT 1 FROM universal_alerts"
        " WHERE user_id = :u AND alert_name = :n AND NOT is_test",
        {"u": user_id, "n": ALERT_NAME})
    if exists:
        return
    db.execute_update(
        "INSERT INTO universal_alerts (alert_id, user_id, alert_name,"
        " alert_type, alert_category, entity_filters,"
        " notification_config, is_active, created_by)"
        " VALUES (:id, :u, :n, :t, 'portfolio',"
        " CAST(:ef AS jsonb), CAST(:nc AS jsonb), true, NULL)"
        " ON CONFLICT (alert_id) DO NOTHING",
        {"id": str(uuid.uuid4()), "u": user_id, "n": ALERT_NAME,
         "t": ALERT_TYPE,
         "ef": json.dumps({"source": "user_universe"}),
         "nc": json.dumps({"channels": ["email"],
                           "materiality": "high"})})


def notification_enabled(db, prefs: dict | None, role: str | None,
                         kind: str) -> bool:
    """kind ∈ {'digest','alerts'} — DB role ceiling AND user pref.
    ROLE_NOTIFICATIONS is the fallback floor when the roles table is
    unreachable or unseeded."""
    try:
        from app.access import notification_allowed
        ceiling = notification_allowed(db, role, kind)
    except Exception:
        ceiling = ROLE_NOTIFICATIONS.get(
            role or "basic", {}).get(kind, True)
    if not ceiling:
        return False
    return (prefs or {}).get(kind, DEFAULT_PREFS.get(kind, True))
