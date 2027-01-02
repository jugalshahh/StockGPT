"""
Authentication utilities: password hashing, signed session tokens and FastAPI dependencies.

- Passwords: PBKDF2-HMAC-SHA256 (stdlib, no extra deps). Legacy sha256(salt+password) hashes from the
  old implementation are still accepted and transparently upgraded on the next successful login.
- Tokens: compact HMAC-signed tokens "v1.<payload_b64>.<sig_b64>" carrying user id, token_version and expiry.
  The signing secret comes from SECRET_KEY, or is generated once and stored in the database so tokens
  survive restarts without any manual configuration.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections import deque
from typing import Dict, Optional

from fastapi import Depends, Header, HTTPException
from sqlalchemy import func
from sqlmodel import Session, select

from models import AppSetting, User, engine

PBKDF2_ITERATIONS = 210_000
TOKEN_TTL_SECONDS = 60 * 60 * 24 * 30          # 30 days for registered users
GUEST_TOKEN_TTL_SECONDS = 60 * 60 * 24 * 2     # 2 days for guests

_secret_cache: Optional[bytes] = None


# ---------------------------------------------------------------- passwords

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, user: User) -> bool:
    stored = user.password_hash or ""
    if stored.startswith("pbkdf2_sha256$"):
        try:
            _, iters, salt, digest = stored.split("$", 3)
            dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters))
            return hmac.compare_digest(dk.hex(), digest)
        except Exception:
            return False
    # Legacy format: sha256(salt + password) with a separate salt column
    if user.salt and stored:
        legacy = hashlib.sha256((user.salt + password).encode("utf-8")).hexdigest()
        return hmac.compare_digest(legacy, stored)
    return False


def needs_rehash(user: User) -> bool:
    return not (user.password_hash or "").startswith("pbkdf2_sha256$")


def validate_credentials(username: str, password: str) -> str:
    clean = (username or "").strip()
    if not clean:
        raise HTTPException(status_code=400, detail="Username cannot be empty.")
    if len(clean) < 3 or len(clean) > 32:
        raise HTTPException(status_code=400, detail="Username must be 3-32 characters long.")
    if not all(ch.isalnum() or ch in "_.-" for ch in clean):
        raise HTTPException(status_code=400, detail="Username can only contain letters, numbers, '_', '.' and '-'.")
    if clean.lower().startswith("guest_"):
        raise HTTPException(status_code=400, detail="Usernames starting with 'guest_' are reserved.")
    if len(password or "") < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters long.")
    return clean


def find_user_by_username(session: Session, username: str) -> Optional[User]:
    """Case-insensitive lookup so 'Jugal' and 'jugal' are the same account."""
    clean = (username or "").strip().lower()
    if not clean:
        return None
    return session.exec(select(User).where(func.lower(User.username) == clean)).first()


# ---------------------------------------------------------------- tokens

def _get_secret() -> bytes:
    global _secret_cache
    if _secret_cache:
        return _secret_cache
    env_secret = os.environ.get("SECRET_KEY")
    if env_secret:
        _secret_cache = env_secret.encode("utf-8")
        return _secret_cache
    with Session(engine) as session:
        row = session.get(AppSetting, "token_secret")
        if not row:
            row = AppSetting(key="token_secret", value=secrets.token_hex(32))
            session.add(row)
            try:
                session.commit()
            except Exception:
                session.rollback()  # another worker created it first
                row = session.get(AppSetting, "token_secret")
        _secret_cache = row.value.encode("utf-8")
    return _secret_cache


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def create_token(user: User) -> str:
    ttl = GUEST_TOKEN_TTL_SECONDS if user.is_guest else TOKEN_TTL_SECONDS
    payload = {"uid": user.id, "tv": user.token_version or 0, "exp": int(time.time()) + ttl}
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _b64e(hmac.new(_get_secret(), body.encode("ascii"), hashlib.sha256).digest())
    return f"v1.{body}.{sig}"


def decode_token(token: str) -> Optional[dict]:
    try:
        version, body, sig = token.split(".")
        if version != "v1":
            return None
        expected = _b64e(hmac.new(_get_secret(), body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(expected, sig):
            return None
        payload = json.loads(_b64d(body))
        if int(payload.get("exp", 0)) < time.time():
            return None
        return payload
    except Exception:
        return None


def user_payload(user: User, token: Optional[str] = None) -> dict:
    data = {
        "id": user.id,
        "username": user.username,
        "balance": user.balance,
        "is_guest": bool(user.is_guest),
        "created_at": user.created_at,
    }
    if token:
        data["token"] = token
    return data


# ---------------------------------------------------------------- dependencies

def client_ip(request) -> str:
    """Best-effort client IP behind the hosting proxy (first X-Forwarded-For hop, else the socket peer)."""
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    return fwd or (request.client.host if request.client else "?")


class RateLimiter:
    """In-memory sliding-window limiter: allow(key) turns False once `limit` hits fell within `window` seconds."""

    def __init__(self, limit: int, window: float, max_keys: int = 50_000):
        self.limit, self.window, self.max_keys = limit, window, max_keys
        self._hits: Dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            q = self._hits.get(key)
            if q is None:
                if len(self._hits) >= self.max_keys:   # keep memory bounded
                    self._hits.clear()
                q = self._hits[key] = deque()
            while q and q[0] <= now - self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True


def get_session():
    with Session(engine, expire_on_commit=False) as session:
        yield session


def _token_payload(authorization: Optional[str]) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Please log in to continue.")
    payload = decode_token(authorization.split(" ", 1)[1].strip())
    if not payload:
        raise HTTPException(status_code=401, detail="Your session has expired. Please log in again.")
    return payload


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    session: Session = Depends(get_session),
) -> User:
    payload = _token_payload(authorization)
    user = session.get(User, int(payload["uid"]))
    if not user or (user.token_version or 0) != int(payload.get("tv", 0)):
        raise HTTPException(status_code=401, detail="Your session is no longer valid. Please log in again.")
    return user


def get_current_user_id(authorization: Optional[str] = Header(default=None)) -> int:
    """Same check as get_current_user, for endpoints the browser polls (notifications, alerts): the account's
    token version is answered from memory until the users table changes, so a tab left open doesn't keep the
    database awake. Logging out everywhere / changing the password bumps token_version, which is a write, so it
    takes effect on the very next request."""
    import db_activity
    payload = _token_payload(authorization)
    uid = int(payload["uid"])

    def load():
        with Session(engine) as s:
            u = s.get(User, uid)
            return None if u is None else int(u.token_version or 0)

    current = db_activity.cached(("user_token_version", uid), [User], load)
    if current is None or current != int(payload.get("tv", 0)):
        raise HTTPException(status_code=401, detail="Your session is no longer valid. Please log in again.")
    return uid
