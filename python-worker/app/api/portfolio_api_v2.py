"""
Portfolio Management API v2
Industry-standard portfolio management with proper stocks table integration
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from app.api.params import SymPath, SymBody
from pydantic import BaseModel, EmailStr, Field
from typing import List, Optional, Dict, Any
from datetime import datetime, date, time, timedelta
import json
from decimal import Decimal
import uuid

from app.database import get_db
from app.config import settings
from app.utils.auth import (get_current_user, create_access_token,
                            create_verify_token, create_reset_token,
                            hash_password, verify_password,
                            password_errors, audit_event, verify_token)
from app.utils import mailer
from app.observability.logging import get_logger

logger = get_logger("portfolio_api_v2")

# ========================================
# IMPORTANT: Router Configuration Rules
# ========================================
# DO NOT ADD PREFIX HERE! Prefixes are managed in api_server.py
# WRONG: router = APIRouter(prefix="/api/v2/portfolio", tags=["portfolio-v2"])
# CORRECT: router = APIRouter(tags=["portfolio-v2"])
# ========================================
router = APIRouter(tags=["portfolio-v2"])

# ========================================
# Pydantic Models
# ========================================

class UserCreate(BaseModel):
    username: str
    email: EmailStr
    password: str
    full_name: Optional[str] = None

class UserResponse(BaseModel):
    id: str  # UUID
    username: str
    email: str
    full_name: Optional[str]
    role: str
    is_active: bool
    email_verified: bool = False
    created_at: datetime

class PortfolioCreate(BaseModel):
    name: str
    description: Optional[str] = None
    portfolio_type: str = "custom"
    # None → the role's preset (role_limits.default_initial_capital).
    # The field is bookkeeping metadata, never a gate — no calculator
    # reads it, holdings carry their own cost basis.
    initial_capital: Optional[Decimal] = None
    currency: str = "USD"

class PortfolioResponse(BaseModel):
    id: str  # UUID
    name: str
    description: Optional[str]
    portfolio_type: str
    initial_capital: Decimal
    currency: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    holdings_count: int = 0
    total_invested: Decimal = Decimal("0")
    is_default: bool = False

class HoldingCreate(BaseModel):
    symbol: SymBody  # Stock symbol from stocks table
    asset_type: str = "stock"
    shares_held: Decimal = Decimal("0")
    average_cost: Decimal = Decimal("0")
    notes: Optional[str] = None

class HoldingResponse(BaseModel):
    id: str  # UUID
    portfolio_id: str  # UUID
    symbol: SymBody
    asset_type: str
    shares_held: Decimal
    average_cost: Decimal
    total_cost: Decimal
    status: str
    created_at: datetime
    updated_at: datetime
    notes: Optional[str] = None
    # Enriched stock information
    company_name: Optional[str] = None
    exchange: Optional[str] = None
    sector: Optional[str] = None
    industry: Optional[str] = None
    stock_currency: Optional[str] = None

class SignalHistoryResponse(BaseModel):
    id: str  # UUID
    symbol: SymBody
    signal_type: str
    confidence: Decimal
    price: Decimal
    signal_date: date
    actual_outcome: Optional[str]
    actual_return: Optional[Decimal]
    days_held: Optional[int]

class ScheduleCreate(BaseModel):
    schedule_type: str
    schedule_time: time
    schedule_day: Optional[int] = None

class ScheduleResponse(BaseModel):
    id: str  # UUID
    portfolio_id: str  # UUID
    schedule_type: str
    schedule_time: time
    schedule_day: Optional[int]
    is_active: bool
    last_run: Optional[datetime]
    next_run: Optional[datetime]

# ========================================
# Test Endpoint
# ========================================

@router.get("/test")
async def test_endpoint():
    """Test endpoint to verify router is working"""
    return {"message": "Portfolio API v2 is working!"}

# ========================================
# User Management Endpoints
# ========================================

@router.post("/users/register", response_model=UserResponse)
async def register_user(user_data: UserCreate, db=Depends(get_db)):
    """Register a new user"""
    
    # Check if user exists
    existing_user = db.execute_query_positional(
        "SELECT id FROM users WHERE username = $1 OR email = $2",
        [user_data.username, user_data.email]
    )
    
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username or email already exists"
        )
    
    # Create user
    hashed_password = hash_password(user_data.password)
    
    db.execute_update_positional(
        """
        INSERT INTO users (username, email, password_hash, full_name)
        VALUES ($1, $2, $3, $4)
        """,
        [user_data.username, user_data.email, hashed_password, user_data.full_name]
    )
    
    # Get the created user
    user = db.execute_query_positional(
        "SELECT id, username, email, full_name, role, is_active, created_at FROM users WHERE username = $1",
        [user_data.username]
    )[0]
    
    return UserResponse(
        id=str(user['id']),
        username=user['username'],
        email=user['email'],
        full_name=user['full_name'],
        role=user['role'],
        is_active=user['is_active'],
        created_at=user['created_at'] if 'created_at' in user else datetime.now()
    )

# legal document version accepted at signup — journaled on the audit
# row; bump when /terms changes so consent can be re-collected
_TERMS_VERSION = "2025-11-01"


# Signup — the human-facing account creation path. Role is always
# 'basic' server-side: privilege is never taken from the request.
class SignupRequest(BaseModel):
    first_name: str
    last_name: str
    email: EmailStr
    password: str


def _admin_override(user: dict) -> str:
    """MP_PLATFORM_ADMINS (comma-sep usernames or emails) elevates the
    stored role — survives DB resets for operator accounts."""
    import os
    admins = {u.strip().lower() for u in
              os.getenv("MP_PLATFORM_ADMINS", "").split(",") if u.strip()}
    if (user.get("username") or "").lower() in admins or \
       (user.get("email") or "").lower() in admins:
        return "admin"
    return user.get("role") or "basic"


def _session_token(user: dict, jti: Optional[str] = None) -> str:
    """UI session token — longer-lived than the 30min API default;
    the cookie on the frontend carries the same horizon. jti joins the
    token to its user_sessions row for per-session revocation."""
    import os
    days = float(os.getenv("MP_SESSION_DAYS", "7"))
    role = _admin_override(user)
    # stamp the role's surfaces into the token — the edge gate and
    # nav render the same list /admin/access edits, no edge DB hit.
    # Edits apply on the user's next login.
    from app.access import surfaces_for
    from app.database import db as _db
    surfaces = surfaces_for(_db, role)
    return create_access_token(
        data={"sub": str(user["id"]), "username": user["username"],
              "role": role, "email": user["email"],
              "email_verified": bool(user.get("email_verified")),
              "surfaces": surfaces},
        expires_delta=timedelta(days=days), jti=jti)


def _client_ip(request) -> Optional[str]:
    fwd = request.headers.get("x-forwarded-for", "") if request else ""
    return (fwd.split(",")[0].strip() or
            (request.client.host if request and request.client else None))


def _device_label(ua: Optional[str]) -> Optional[str]:
    """Coarse 'Chrome · macOS' label — enough for the admin activity
    view to answer 'which device' without a UA-parsing dependency."""
    if not ua:
        return None
    os_name = ("Windows" if "Windows" in ua else
               "macOS" if "Mac OS X" in ua or "Macintosh" in ua else
               "iOS" if "iPhone" in ua or "iPad" in ua else
               "Android" if "Android" in ua else
               "Linux" if "Linux" in ua else "other")
    if "Edg/" in ua:
        br = "Edge"
    elif "OPR/" in ua or "Opera" in ua:
        br = "Opera"
    elif "Chrome/" in ua:
        br = "Chrome"
    elif "Firefox/" in ua:
        br = "Firefox"
    elif "Safari/" in ua:
        br = "Safari"
    elif "curl" in ua:
        br = "curl"
    elif "python" in ua.lower():
        br = "python"
    else:
        br = "other"
    return f"{br} · {os_name}"


def _geo_ip(ip: Optional[str]) -> dict:
    """Best-effort coarse geo (country/city) for the session journal —
    free ip-api.com lookup, short timeout, never blocks a login.
    Private/loopback space skips the call entirely."""
    if not ip or ip.startswith(("127.", "10.", "192.168.", "172.16.",
                                "172.17.", "172.18.", "172.19.",
                                "172.2", "::1", "fe80:")):
        return {}
    try:
        import urllib.request, json as _json
        req = urllib.request.Request(
            f"http://ip-api.com/json/{ip}"
            "?fields=status,country,city",
            headers={"User-Agent": "equityzoom-auth"})
        j = _json.loads(urllib.request.urlopen(req, timeout=1.5).read())
        if j.get("status") == "success":
            return {"ip_country": j.get("country"),
                    "ip_city": j.get("city")}
    except Exception:
        pass
    return {}


def _journal_session(db, user_id: str, jti: str, request) -> None:
    """One row per sign-in — who, from where, on what. Never raises:
    the audit trail must not become a login failure mode."""
    try:
        ip = _client_ip(request)
        ua = (request.headers.get("user-agent") or "")[:300] \
            if request else None
        geo = _geo_ip(ip)
        db.execute_update(
            "INSERT INTO user_sessions"
            " (jti, user_id, ip, user_agent, device_label,"
            "  ip_country, ip_city, last_seen_at)"
            " VALUES (:j, CAST(:u AS uuid), :ip, :ua, :dl,"
            " :co, :ci, now())",
            {"j": jti, "u": user_id, "ip": ip, "ua": ua,
             "dl": _device_label(ua),
             "co": geo.get("ip_country"), "ci": geo.get("ip_city")})
    except Exception as exc:
        logger.warning("session journal failed: %r", exc)


def _send_verification(user_id: str, email: str,
                       name: Optional[str] = None) -> None:
    """Fire-and-forget — SMTP slowness or outage must never make
    signup look broken; the UI can always resend."""
    import asyncio
    link = f"{mailer.app_url()}/verify?token=" + \
        create_verify_token(user_id, email)
    asyncio.get_event_loop().run_in_executor(
        None, mailer.send_verification, email, link, name)


# Login request model — `username` accepts an email too; humans log in
# with email, the device account still uses its username.
class LoginRequest(BaseModel):
    username: str
    password: str

class LoginResponse(BaseModel):
    access_token: str
    token_type: str
    user: UserResponse


@router.post("/users/signup", response_model=LoginResponse)
async def signup_user(body: SignupRequest, request: Request,
                      db=Depends(get_db)):
    """Create an account from the signup form — email is the login
    identity and doubles as username; every signup lands 'basic'."""
    email = body.email.lower().strip()
    weak = password_errors(body.password)
    if weak:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "password needs " + ", ".join(weak))
    if db.execute_query_positional(
            "SELECT id FROM users WHERE email = $1", [email]):
        audit_event(db, "signup_failed", email=email,
                    detail={"reason": "email_exists"}, request=request)
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "an account with this email already exists")
    full = f"{body.first_name.strip()} {body.last_name.strip()}".strip()
    db.execute_update_positional(
        """INSERT INTO users (username, email, password_hash, full_name,
                              first_name, last_name, role)
           VALUES ($1, $2, $3, $4, $5, $6, 'basic')""",
        [email, email, hash_password(body.password), full,
         body.first_name.strip(), body.last_name.strip()])
    user = db.execute_query_positional(
        "SELECT id, username, email, full_name, role, is_active,"
        " email_verified, created_at"
        " FROM users WHERE email = $1", [email])[0]
    audit_event(db, "signup", user_id=user["id"], email=email,
                detail={"terms_version": _TERMS_VERSION}, request=request)
    try:
        _send_verification(str(user["id"]), email, body.first_name)
    except Exception as e:                                  # noqa: BLE001
        logger.debug("verification send skipped: %s", e)
    return LoginResponse(
        access_token=_session_token(user), token_type="bearer",
        user=UserResponse(id=str(user["id"]), username=user["username"],
                          email=user["email"], full_name=user["full_name"],
                          role=user["role"], is_active=user["is_active"],
                          email_verified=user.get("email_verified") or False,
                          created_at=user["created_at"]))


@router.post("/users/login", response_model=LoginResponse)
async def login_user(login_data: LoginRequest, request: Request,
                     db=Depends(get_db)):
    """Authenticate user and return JWT token"""

    ident = login_data.username.strip()
    logger.info(f"Login attempt for: {ident}")

    user = db.execute_query_positional(
        """
        SELECT id, username, email, password_hash, full_name, role,
               is_active, email_verified, created_at
        FROM users WHERE username = $1 OR lower(email) = $2
        """,
        [ident, ident.lower()]
    )

    if not user:
        logger.warning(f"Login failed: '{ident}' not found")
        audit_event(db, "login_failed", email=ident,
                    detail={"reason": "no_account"}, request=request)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials"
        )

    user_data = user[0]

    if not user_data['is_active']:
        logger.warning(f"Login failed: '{ident}' is inactive")
        audit_event(db, "login_failed", user_id=user_data['id'],
                    email=user_data['email'],
                    detail={"reason": "inactive"}, request=request)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive"
        )

    if not verify_password(login_data.password, user_data['password_hash']):
        logger.warning(f"Login failed: Invalid password for '{ident}'")
        audit_event(db, "login_failed", user_id=user_data['id'],
                    email=user_data['email'],
                    detail={"reason": "bad_password"}, request=request)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials"
        )

    logger.info(f"Login successful: {user_data['username']}")

    # Update last login
    db.execute_update(
        "UPDATE users SET last_login = :now WHERE id = :user_id",
        {"now": datetime.now(), "user_id": user_data['id']}
    )
    audit_event(db, "login", user_id=user_data['id'],
                email=user_data['email'], request=request)

    # journal the session (ip/device/geo) — the jti in the token joins
    # it for per-session revoke. The frontend's internal device account
    # logs in through this same route per server call; its rows would
    # be pure noise in the admin activity view, so it's skipped.
    import uuid, os
    jti = uuid.uuid4().hex
    if ident != os.getenv("MP_LOCAL_USERNAME", "__noenv__"):
        _journal_session(db, user_data['id'], jti, request)

    role = _admin_override(user_data)
    return LoginResponse(
        access_token=_session_token(user_data, jti=jti),
        token_type="bearer",
        user=UserResponse(
            id=str(user_data['id']),
            username=user_data['username'],
            email=user_data['email'],
            full_name=user_data['full_name'],
            role=role,
            is_active=user_data['is_active'],
            email_verified=user_data.get('email_verified') or False,
            created_at=user_data['created_at'] if 'created_at' in user_data else datetime.now()
        )
    )

@router.post("/users/session/refresh")
async def session_refresh(current_user: dict = Depends(get_current_user),
                          db=Depends(get_db)):
    """Sliding session — swap a live token for a fresh mint. Called by
    the frontend middleware once a token ages past ~24h: active users
    stay signed in indefinitely (the cookie rolls), idle >session-days
    still lands on login — the email-style model.

    get_current_user already enforces expiry + the revocation checks
    (is_active / watermark / jti), so a revoked session can't renew
    itself. The fresh token re-stamps role + surfaces from the roles
    row — permission changes propagate on the next refresh instead of
    waiting for a full re-login. Same jti → the session's journal row
    (device/ip + per-session revoke) stays continuous."""
    rows = db.execute_query_positional(
        """SELECT id, username, email, full_name, role, is_active,
                  email_verified, created_at
             FROM users WHERE id = $1""",
        [current_user["id"]])
    if not rows:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "session expired — sign in again")
    return {"access_token": _session_token(
                rows[0], jti=current_user.get("jti")),
            "token_type": "bearer"}


class VerifyRequest(BaseModel):
    token: str


@router.post("/users/verify")
async def verify_email(body: VerifyRequest, request: Request,
                       db=Depends(get_db)):
    """Consume an emailed verification token — proves the inbox is
    reachable. The token is purpose-scoped and can't act as a session."""
    try:
        payload = verify_token(body.token)
    except HTTPException as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "this verification link is invalid or expired")
    if payload.get("purpose") != "email-verify":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "not a verification token")
    rows = db.execute_update(
        "UPDATE users SET email_verified = true, email_verified_at = NOW()"
        " WHERE id = :id AND email = :em AND NOT email_verified",
        {"id": payload.get("sub"), "em": payload.get("email")})
    if not rows:
        already = db.execute_query_positional(
            "SELECT email_verified FROM users WHERE id = $1",
            [payload.get("sub")])
        if already and already[0]["email_verified"]:
            return {"verified": True, "already": True}
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "verification link doesn't match an account")
    audit_event(db, "email_verified", user_id=payload.get("sub"),
                email=payload.get("email"), request=request)
    try:
        import asyncio
        u = db.execute_query_positional(
            "SELECT first_name, full_name, role FROM users"
            " WHERE id = $1",
            [payload.get("sub")])[0]
        name = u.get("first_name") or u.get("full_name")
        asyncio.get_event_loop().run_in_executor(
            None, mailer.send_welcome, payload.get("email"), name,
            u.get("role"))
    except Exception as e:                                  # noqa: BLE001
        logger.debug("welcome send skipped: %s", e)
    return {"verified": True}


