"""Outbound mail — SMTP only, no vendor SDK.

Env:
  MP_SMTP_HOST / MP_SMTP_PORT(587) / MP_SMTP_USER / MP_SMTP_PASS
  MP_SMTP_FROM   — From: header (defaults to user, then noreply@)
  MP_APP_URL     — public site origin used to build action links
                   (defaults to http://localhost:3000)
  Unprefixed SMTP_HOST/PORT/USER/PASSWORD/FROM and APP_URL are
  accepted as fallbacks (compose/.env convention).

With no MP_SMTP_HOST the send is a logged no-op returning False —
signup still lands, the verification link lands in the worker log
(dev loop never dead-ends on missing creds). Any free SMTP tier
(Resend/Brevo ~100+/day, Gmail app-password) covers this volume.
"""
from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Optional

logger = logging.getLogger(__name__)

_TEAM = "— The EquityZoom team"

# Role → feature surface, mirroring the nav role map (nav.tsx /
# middleware): every signed-in role gets the public EDGAR surfaces;
# advanced/super-user add Calendar; admin gets the full licensed-data
# advisory set. The welcome email renders only what the recipient's
# role can actually reach — no overpromising.
_FEATURE_BOARD = ("Board", "/board",
                  "the tracked universe at a glance: health scores, "
                  "thesis status, and what changed overnight")
_FEATURE_INSIGHTS = ("Insights", "/insights",
                     "research notes and quarterly briefs generated "
                     "straight from the latest filings")
_FEATURE_PORTFOLIO = ("Portfolio & Alerts", "/portfolio",
                      "track what you own and get pinged when a filing, "
                      "a signal, or the market regime shifts")
_FEATURE_EARNINGS = ("Calendar & Earnings", "/earnings",
                     "who's reporting, what they promised, and how it "
                     "landed")

_PUBLIC_FEATURES = [   # nav PUBLIC_LINKS — SEC-EDGAR surfaces
    ("Equity", "/portfolio-equity",
     "your holdings, scored — create a portfolio, see each position's "
     "health, and get earnings alerts as filings land"),
    ("Fundamentals", "/equity",
     "per-company deep dives from SEC filings: guidance vs. delivery, "
     "driver commitments, and what the evidence supports"),
]
_CALENDAR_FEATURE = ("Calendar", "/calendar",
                     "who's reporting when, across the tracked universe")

_ADVISORY_FEATURES = [  # nav LINKS — admin-only licensed surfaces
    ("Regime", "/", "the market's current posture — risk-on/off, "
                    "fragility, and what the tape is saying"),
    _CALENDAR_FEATURE,
    _FEATURE_BOARD,
    ("Themes", "/themes", "cross-name thesis clusters and where "
                          "capital is rotating"),
    ("Cycle", "/cycle", "where we are in the market cycle and which "
                        "phase the indicators point to"),
    ("ETF", "/etf", "sector and factor views through the ETF lens"),
    ("Ready", "/readiness", "which setups have the data and signal "
                            "stack to trade"),
    ("Plan", "/plan", "the playbook the current regime argues for"),
    ("Receipts", "/receipts", "called shots scored — what the system "
                              "said vs. what happened"),
    _FEATURE_PORTFOLIO,
    ("Desk", "/desk", "the working desk — deep dives and drill-downs"),
    _FEATURE_INSIGHTS,
    ("Alerts", "/alerts", "your signal and filing notifications"),
    ("Hold", "/hold", "positions to sit on, and why"),
    ("APIs", "/apis", "programmatic access to the same data"),
    *_PUBLIC_FEATURES,
]

ROLE_FEATURES: dict[str, list] = {
    "admin": _ADVISORY_FEATURES,
    "advanced": _PUBLIC_FEATURES + [_CALENDAR_FEATURE],
    "super-user": _PUBLIC_FEATURES + [_CALENDAR_FEATURE],
    "basic": _PUBLIC_FEATURES,
}

