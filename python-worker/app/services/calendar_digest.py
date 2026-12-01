"""Calendar digest — the daily "on your desk" email.

One email per user per morning, never a stream of per-event mail:
today's macro prints (global — every entitled user) plus earnings
for THEIR universe only (holdings ∪ watchlist, resolved live).
Users with an empty universe still get the macro half — the email
stays useful and nudges them to add names.

Volume discipline: digest is the default delivery for calendar
events; real-time mail is reserved for high-materiality portfolio
alerts (the universal_alerts pipeline). Prefs: users.notification_
prefs.digest inside the ROLE_NOTIFICATIONS ceiling — both checked
here so an off-switch anywhere stops the send.

run(db, params) is the JOBS entry — kick manually or schedule
~07:00 ET. params.day_offset shifts the covered day (0 = today).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

_ET = timezone(timedelta(hours=-5))  # fixed offset is fine for
                                     # label text; exact tz not needed


def _session_chip(r: dict) -> str:
    s = str(r.get("earnings_session") or "").lower()
    if "before" in s or s == "bmo":
        return "before open"
    if "after" in s or s == "amc":
        return "after close"
    return s or ""


def _macro_for(db, day: date) -> list[dict]:
    from app.market_events.calendar import upcoming_macro_events
    iso = day.isoformat()
    out = []
    for e in upcoming_macro_events(45) or []:
        if str(e.get("date") or e.get("when") or "")[:10] == iso:
            out.append(e)
    return out


def _earnings_for(db, symbols: set[str], day: date) -> list[dict]:
    if not symbols:
        return []
    return db.execute_query(
        "SELECT stock_symbol AS symbol, eps_estimate, earnings_session"
        " FROM earnings_data"
        " WHERE stock_symbol = ANY(:s) AND earnings_date = :d"
        " ORDER BY stock_symbol",
        {"s": sorted(symbols), "d": day})


def build_digest(db, user: dict, day: date,
                 symbols: Optional[set[str]] = None) -> Optional[dict]:
    """The email for one user on one day — None when nothing to say.
    Kept pure-ish (queries in, text out) so it is directly testable."""
    from app.services.user_universe import symbols_for as _universe
    from app.utils.mailer import app_url, _hi

    syms = symbols if symbols is not None else _universe(db, user["id"])
    macro = _macro_for(db, day)
    earnings = _earnings_for(db, syms, day)
    if not macro and not earnings:
        return None

    day_label = day.strftime("%a, %b %-d")
    lines = [f"{_hi(user.get('first_name'))}\n",
             f"Here's what's on your desk for {day_label}.\n"]
    if macro:
        lines.append("Macro")
        for e in macro:
            t = f"{e.get('time_et')} ET — " if e.get("time_et") else ""
            est = f" (est {e['estimate']}" + \
                (f", prev {e['prev']}" if e.get('prev') else "") + ")" \
                if e.get("estimate") is not None else ""
            lines.append(f"  {t}{e.get('title') or e.get('name')}{est}")
        lines.append("")
    if earnings:
        lines.append("Your names reporting")
        for r in earnings:
            chip = _session_chip(r)
            est = f" · EPS est {r['eps_estimate']}" \
                if r.get("eps_estimate") is not None else ""
            tail = f" — {chip}" if chip else ""
            lines.append(f"  {r['symbol']}{tail}{est}")
        lines.append("")

    lines.append(f"Your calendar: {app_url()}/calendar")
    lines.append("")
    if not syms:
        lines.append("Earnings appear here for names you hold or "
                     "watch — add them from your portfolio page.")
    lines.append("This digest covers your holdings + watchlist. "
                 "To change what lands in your inbox: "
                 f"{app_url()}/portfolio-equity")
    lines.append("\n— The EquityZoom team")
    return {"to": user["email"],
            "subject": f"Today on your desk — {day_label}",
            "text": "\n".join(lines)}


def run(db, params: Optional[dict] = None) -> dict:
    """JOBS entry — send today's digest to every entitled user."""
    from app.services.user_universe import notification_enabled
    from app.utils import mailer

    params = params or {}
    day = (date.today() + timedelta(days=int(params.get("day_offset", 0))))
    sent = skipped = no_prefs = errors = 0
    detail: list[dict[str, Any]] = []

    users = db.execute_query(
        "SELECT id, email, first_name, role, notification_prefs"
        " FROM users WHERE is_active AND email_verified")
    for u in users:
        prefs = u.get("notification_prefs") or {}
        if isinstance(prefs, str):
            import json
            try:
                prefs = json.loads(prefs)
            except Exception:
                prefs = {}
        if not notification_enabled(db, prefs, u.get("role"), "digest"):
            no_prefs += 1
            continue
        try:
            msg = build_digest(db, u, day)
            if not msg:
                skipped += 1  # nothing on their tape today
                continue
            ok = mailer.send(msg["to"], msg["subject"], msg["text"])
            sent += 1 if ok else 0
            skipped += 0 if ok else 1  # unconfigured — logged by mailer
            detail.append({"user": u["email"], "sent": ok})
        except Exception as exc:
            errors += 1
            logger.error("digest failed for %s: %s",
                         u.get("email"), exc)
            detail.append({"user": u.get("email"),
                           "error": str(exc)[:120]})

    return {"day": str(day), "users": len(users), "sent": sent,
            "skipped": skipped, "prefs_off": no_prefs,
            "errors": errors, "detail": detail[:20]}