@router.post("/users/resend-verification")
async def resend_verification(current_user: dict = Depends(get_current_user),
                              db=Depends(get_db)):
    """Re-issue the verification email for the signed-in user."""
    if db.execute_query_positional(
            "SELECT email_verified FROM users WHERE id = $1",
            [current_user["id"]])[0].get("email_verified"):
        return {"sent": False, "already": True}
    _send_verification(current_user["id"], current_user["email"])
    return {"sent": True}


class RecoveryRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    password: str


def _user_for_email(db, email: str) -> dict | None:
    rows = db.execute_query_positional(
        "SELECT id, username, email, is_active FROM users"
        " WHERE lower(email) = lower($1)", [email])
    return rows[0] if rows else None


@router.post("/users/forgot-password")
async def forgot_password(body: RecoveryRequest, request: Request,
                          db=Depends(get_db)):
    """Email a reset link to the account's address. Always answers the
    same way — the response can't leak whether an account exists; only
    the inbox holder learns anything."""
    u = _user_for_email(db, body.email)
    if u and u.get("is_active", True):
        import asyncio
        link = f"{mailer.app_url()}/reset-password?token=" + \
            create_reset_token(u["id"], u["email"])
        asyncio.get_event_loop().run_in_executor(
            None, mailer.send_password_reset, u["email"], link)
        audit_event(db, "password_reset_requested", user_id=u["id"],
                    email=u["email"], request=request)
    return {"sent": True}


