"""
Authentication and User Management Utilities
JWT-based authentication with role-based access control
"""

from datetime import datetime, timedelta
from typing import Optional, Dict, Any
import json
import jwt
import bcrypt as _bcrypt
from fastapi import HTTPException, status, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import logging
import os

logger = logging.getLogger(__name__)

# JWT Configuration
SECRET_KEY = os.getenv("JWT_SECRET_KEY", "your-secret-key-change-in-production")
ALGORITHM = "HS256"
# session lifetime — must match the frontend mp_token cookie
# (frontend sets maxAge = 7d). A shorter JWT under a longer cookie
# silently expires mid-session: middleware 307s the dead session, a
# mutating /api call follows the redirect onto a page route and the
# user sees a 405 where a 401 belonged.
ACCESS_TOKEN_EXPIRE_MINUTES = int(
    os.getenv("MP_SESSION_MINUTES", str(60 * 24 * 7)))

# bcrypt directly — passlib 1.7.4 breaks on bcrypt>=4 (its version
# probe + 72-byte self-test crash on import); bcrypt is already a dep.

# Auth-provider seam — MP_AUTH_PROVIDER picks which backend's tokens
# verify_token accepts. 'local' = worker-minted JWT (shared secret);
# 'supabase' = GoTrue access token (project JWT secret, claims nested
# in app_metadata/user_metadata). Token MINTING (login/signup/
# recovery endpoints) stays provider-specific; VERIFICATION is the
# single dispatch point every resource endpoint shares.
AUTH_PROVIDER = os.getenv("MP_AUTH_PROVIDER", "local").strip().lower()

# HTTP Bearer for token extraction
security = HTTPBearer()

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Create JWT access token"""
    to_encode = data.copy()
    
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

def create_verify_token(user_id: str, email: str) -> str:
    """24h signed token for the email-ownership check — the 'purpose'
    claim keeps it from being replayed as a session token."""
    return create_access_token(
        data={"sub": str(user_id), "email": email,
              "purpose": "email-verify"},
        expires_delta=timedelta(hours=24))


def create_reset_token(user_id: str, email: str) -> str:
    """1h signed token for password reset. The 'iat' claim makes it
    effectively single-use: reset_password rejects a token issued
    before the account's last write (users.updated_at), so a consumed
    or superseded link is dead."""
    import time
    return create_access_token(
        data={"sub": str(user_id), "email": email,
              "purpose": "password-reset",
              "iat": int(time.time())},
        expires_delta=timedelta(hours=1))


def _supabase_claims(token: str) -> Dict[str, Any]:
    """Verify a Supabase (GoTrue) access token and normalize its
    claims into the local shape — role/username live in metadata, not
    flat claims, so this is the only place that mapping exists."""
    payload = jwt.decode(
        token, os.getenv("SUPABASE_JWT_SECRET", ""),
        algorithms=["HS256"], audience="authenticated")
    app_meta = payload.get("app_metadata") or {}
    user_meta = payload.get("user_metadata") or {}
    return {
        "sub": payload.get("sub"),
        "username": user_meta.get("username"),
        "email": payload.get("email"),
        "role": app_meta.get("role", "basic"),
        "exp": payload.get("exp"),
    }


def verify_token(token: str) -> Dict[str, Any]:
    """Verify JWT token and return payload — provider picked by
    MP_AUTH_PROVIDER; every returned payload speaks the local claim
    shape (sub/role/username/email/exp)."""
    try:
        if AUTH_PROVIDER == "supabase":
            return _supabase_claims(token)
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        # log it — an expired-token burst is session rot in the
        # client, and without this line the watcher sees silence while
        # every authed call 401s
        logger.warning("auth: token expired")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception as e:  # Catch all JWT exceptions
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )

_COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "123456789",
    "1234567890", "qwerty123", "letmein123", "iloveyou", "admin123",
    "welcome1", "changeme", "trustno1", "dragon123", "football1",
}


def password_errors(password: str) -> list[str]:
    """Strength rules for human signup — returns the failed rules as
    messages ([] = acceptable). Composition (upper+lower+digit) +
    length + a small denylist; mirrored by the frontend route."""
    errs: list[str] = []
    if len(password) < 10:
        errs.append("at least 10 characters")
    if not any(c.islower() for c in password):
        errs.append("a lowercase letter")
    if not any(c.isupper() for c in password):
        errs.append("an uppercase letter")
    if not any(c.isdigit() for c in password):
        errs.append("a number")
    if password.lower().strip() in _COMMON_PASSWORDS:
        errs.append("not a commonly-used password")
    return errs


def audit_event(db, event: str, user_id=None, email=None,
                detail=None, request=None) -> None:
    """Journal a sign-in or account action — best-effort, never raises
    (an audit write must not become a second failure mode)."""
    try:
        ip = ua = None
        if request is not None:
            fwd = request.headers.get("x-forwarded-for", "")
            ip = (fwd.split(",")[0].strip() or
                  (request.client.host if request.client else None))
            ua = (request.headers.get("user-agent") or "")[:300]
        db.execute_update(
            """INSERT INTO user_audit_log
                   (user_id, email, event, detail, ip, user_agent)
               VALUES (:u, :e, :v, CAST(:d AS jsonb), :ip, :ua)""",
            {"u": str(user_id) if user_id else None, "e": email,
             "v": event, "d": json.dumps(detail or {}),
             "ip": ip, "ua": ua})
    except Exception as e:
        logger.warning("audit write failed (%s): %r", event, e)


def hash_password(password: str) -> str:
    """bcrypt hash for storage — real accounts must never sit in the
    users table as readable passwords. Truncated at bcrypt's 72-byte
    input limit (standard practice — the digest is still salted)."""
    return _bcrypt.hashpw(password.encode()[:72], _bcrypt.gensalt()).decode()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """bcrypt verify with a legacy-plaintext fallback — rows created
    before hashing landed store the raw password; they still verify so
    existing accounts keep working (rehash on next write)."""
    try:
        if hashed_password and hashed_password.startswith("$2"):
            return _bcrypt.checkpw(
                plain_password.encode()[:72], hashed_password.encode())
        return plain_password == hashed_password
    except Exception:
        return False

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> Dict[str, Any]:
    """Get current user from JWT token"""
    token = credentials.credentials
    payload = verify_token(token)
    
    if payload.get("purpose"):
        # purpose-scoped tokens (email-verify, …) are not sessions
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is not a session token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id: str = payload.get("sub")
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    # In a real application, you would fetch user from database
    # For now, return basic user info from token
    return {
        "id": user_id,  # Keep as string (UUID)
        "username": payload.get("username"),
        "email": payload.get("email"),
        "role": payload.get("role", "basic")
    }

async def get_admin_user(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Get current user and verify admin role"""
    if current_user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return current_user

def create_user_token(user_data: Dict[str, Any]) -> str:
    """Create token for user with user data embedded"""
    token_data = {
        "sub": str(user_data["id"]),
        "username": user_data["username"],
        "role": user_data["role"],
        "email": user_data["email"]
    }
    return create_access_token(token_data)

def get_token_from_header(authorization: str) -> Optional[str]:
    """Extract token from Authorization header"""
    if authorization.startswith("Bearer "):
        return authorization[7:]  # Remove "Bearer " prefix
    return None
