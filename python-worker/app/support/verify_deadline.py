"""Unverified-account deadline enforcement — the verify-deadline job.

Two passes per run:

1. Reminder (T-48h): unverified, still-active accounts whose deadline
   lands inside 48h get one nudge email (verify_reminded_at stamps so
   it never repeats).
2. Deactivate: unverified accounts past verify_deadline go inactive,
   every live session revokes, the min-iat watermark kills outstanding
   JWTs, and the user gets a straight "account inactive" note so the
   state isn't a mystery on their next login.
"""
import logging

logger = logging.getLogger(__name__)


def run() -> dict:
    from app.database import db
    from app.utils import mailer

    # --- pass 1: T-48h reminder --------------------------------------
    due = db.execute_query(
        "SELECT id::text AS id, email, first_name, verify_deadline"
        " FROM users"
        " WHERE email_verified = false AND is_active = true"
        "   AND verify_deadline IS NOT NULL"
        "   AND verify_deadline <= now() + interval '48 hours'"
        "   AND verify_deadline >  now()"
        "   AND verify_reminded_at IS NULL")
    from app.utils.auth import create_verify_token
    reminded = 0
    for u in due:
        link = f"{mailer.app_url()}/verify?token=" + \
            create_verify_token(u["id"], u["email"])
        when = str(u["verify_deadline"])[:16]
        mailer.send(
            u["email"],
            "Confirm your EquityZoom email — account pauses in 2 days",
            f"{mailer._hi(u.get('first_name'))}\n\n"
            "A quick reminder — your EquityZoom account still isn't\n"
            "email-verified, and unverified accounts pause at the\n"
            f"deadline ({when} UTC):\n\n"
            f"    {link}\n\n"
            "One click and you're fully in. If the deadline passes,\n"
            "sign in and ask us to reactivate — nothing is lost.\n\n"
            f"{mailer._TEAM}\n")
        db.execute_update(
            "UPDATE users SET verify_reminded_at = now()"
            " WHERE id = CAST(:u AS uuid)", {"u": u["id"]})
        reminded += 1

    # --- pass 2: deactivate past deadline -----------------------------
    expired = db.execute_query(
        "SELECT id::text AS id, email, first_name FROM users"
        " WHERE email_verified = false AND is_active = true"
        "   AND verify_deadline IS NOT NULL"
        "   AND verify_deadline <= now()")
    deactivated = 0
    for u in expired:
        db.execute_update(
            "UPDATE users SET is_active = false, updated_at = now(),"
            " sessions_invalidated_at = now()"
            " WHERE id = CAST(:u AS uuid)", {"u": u["id"]})
        db.execute_update(
            "UPDATE user_sessions SET revoked_at = now()"
            " WHERE user_id = CAST(:u AS uuid)"
            "   AND revoked_at IS NULL", {"u": u["id"]})
        from app.utils.auth import audit_event
        audit_event(db, "auto_deactivated_unverified",
                    user_id=u["id"], detail={"reason": "verify_deadline"})
        mailer.send(
            u["email"],
            "Your EquityZoom account is paused — one step to fix",
            f"{mailer._hi(u.get('first_name'))}\n\n"
            "Your account was created more than 5 days ago and the\n"
            "email address was never confirmed, so we've paused it —\n"
            "standard practice for accounts that can't prove they own\n"
            "their inbox.\n\n"
            "Nothing is deleted. To get back in, reply to this email\n"
            "or contact your admin — they can reactivate the account\n"
            "and send a fresh verification link.\n\n"
            "Didn't sign up? You can ignore this — the account stays\n"
            "inactive and you won't hear from us again.\n\n"
            f"{mailer._TEAM}\n")
        deactivated += 1

    return {"reminded": reminded, "deactivated": deactivated}