@router.post("/users/forgot-username")
async def forgot_username(body: RecoveryRequest, request: Request,
                          db=Depends(get_db)):
    """Email the username to the account's address — same anti-
    enumeration shape as the reset flow."""
    u = _user_for_email(db, body.email)
    if u and u.get("is_active", True):
        import asyncio
        asyncio.get_event_loop().run_in_executor(
            None, mailer.send_username_recovery,
            u["email"], u["username"])
        audit_event(db, "username_recovery_requested",
                    user_id=u["id"], email=u["email"], request=request)
    return {"sent": True}


@router.post("/users/reset-password")
async def reset_password(body: ResetPasswordRequest, request: Request,
                         db=Depends(get_db)):
    """Consume an emailed reset token — sets the new password after the
    strength check. Token must be purpose-scoped AND fresher than the
    account's last write, which is what makes a link single-use."""
    try:
        payload = verify_token(body.token)
    except HTTPException:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "this reset link is invalid or expired")
    if payload.get("purpose") != "password-reset":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "not a password-reset token")
    weak = password_errors(body.password)
    if weak:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"password needs {', '.join(weak)}")
    rows = db.execute_query_positional(
        "SELECT id, updated_at FROM users WHERE id = $1",
        [payload.get("sub")])
    if not rows:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "reset link doesn't match an account")
    iat = payload.get("iat")
    if iat is not None:
        touched = db.execute_query_positional(
            "SELECT EXTRACT(EPOCH FROM updated_at) > $1 AS stale"
            " FROM users WHERE id = $2",
            [int(iat), rows[0]["id"]])
        if touched and touched[0]["stale"]:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "this reset link was already used or superseded")
    db.execute_update(
        "UPDATE users SET password_hash = :h, updated_at = NOW()"
        " WHERE id = :id",
        {"h": hash_password(body.password), "id": rows[0]["id"]})
    audit_event(db, "password_reset", user_id=rows[0]["id"],
                email=payload.get("email"), request=request)
    return {"reset": True}


