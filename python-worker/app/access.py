"""Access seam — role permissions as DATA, not code.

roles.permissions (jsonb) is the single source of truth, edited from
/admin/access:

  {"surfaces": ["portfolio-equity", "equity", "calendar", ...],
   "notifications": {"digest": true, "alerts": true}}

surfaces ['*'] = unrestricted (admin). The worker stamps the list
into the JWT at login so the Next middleware gate and the nav render
the same set the DB holds — no DB hit at the edge; an edit applies
on the user's next login.

Readers:
  portfolio_api_v2._session_token → JWT 'surfaces' claim
  user_universe.notification_enabled → notifications ceiling
  mailer.features_for_role → welcome-email tour
  /admin/access API → the editor itself

Reads are per-call (4-row table — caching buys nothing and adds a
staleness bug class). SURFACES is the canonical surface catalog —
the editor validates against it and new pages append here.
"""
from __future__ import annotations

from typing import Any, Optional

# canonical surface catalog — every user-facing surface a role can
# be granted. 'admin' is not grantable: it is the '*' wildcard.
SURFACES: dict[str, str] = {
    "portfolio-equity": "Equity (portfolio)",
    "equity": "Fundamentals",
    "calendar": "Calendar",
    "earnings": "Earnings reports",
    "feedback": "Feedback",
    "portfolio": "Portfolio desk",
    "board": "Board",
    "themes": "Themes",
    "cycle": "Cycle",
    "etf": "ETF",
    "readiness": "Ready",
    "plan": "Plan",
    "receipts": "Receipts",
    "desk": "Desk",
    "insights": "Insights",
    "alerts": "Alerts",
    "hold": "Hold",
    "apis": "APIs",
    "brain": "Brain",
    "research": "Research",
    "stock": "Stock deep-dive",
    "regime": "Regime board",
    "agents": "Agents",
    "chart": "Chart read",
    "settings": "Settings (BYOK)",
}

NOTIFICATION_CLASSES: dict[str, str] = {
    "digest": "Daily calendar digest email",
    "alerts": "Real-time event alerts",
}


def role_permissions(db, role: Optional[str]) -> dict[str, Any]:
    """The role's permission blob — {} floors when unknown."""
    if not role:
        return {"surfaces": [], "notifications": {}}
    rows = db.execute_query(
        "SELECT permissions FROM roles WHERE name = :r", {"r": role})
    p = (rows[0].get("permissions") if rows else None) or {}
    if isinstance(p, str):
        import json
        try:
            p = json.loads(p)
        except Exception:
            p = {}
    return {"surfaces": p.get("surfaces") or [],
            "notifications": p.get("notifications") or {}}


def surfaces_for(db, role: Optional[str]) -> list[str]:
    return role_permissions(db, role)["surfaces"]


def notification_allowed(db, role: Optional[str], kind: str) -> bool:
    """The role ceiling for a notification class — user's own
    notification_prefs toggle inside this (checked by callers)."""
    return bool(
        role_permissions(db, role)["notifications"].get(kind, False))