# surface-id → welcome-tour blurb. features_for_role intersects the
# DB role's surface list with this map — /admin/access edits change
# what new signups get told they can do, no code push needed.
_FEATURE_BLURB: dict[str, tuple] = {
    "portfolio-equity": _PUBLIC_FEATURES[0],
    "equity": _PUBLIC_FEATURES[1],
    "calendar": _CALENDAR_FEATURE,
    "earnings": _FEATURE_EARNINGS,
    "board": _FEATURE_BOARD,
    "themes": ("Themes", "/themes", "cross-name thesis clusters and "
               "where capital is rotating"),
    "cycle": ("Cycle", "/cycle", "where we are in the market cycle "
              "and which phase the indicators point to"),
    "etf": ("ETF", "/etf", "sector and factor views through the "
            "ETF lens"),
    "readiness": ("Ready", "/readiness", "which setups have the data "
                  "and signal stack to trade"),
    "plan": ("Plan", "/plan", "the playbook the current regime "
             "argues for"),
    "receipts": ("Receipts", "/receipts", "called shots scored — "
                 "what the system said vs. what happened"),
    "portfolio": _FEATURE_PORTFOLIO,
    "desk": ("Desk", "/desk", "the working desk — deep dives and "
             "drill-downs"),
    "insights": _FEATURE_INSIGHTS,
    "alerts": ("Alerts", "/alerts", "your signal and filing "
               "notifications"),
    "hold": ("Hold", "/hold", "positions to sit on, and why"),
    "apis": ("APIs", "/apis", "programmatic access to the same data"),
}


def features_for_role(role: Optional[str]) -> list:
    """Welcome-tour rows for the role — DB roles.permissions.surfaces
    first (edited in /admin/access), static ROLE_FEATURES as the
    fallback floor when the DB is unreachable."""
    try:
        from app.database import db
        from app.access import surfaces_for
        surfs = set(surfaces_for(db, role))
        if surfs:
            if "*" in surfs:
                return list(_FEATURE_BLURB.values())
            out = [b for s, b in _FEATURE_BLURB.items() if s in surfs]
            if out:
                return out
    except Exception:
        pass
    return ROLE_FEATURES.get(role or "basic", _PUBLIC_FEATURES)


def _cfg() -> dict:
    # MP_SMTP_* preferred; unprefixed SMTP_* accepted (compose/.env
    # convention) — either set alone must be enough to send.
    host = (os.getenv("MP_SMTP_HOST") or os.getenv("SMTP_HOST") or "").strip()
    port = os.getenv("MP_SMTP_PORT") or os.getenv("SMTP_PORT") or "587"
    user = (os.getenv("MP_SMTP_USER") or os.getenv("SMTP_USER") or "").strip()
    pw = (os.getenv("MP_SMTP_PASS") or os.getenv("SMTP_PASSWORD") or "").strip()
    return {
        "host": host,
        "port": int(port),
        "user": user,
        "password": pw,
        "sender": (os.getenv("MP_SMTP_FROM", "").strip()
                   or os.getenv("SMTP_FROM", "").strip()
                   or user
                   or "noreply@osprey-desk.local"),
    }


_PC_TTL = 60.0
_pc_cache: dict = {"checked_at": 0.0, "row": None, "err": None}


def _platform_row() -> dict:
    """The single platform_config row, cached. A missing table (older
    schema) or a DB hiccup degrades to {} — env keeps working."""
    import time
    now = time.monotonic()
    if now - _pc_cache["checked_at"] < _PC_TTL:
        return _pc_cache["row"] or {}
    try:
        from app.database import db
        rows = db.execute_query(
            "SELECT app_url, updated_by, updated_at, notes"
            " FROM platform_config WHERE id = 1")
        _pc_cache["row"] = dict(rows[0]) if rows else {}
        _pc_cache["err"] = None
    except Exception as exc:                       # table missing etc.
        _pc_cache["row"] = _pc_cache.get("row") or {}
        _pc_cache["err"] = str(exc)[:200]
    _pc_cache["checked_at"] = now
    return _pc_cache["row"] or {}


def platform_view() -> dict:
    """Effective platform config with per-field source for the admin
    card — db | env | default."""
    row = _platform_row()
    env_url = (os.getenv("MP_APP_URL") or os.getenv("APP_URL") or ""
               ).strip()
    db_url = (row.get("app_url") or "").strip()
    effective = (db_url or env_url or "http://localhost:3000"
                 ).rstrip("/")
    return {
        "app_url": effective,
        "source": ("db" if db_url else "env" if env_url else "default"),
        "db_value": db_url or None,
        "env_value": env_url or None,
        "updated_by": row.get("updated_by"),
        "updated_at": (row["updated_at"].isoformat()
                       if row.get("updated_at") else None),
        "notes": row.get("notes"),
        "config_read_error": _pc_cache.get("err"),
    }