# ========================================
# Portfolio Management Endpoints
# ========================================

@router.post("/users/logout")
async def logout_user(request: Request,
                      current_user: dict = Depends(get_current_user),
                      db=Depends(get_db)):
    """Journal the sign-out — the cookie dies client-side; the ledger
    is what remembers it happened."""
    audit_event(db, "logout", user_id=current_user["id"],
                email=current_user.get("email"), request=request)
    return {"message": "logged out"}


def _owns_book(db, portfolio_id: str, user: dict) -> bool:
    """Caller may read/mutate this book — the owner, or an admin."""
    if user.get("role") == "admin":
        return True
    return bool(db.execute_query_positional(
        "SELECT 1 FROM portfolios WHERE id = $1 AND user_id = $2",
        [portfolio_id, user["id"]]))


# -- tier limits (migration 256: caps are data, not code) -----------------------

_LIMITS_FALLBACK = {"max_portfolios": 2, "max_holdings_per_portfolio": 15,
                    "default_initial_capital": 10000}
_NEXT_TIER = {"basic": "advanced", "advanced": "super-user",
              "super-user": "admin"}


def _limits(db, role: str) -> dict:
    """The caller's caps — one pkey read per write, 4-row table.
    Unknown roles degrade to basic's caps (fail-closed); a missing
    role_limits row gets the hardcoded basic fallback so a skipped
    migration can't quietly open the floodgates."""
    rows = db.execute_query_positional(
        "SELECT role, max_portfolios, max_holdings_per_portfolio,"
        " default_initial_capital"
        " FROM role_limits WHERE role IN ($1, 'basic')"
        " ORDER BY CASE WHEN role = $1 THEN 0 ELSE 1 END LIMIT 1",
        [role])
    if not rows:
        return dict(_LIMITS_FALLBACK)
    return {"max_portfolios": rows[0]["max_portfolios"],
            "max_holdings_per_portfolio":
                rows[0]["max_holdings_per_portfolio"],
            "default_initial_capital":
                float(rows[0].get("default_initial_capital") or 10000)}


def _limit_403(kind: str, used: int, limit: int, role: str):
    """Soft wall — the denial carries the next tier's gain so the UI
    can render the upgrade moment, not a bare 'no'."""
    next_tier = _NEXT_TIER.get(role)
    thing = "book" if kind == "portfolio" else "position"
    base = (f"You've used all {limit} {thing}s on the {role} plan"
            if limit != 1 else
            f"The {role} plan allows {limit} {thing} — you've used it")
    if next_tier == "admin":
        how = "Contact your admin for more room."
    elif next_tier:
        how = (f"Upgrade to {next_tier} for more {thing}s, or contact "
               f"your admin.")
    else:
        how = "Contact your admin for more room."
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "error": f"{kind}_limit",
            "message": f"{base}. {how}",
            "used": used, "limit": limit, "role": role,
            "upgrade_to": next_tier,
        })


@router.get("/portfolios/limits")
async def portfolio_limits(current_user: dict = Depends(get_current_user),
                           db=Depends(get_db)):
    """The caller's caps + current usage — feeds the UI meter and the
    upgrade hint. Read surface; the writes still re-check at request
    time (this can be stale, enforcement cannot)."""
    role = _admin_override(current_user)
    lim = _limits(db, role)
    used = db.execute_query_positional(
        "SELECT COUNT(*) AS n FROM portfolios"
        " WHERE user_id = $1 AND is_active",
        [current_user["id"]])[0]["n"]
    return {"role": role,
            "used_portfolios": used,
            "max_portfolios": lim["max_portfolios"],
            "max_holdings_per_portfolio":
                lim["max_holdings_per_portfolio"],
            "default_initial_capital":
                lim["default_initial_capital"],
            "upgrade_to": _NEXT_TIER.get(role)}


