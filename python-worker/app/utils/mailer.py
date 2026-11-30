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


def app_url() -> str:
    return (os.getenv("MP_APP_URL") or os.getenv("APP_URL")
            or "http://localhost:3000").rstrip("/")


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


def send_welcome(email: str, name: Optional[str] = None) -> bool:
    """Fires when the verification link lands — the first real touch
    after signup, so it carries the product tour + feedback ask."""
    app = app_url()
    return send(
        email,
        "You're in — here's your EquityZoom tour",
        f"{_hi(name)}\n\n"
        "Your email is verified and your account is live — welcome\n"
        "aboard.\n\n"
        "What you can do here:\n\n"
        "  * Board — the tracked universe at a glance: health scores,\n"
        "    thesis status, and what changed overnight.\n"
        f"    {app}/board\n\n"
        "  * Fundamentals — per-company deep dives: guidance vs.\n"
        "    delivery, driver commitments, and what the filings\n"
        "    actually say.\n"
        f"    {app}/equity\n\n"
        "  * Insights — research notes and quarterly briefs generated\n"
        "    straight from the latest filings.\n"
        f"    {app}/insights\n\n"
        "  * Portfolio & Alerts — track what you own and get pinged\n"
        "    when a filing, a signal, or the market regime shifts.\n"
        f"    {app}/portfolio\n\n"
        "  * Calendar & Earnings — who's reporting, what they\n"
        "    promised, and how it landed.\n"
        f"    {app}/earnings\n\n"
        "Good first stop: the Board. Pick a company you know well and\n"
        "see whether our score matches your own read — that's the\n"
        "fastest way to feel what the system does.\n\n"
        "Something confusing, broken, or missing? The Feedback page\n"
        f"({app}/feedback) lands directly on our desk — we read every\n"
        "note, and honest criticism is the most useful kind.\n\n"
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