def platform_update(fields: dict, updated_by: str) -> None:
    """Admin write path — '' clears a field so env/default takes over."""
    from app.database import db
    allowed = {"app_url", "notes"}
    sets, params = [], {}
    for k, v in fields.items():
        if k not in allowed:
            continue
        v = (str(v).strip() if v is not None else "")
        if k == "app_url" and v:
            if not v.startswith(("http://", "https://")):
                raise ValueError("app_url must start with http(s)://")
            v = v.rstrip("/")
        sets.append(f"{k} = :{k}")
        params[k] = v or None
    if not sets:
        return
    db.execute_update(
        "INSERT INTO platform_config (id) VALUES (1)"
        " ON CONFLICT (id) DO NOTHING")
    sets += ["updated_by = :ub", "updated_at = now()"]
    params["ub"] = updated_by
    db.execute_update(
        f"UPDATE platform_config SET {', '.join(sets)} WHERE id = 1",
        params)
    _pc_cache["checked_at"] = 0.0    # next app_url() reads fresh


def app_url() -> str:
    return platform_view()["app_url"]


def _hi(name: Optional[str]) -> str:
    return f"Hi {name.strip()}," if name and name.strip() else "Hi there,"


def send(to: str, subject: str, text: str) -> bool:
    """One plaintext message. Returns False when SMTP is unconfigured
    (link logged) or the send fails — callers decide whether to nag."""
    c = _cfg()
    if not c["host"]:
        logger.info("mailer(no smtp): to=%s subject=%s\n%s",
                    to, subject, text)
        return False
    msg = EmailMessage()
    msg["From"] = c["sender"]
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    try:
        with smtplib.SMTP(c["host"], c["port"], timeout=20) as s:
            s.ehlo()
            s.starttls()
            if c["user"]:
                s.login(c["user"], c["password"])
            s.send_message(msg)
        return True
    except Exception as e:                                  # noqa: BLE001
        logger.warning("mailer send failed to %s: %s", to, e)
        return False


def send_verification(email: str, link: str,
                      name: Optional[str] = None) -> bool:
    return send(
        email,
        "Welcome to EquityZoom — confirm your email",
        f"{_hi(name)}\n\n"
        "Thanks for signing up for EquityZoom — the desk that reads\n"
        "SEC filings, earnings prints, and market structure so you\n"
        "don't have to.\n\n"
        "One quick step before you're in — confirm this address so we\n"
        "know the inbox is really yours:\n\n"
        f"    {link}\n\n"
        "The link expires in 24 hours. If it lapses, sign in and we'll\n"
        "send a fresh one.\n\n"
        "Didn't sign up? Just ignore this message — the account won't\n"
        "activate and you won't hear from us again.\n\n"
        f"{_TEAM}\n",
    )


def _wrap_feature(label: str, href: str, blurb: str,
                  app: str) -> str:
    import textwrap
    body = textwrap.fill(
        f"* {label} — {blurb}.", width=66,
        initial_indent="  ", subsequent_indent="    ")
    return f"{body}\n    {app}{href}\n"


def send_welcome(email: str, name: Optional[str] = None,
                 role: Optional[str] = None) -> bool:
    """Fires when the verification link lands — the first real touch
    after signup, so it carries the product tour + feedback ask. The
    tour is role-scoped: it lists only surfaces the recipient can
    actually reach (ROLE_FEATURES mirrors the nav role map)."""
    app = app_url()
    tour = "\n".join(
        _wrap_feature(lbl, href, blurb, app)
        for lbl, href, blurb in features_for_role(role))
    return send(
        email,
        "You're in — here's what you can do on EquityZoom",
        f"{_hi(name)}\n\n"
        "Your email is verified and your account is live — welcome\n"
        "aboard.\n\n"
        "What your account can do:\n\n"
        f"{tour}\n"
        "Something confusing, broken, or missing? The Feedback page\n"
        f"({app}/feedback) lands directly on our desk — we read\n"
        "every note, and honest criticism is the most useful kind.\n\n"
        "If you didn't create this account, ignore this message —\n"
        "nothing further will happen.\n\n"
        f"{_TEAM}\n",
    )


def send_password_reset(email: str, link: str) -> bool:
    return send(
        email,
        "Reset your EquityZoom password",
        "Hi there,\n\n"
        "Someone asked to reset the password on this account. If it\n"
        "was you, pick a new one here:\n\n"
        f"    {link}\n\n"
        "The link works once and expires in 1 hour.\n\n"
        "Wasn't you? Ignore this message — your password stays exactly\n"
        "as it is, and nobody can change it without access to this\n"
        "inbox.\n\n"
        f"{_TEAM}\n",
    )


def send_username_recovery(email: str, username: str) -> bool:
    return send(
        email,
        "Your EquityZoom username",
        "Hi there,\n\n"
        "As requested, here's the username on this account:\n\n"
        f"    {username}\n\n"
        "Reminder: you sign in with your email address — the username\n"
        "is just an internal handle.\n\n"
        "Didn't ask for this? Ignore the message — nothing changed on\n"
        "your account.\n\n"
        f"{_TEAM}\n",
    )