@router.get("/portfolios", response_model=List[PortfolioResponse])
async def get_user_portfolios(current_user: dict = Depends(get_current_user), db=Depends(get_db)):
    """Get the caller's books — scoped to user_id now that real
    sign-in exists. Admin keeps the unfiltered list: their cockpit
    spans the desk's books regardless of owning account row."""

    portfolios = db.execute_query(
        """
        SELECT id, name, description, portfolio_type, initial_capital, currency,
               is_active, created_at, updated_at, holdings_count, total_invested,
               is_default
        FROM portfolio_summary
        WHERE (:adm OR user_id::text = :uid)
        ORDER BY (is_default AND user_id::text = :uid) DESC,
                 created_at DESC
        """,
        {"adm": current_user.get("role") == "admin",
         "uid": current_user["id"]}
    )
    
    portfolio_responses = []
    for portfolio in portfolios:
        try:
            portfolio_responses.append(PortfolioResponse(
                id=str(portfolio['id']),
                name=portfolio['name'] or 'book',
                description=portfolio['description'],
                portfolio_type=portfolio['portfolio_type'] or 'custom',
                initial_capital=float(portfolio['initial_capital'] or 0),
                # prod had a book with currency=NULL — one NULL field
                # used to 500 the entire list for anyone who can see it
                currency=portfolio['currency'] or 'USD',
                is_active=(portfolio['is_active']
                           if portfolio['is_active'] is not None
                           else True),
                created_at=portfolio['created_at']
                           or portfolio['updated_at'] or datetime.now(),
                updated_at=portfolio['updated_at']
                           or portfolio['created_at'] or datetime.now(),
                holdings_count=portfolio['holdings_count'] or 0,
                total_invested=float(portfolio['total_invested'] or 0),
                is_default=bool(portfolio.get('is_default'))
            ))
        except Exception:
            # one malformed book row used to 500 the entire list —
            # degrade that row, don't take down the cockpit
            logger.exception("portfolios list: bad row %s",
                             portfolio.get('id'))
    return portfolio_responses

@router.post("/portfolios", response_model=PortfolioResponse)
async def create_portfolio(
    portfolio_data: PortfolioCreate,
    request: Request,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Create a new portfolio — the user's first book becomes their
    default automatically (industry convention: the primary account is
    implicit, never something the user must designate)."""
    role = _admin_override(current_user)
    used = db.execute_query_positional(
        "SELECT COUNT(*) AS n FROM portfolios"
        " WHERE user_id = $1 AND is_active",
        [current_user["id"]])[0]["n"]
    lim = _limits(db, role)
    max_books = lim["max_portfolios"]
    if max_books is not None and used >= max_books:
        _limit_403("portfolio", used, max_books, role)

    audit_event(db, "portfolio.create", user_id=current_user["id"],
                detail={"name": portfolio_data.name,
                        "type": portfolio_data.portfolio_type},
                request=request)

    is_default = used == 0
    # explicit client value wins; omitted → the role's preset
    capital = (portfolio_data.initial_capital
               if portfolio_data.initial_capital is not None
               else lim["default_initial_capital"])
    db.execute_update_positional(
        """
        INSERT INTO portfolios (user_id, name, description, portfolio_type, initial_capital, currency, is_default)
        VALUES ($1, $2, $3, $4, $5, $6, $7)
        """,
        [current_user["id"], portfolio_data.name, portfolio_data.description,
         portfolio_data.portfolio_type, capital,
         portfolio_data.currency, is_default]
    )
    
    # Get the created portfolio (most recent one for this user)
    portfolio = db.execute_query_positional(
        """
        SELECT id, name, description, portfolio_type, initial_capital, currency, 
               is_active, created_at, updated_at, holdings_count, total_invested
        FROM portfolio_summary 
        WHERE user_id = $1 
        ORDER BY created_at DESC 
        LIMIT 1
        """,
        [current_user["id"]]
    )[0]
    
    return PortfolioResponse(
        id=str(portfolio['id']),
        name=portfolio['name'],
        description=portfolio['description'],
        portfolio_type=portfolio['portfolio_type'],
        initial_capital=float(portfolio['initial_capital']),
        currency=portfolio['currency'],
        is_active=portfolio['is_active'],
        created_at=portfolio['created_at'],
        updated_at=portfolio['updated_at'],
        holdings_count=portfolio['holdings_count'],
        total_invested=float(portfolio['total_invested'])
    )

@router.delete("/portfolios/{portfolio_id}")
async def delete_portfolio(
    portfolio_id: str,
    request: Request,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Delete a book and its holdings (FK cascade). Hard delete —
    the journal tables don't key off portfolios, so nothing else
    is orphaned."""
    if not _owns_book(db, portfolio_id, current_user):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Portfolio not found"
        )
    portfolio = db.execute_query_positional(
        "SELECT id, name, is_default, user_id"
        " FROM portfolios WHERE id = $1",
        [portfolio_id]
    )
    db.execute_update_positional(
        "DELETE FROM portfolios WHERE id = $1", [portfolio_id]
    )
    # the default book is gone — the oldest surviving book takes over
    # so add-stock actions still have an implicit target
    if portfolio and portfolio[0].get("is_default"):
        db.execute_update_positional(
            """
            UPDATE portfolios SET is_default = TRUE
            WHERE id = (
                SELECT id FROM portfolios
                WHERE user_id = $1 AND is_active
                ORDER BY created_at ASC LIMIT 1)
            """,
            [portfolio[0]["user_id"]]
        )
    audit_event(db, "portfolio.delete", user_id=current_user["id"],
                detail={"portfolio_id": portfolio_id,
                        "name": portfolio[0]['name']},
                request=request)
    return {"message": f"Portfolio '{portfolio[0]['name']}' deleted"}


class PortfolioPatch(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


@router.patch("/portfolios/{portfolio_id}", response_model=PortfolioResponse)
async def patch_portfolio(
    portfolio_id: str,
    patch: PortfolioPatch,
    request: Request,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Rename / re-describe a book — auto-named books ("Book 3")
    need a way to become "dividend picks" after the fact."""
    if not _owns_book(db, portfolio_id, current_user):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Portfolio not found"
        )
    name = (patch.name or "").strip()
    if patch.name is not None and not name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Name can't be empty")
    sets, params = [], []
    if patch.name is not None:
        sets.append(f"name = ${len(params) + 1}"); params.append(name)
    if patch.description is not None:
        sets.append(f"description = ${len(params) + 1}")
        params.append(patch.description)
    if sets:
        sets.append("updated_at = now()")
        params.append(portfolio_id)
        db.execute_update_positional(
            f"UPDATE portfolios SET {', '.join(sets)} WHERE id = ${len(params)}",
            params)
        audit_event(db, "portfolio.rename",
                    user_id=current_user["id"],
                    detail={"portfolio_id": portfolio_id, "name": name},
                    request=request)
    row = db.execute_query_positional(
        "SELECT * FROM portfolio_summary WHERE id = $1",
        [portfolio_id])
    if not row:
        raise HTTPException(status_code=404, detail="Portfolio not found")
    row[0]["id"] = str(row[0]["id"])   # UUID → str: response model
    return row[0]                      # types id as str, no coercion

@router.get("/portfolios/{portfolio_id}/holdings", response_model=List[HoldingResponse])
async def get_portfolio_holdings(
    portfolio_id: str,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Get all holdings for a portfolio"""

    if not _owns_book(db, portfolio_id, current_user):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Portfolio not found"
        )
    
    # Get enriched holdings
    holdings = db.execute_query_positional(
        """
        SELECT id, portfolio_id, symbol, asset_type, shares_held, average_cost,
               status, created_at, updated_at, notes, company_name, exchange,
               sector, industry, stock_currency, total_cost
        FROM portfolio_holdings_enriched
        WHERE portfolio_id = $1 AND status = 'active'
        ORDER BY created_at DESC
        """,
        [portfolio_id]
    )
    
    holding_responses = []
    for holding in holdings:
        try:
            holding_responses.append(HoldingResponse(
                id=str(holding['id']),
                portfolio_id=str(holding['portfolio_id']),
                symbol=holding['symbol'],
                asset_type=holding['asset_type'],
                shares_held=float(holding['shares_held'] or 0),
                average_cost=float(holding['average_cost'] or 0),
                total_cost=float(holding['total_cost'] or 0),
                status=holding['status'],
                created_at=holding['created_at']
                           or holding['updated_at'] or datetime.now(),
                updated_at=holding['updated_at']
                           or holding['created_at'] or datetime.now(),
                notes=holding['notes'],
                company_name=holding['company_name'],
                exchange=holding['exchange'],
                sector=holding['sector'],
                industry=holding['industry'],
                stock_currency=holding['stock_currency']
            ))
        except Exception:
            logger.exception("holdings list: bad row %s",
                             holding.get('id'))
    return holding_responses

@router.post("/portfolios/{portfolio_id}/holdings", response_model=HoldingResponse)
async def add_holding(
    portfolio_id: str,
    holding_data: HoldingCreate,
    request: Request,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Add a holding to a portfolio"""
    if not _owns_book(db, portfolio_id, current_user):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That book doesn't exist — create a book first, "
                   "then add stocks to it"
        )
    audit_event(db, "holding.add", user_id=current_user["id"],
                detail={"portfolio_id": portfolio_id,
                        "symbol": holding_data.symbol.upper(),
                        "shares": str(holding_data.shares_held),
                        "avg_cost": str(holding_data.average_cost)},
                request=request)
    
    # Check if holding already exists
    existing = db.execute_query_positional(
        "SELECT id FROM portfolio_holdings WHERE portfolio_id = $1 AND symbol = $2",
        [portfolio_id, holding_data.symbol.upper()]
    )
    
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Holding for {holding_data.symbol.upper()} already exists in this portfolio"
        )

    # Tier cap on positions per book — soft wall, checked at request
    # time against the count about to be exceeded.
    role = _admin_override(current_user)
    max_holdings = _limits(db, role)["max_holdings_per_portfolio"]
    if max_holdings is not None:
        used = db.execute_query_positional(
            "SELECT COUNT(*) AS n FROM portfolio_holdings"
            " WHERE portfolio_id = $1 AND status = 'active'",
            [portfolio_id])[0]["n"]
        if used >= max_holdings:
            _limit_403("holdings", used, max_holdings, role)

    # Symbol must already live in stocks — users add positions against
    # the admitted universe, admins admit new symbols (typing a fresh
    # ticker in an admin's book is the vivify path; POST /stocks/add
    # is the enriched one). Keeps typo rows out of the pipelines.
    sym = holding_data.symbol.upper()
    known = db.execute_query_positional(
        "SELECT id FROM stocks WHERE symbol = $1 AND is_active = TRUE",
        [sym])
    if not known:
        if role != "admin":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": f"{sym} isn't in the system yet — "
                        "your admin can add it to start coverage."})
        db.execute_update_positional(
            """
            INSERT INTO stocks (symbol, is_active, created_at, updated_at)
            VALUES ($1, TRUE, NOW(), NOW())
            ON CONFLICT (symbol) DO UPDATE SET is_active = TRUE
            """,
            [sym]
        )
    
    # Add holding
    db.execute_update_positional(
        """
        INSERT INTO portfolio_holdings
        (portfolio_id, symbol, asset_type, shares_held, average_cost, notes)
        VALUES ($1, $2, $3, $4, $5, $6)
        """,
        [portfolio_id, holding_data.symbol.upper(), holding_data.asset_type,
         holding_data.shares_held, holding_data.average_cost, holding_data.notes]
    )

    # Mirror into portfolio_positions — the signal layer (earnings
    # watch, tiers, thesis, book risk) reads positions, not holdings.
    # Without this, a UI add is invisible to every engine.
    stock_row = db.execute_query_positional(
        "SELECT id FROM stocks WHERE symbol = $1",
        [holding_data.symbol.upper()])
    if stock_row:
        db.execute_update_positional(
            """
            INSERT INTO portfolio_positions
                (portfolio_id, stock_id, quantity, avg_price, updated_at)
            VALUES ($1, $2, $3, $4, NOW())
            ON CONFLICT (portfolio_id, stock_id)
            DO UPDATE SET quantity = EXCLUDED.quantity,
                avg_price = EXCLUDED.avg_price, updated_at = NOW()
            """,
            [portfolio_id, stock_row[0]['id'],
             float(holding_data.shares_held), float(holding_data.average_cost)])

    # Best-effort: prime bars/fundamentals/earnings + resolve FV in the
    # background so a fresh add isn't decision-blind until the next
    # scheduled sweep.
    try:
        from app.workers.job_producer import enqueue_fair_value_warmup
        enqueue_fair_value_warmup(holding_data.symbol.upper(),
                                  portfolio_id=portfolio_id)
    except Exception:
        pass

    # Fan the symbol into the universe book — ops' single-book window
    # onto every symbol in the system (idempotent, never raises).
    try:
        from app.signals.symbol_tiers import track_in_universe
        track_in_universe(holding_data.symbol, "user-add")
    except Exception:
        pass

    # Get the created holding
    holding = db.execute_query_positional(
        """
        SELECT id, portfolio_id, symbol, asset_type, shares_held, average_cost,
               status, created_at, updated_at, notes, company_name, exchange,
               sector, industry, stock_currency, total_cost
        FROM portfolio_holdings_enriched
        WHERE portfolio_id = $1 AND symbol = $2
        """,
        [portfolio_id, holding_data.symbol.upper()]
    )[0]
    
    return HoldingResponse(
        id=str(holding['id']),
        portfolio_id=str(holding['portfolio_id']),
        symbol=holding['symbol'],
        asset_type=holding['asset_type'],
        shares_held=float(holding['shares_held']),
        average_cost=float(holding['average_cost']),
        total_cost=float(holding['total_cost']),
        status=holding['status'],
        created_at=holding['created_at'],
        updated_at=holding['updated_at'],
        notes=holding['notes'],
        company_name=holding['company_name'],
        exchange=holding['exchange'],
        sector=holding['sector'],
        industry=holding['industry'],
        stock_currency=holding['stock_currency']
    )

@router.put("/portfolios/{portfolio_id}/holdings/{symbol}", response_model=HoldingResponse)
async def update_holding(
    portfolio_id: str,
    symbol: SymPath,
    holding_data: HoldingCreate,
    request: Request,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Update a holding in a portfolio"""
    if not _owns_book(db, portfolio_id, current_user):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Portfolio not found"
        )
    audit_event(db, "holding.update", user_id=current_user["id"],
                detail={"portfolio_id": portfolio_id,
                        "symbol": symbol.upper(),
                        "shares": str(holding_data.shares_held),
                        "avg_cost": str(holding_data.average_cost)},
                request=request)
    
    # Check if holding exists
    existing = db.execute_query_positional(
        "SELECT id FROM portfolio_holdings WHERE portfolio_id = $1 AND symbol = $2",
        [portfolio_id, symbol.upper()]
    )
    
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Holding for {symbol.upper()} not found in this portfolio"
        )
    
    # Update holding
    db.execute_update_positional(
        """
        UPDATE portfolio_holdings
        SET shares_held = $1, average_cost = $2, asset_type = $3,
            notes = $4, updated_at = CURRENT_TIMESTAMP
        WHERE portfolio_id = $5 AND symbol = $6
        """,
        [
            holding_data.shares_held,
            holding_data.average_cost,
            holding_data.asset_type,
            holding_data.notes or "",
            portfolio_id,
            symbol.upper()
        ]
    )

    # keep the signal-layer mirror in step
    db.execute_update_positional(
        """
        UPDATE portfolio_positions pp
        SET quantity = $1, avg_price = $2, updated_at = NOW()
        FROM stocks s
        WHERE pp.stock_id = s.id AND s.symbol = $3 AND pp.portfolio_id = $4
        """,
        [float(holding_data.shares_held), float(holding_data.average_cost),
         symbol.upper(), portfolio_id])
    
    # Get updated holding
    updated_holding = db.execute_query_positional(
        """
        SELECT ph.*, s.company_name, s.exchange, s.sector, s.industry, s.currency as stock_currency
        FROM portfolio_holdings ph
        LEFT JOIN stocks s ON ph.symbol = s.symbol
        WHERE ph.portfolio_id = $1 AND ph.symbol = $2
        """,
        [portfolio_id, symbol.upper()]
    )
    
    if updated_holding:
        holding = updated_holding[0]
        return HoldingResponse(
            id=str(holding['id']),
            portfolio_id=str(holding['portfolio_id']),
            symbol=holding['symbol'],
            asset_type=holding['asset_type'],
            shares_held=float(holding['shares_held']),
            average_cost=float(holding['average_cost']),
            total_cost=float(holding['shares_held'] * holding['average_cost']),
            current_price=None,
            market_value=None,
            unrealized_pnl=None,
            unrealized_pnl_pct=None,
            status=holding['status'],
            created_at=holding['created_at'],
            updated_at=holding['updated_at'],
            notes=holding['notes'],
            company_name=holding['company_name'],
            exchange=holding['exchange'],
            sector=holding['sector'],
            industry=holding['industry'],
            stock_currency=holding['stock_currency']
        )

@router.delete("/portfolios/{portfolio_id}/holdings/{symbol}")
async def delete_holding(
    portfolio_id: str,
    symbol: SymPath,
    request: Request,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Delete a holding from a portfolio"""
    if not _owns_book(db, portfolio_id, current_user):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Portfolio not found"
        )
    
    # Check if holding exists
    existing = db.execute_query_positional(
        "SELECT id FROM portfolio_holdings WHERE portfolio_id = $1 AND symbol = $2",
        [portfolio_id, symbol.upper()]
    )
    
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Holding for {symbol.upper()} not found in this portfolio"
        )
    
    # Delete holding
    db.execute_update_positional(
        "DELETE FROM portfolio_holdings WHERE portfolio_id = $1 AND symbol = $2",
        [portfolio_id, symbol.upper()]
    )

    # and the signal-layer mirror — a removed holding must stop being
    # 'in the book' for every engine.
    db.execute_update_positional(
        """
        DELETE FROM portfolio_positions pp
        USING stocks s
        WHERE pp.stock_id = s.id AND s.symbol = $1 AND pp.portfolio_id = $2
        """,
        [symbol.upper(), portfolio_id])
    
    return {"message": f"Holding for {symbol.upper()} deleted successfully"}

@router.get("/stocks/search", response_model=List[Dict[str, Any]])
async def search_stocks(
    query: str,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Search for stocks in the master stocks table"""
    
    stocks = db.execute_query_positional(
        """
        SELECT symbol, company_name, exchange, sector, industry, market_cap
        FROM stocks
        WHERE is_active = TRUE
        AND (symbol ILIKE $1 OR company_name ILIKE $1)
        ORDER BY 
            CASE WHEN symbol ILIKE $1 THEN 1 ELSE 2 END,
            market_cap DESC
        LIMIT 20
        """,
        [f"%{query}%"]
    )
    # provider fallback — a fresh listing (IPO day, new ticker) isn't
    # in the local registry yet, so the dropdown shows nothing and the
    # user can't confirm the entity. Merge FMP /search-name hits so the
    # real company name/exchange is visible before they commit it.
    if len(stocks) < 20:
        try:
            from app.services.optimized_fmp_loader import (
                optimized_fmp_loader)
            seen = {r["symbol"] for r in stocks}
            for h in optimized_fmp_loader.search_symbol(query):
                sym = str(h.get("symbol") or "").upper()
                if not sym or sym in seen:
                    continue
                stocks.append({
                    "symbol": sym,
                    "company_name": h.get("name"),
                    "exchange": (h.get("exchangeShortName")
                                 or h.get("stockExchange")),
                    "sector": None, "industry": None,
                    "market_cap": h.get("marketCap"),
                })
                seen.add(sym)
                if len(stocks) >= 20:
                    break
        except Exception:
            pass  # provider down — local results still serve
    return stocks

@router.get("/stocks/{symbol}", response_model=Dict[str, Any])
async def get_stock_info(
    symbol: SymPath,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Get detailed information about a stock"""
    
    stock = db.execute_query_positional(
        """
        SELECT symbol, company_name, exchange, sector, industry, market_cap,
               country, currency, is_active, has_fundamentals, has_earnings,
               has_market_data, has_indicators, last_fundamentals_update,
               last_earnings_update, last_market_data_update, last_indicators_update
        FROM stocks
        WHERE symbol = $1
        """,
        [symbol.upper()]
    )
    
    if not stock:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Stock {symbol.upper()} not found"
        )
    
    return stock[0]


# -- user universe: what this user tracks (holdings ∪ watchlist) ------
# The single seam every personalized surface reads — the calendar's
# earnings filter, the auto-alert subscription, the digest email.
# Symbols resolve server-side from the caller's auth; never trust
# client-supplied symbol sets for scoping.

@router.get("/universe")
async def user_universe(
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """The caller's tracked symbols — portfolio holdings ∪ watchlist.
    Admin keeps the book universe: their desk spans everything."""
    if current_user.get("role") == "admin":
        rows = db.execute_query(
            "SELECT symbol FROM book_symbols ORDER BY symbol")
        return {"symbols": [r["symbol"] for r in rows],
                "scope": "book"}
    from app.services.user_universe import symbols_for
    syms = sorted(symbols_for(db, current_user["id"]))
    return {"symbols": syms, "scope": "mine"}


class WatchAdd(BaseModel):
    symbol: str = Field(min_length=1, max_length=15)


@router.post("/watchlist")
async def watch_add(
    req: WatchAdd,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Watch a symbol — the manual alert-add path. A watched name
    joins the universe: its calendar events surface and the
    auto-subscription's alerts fire for it."""
    import re
    sym = req.symbol.upper().strip()
    if not re.match(r"^[A-Z0-9.\-^=]{1,15}$", sym):
        raise HTTPException(400, "invalid symbol")
    uid = current_user["id"]

    db.execute_update(
        "INSERT INTO stocks (symbol) VALUES (:s)"
        " ON CONFLICT (symbol) DO NOTHING", {"s": sym})
    wl = db.execute_query(
        "SELECT id FROM watchlists WHERE user_id=:u"
        " AND NOT is_archived ORDER BY is_default DESC,"
        " created_at ASC LIMIT 1", {"u": uid})
    if not wl:
        wl = db.execute_query(
            "INSERT INTO watchlists (user_id, name, is_default)"
            " VALUES (:u, 'My watchlist', true) RETURNING id",
            {"u": uid})
    sid = db.execute_query(
        "SELECT id FROM stocks WHERE symbol=:s", {"s": sym})
    db.execute_update(
        "INSERT INTO watchlist_stocks (watchlist_id, stock_id)"
        " SELECT :w, :s WHERE NOT EXISTS ("
        "   SELECT 1 FROM watchlist_stocks"
        "   WHERE watchlist_id=:w AND stock_id=:s)",
        {"w": wl[0]["id"], "s": sid[0]["id"]})
    return {"watching": sym}


@router.delete("/watchlist/{symbol}")
async def watch_remove(
    symbol: SymPath,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Unwatch — leaves the universe (and its alerts)."""
    uid = current_user["id"]
    n = db.execute_update(
        "DELETE FROM watchlist_stocks ws USING watchlists w, stocks s"
        " WHERE ws.watchlist_id = w.id AND ws.stock_id = s.id"
        "   AND w.user_id = :u AND s.symbol = :s",
        {"u": uid, "s": symbol.upper()})
    return {"unwatched": symbol.upper(), "removed": bool(n)}


class PrefsPatch(BaseModel):
    digest: Optional[bool] = None
    alerts: Optional[bool] = None


@router.get("/notification-prefs")
async def get_notification_prefs(
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """The caller's notification switches — role ceiling applied on
    the worker side so the UI can render honest state."""
    from app.services.user_universe import (
        DEFAULT_PREFS, ROLE_NOTIFICATIONS, notification_enabled)
    row = db.execute_query(
        "SELECT notification_prefs FROM users WHERE id=:u",
        {"u": current_user["id"]})
    prefs = (row[0].get("notification_prefs") if row else None) \
        or DEFAULT_PREFS
    role = current_user.get("role", "basic")
    return {
        "prefs": prefs,
        "role_ceiling": ROLE_NOTIFICATIONS.get(role, {}),
        "effective": {k: notification_enabled(db, prefs, role, k)
                      for k in DEFAULT_PREFS},
    }


@router.patch("/notification-prefs")
async def patch_notification_prefs(
    req: PrefsPatch,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db)
):
    """Toggle the caller's notification classes."""
    import json
    from app.services.user_universe import DEFAULT_PREFS
    row = db.execute_query(
        "SELECT notification_prefs FROM users WHERE id=:u",
        {"u": current_user["id"]})
    prefs = dict(DEFAULT_PREFS)
    prefs.update((row[0].get("notification_prefs") or {})
                 if row else {})
    for k in ("digest", "alerts"):
        v = getattr(req, k)
        if v is not None:
            prefs[k] = v
    db.execute_update(
        "UPDATE users SET notification_prefs = CAST(:p AS jsonb)"
        " WHERE id=:u",
        {"p": json.dumps(prefs), "u": current_user["id"]})
    return {"prefs": prefs}
