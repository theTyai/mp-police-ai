"""Password hashing, sessions and the current-user dependency.

Scope (which departments a user can see) is ALWAYS loaded from the database for the
session token. Nothing in a request body can widen it.
"""
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass, field

from fastapi import Header, HTTPException

from common import config
from common.db import anon_conn

PBKDF2_ITERATIONS = 200_000
MAX_FAILED = 5
LOCK_SECONDS = 300
_failed: dict[str, list[float]] = {}   # username -> timestamps of recent failures


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, expected = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations))
        return hmac.compare_digest(digest.hex(), expected)
    except Exception:
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class CurrentUser:
    user_id: int
    username: str
    full_name: str
    role: str
    departments: list[str] = field(default_factory=list)

    @property
    def can_read_content(self) -> bool:
        return self.role in ("department_user", "principal")


def is_locked(username: str) -> bool:
    now = time.time()
    recent = [t for t in _failed.get(username, []) if now - t < LOCK_SECONDS]
    _failed[username] = recent
    return len(recent) >= MAX_FAILED


def record_failure(username: str) -> None:
    _failed.setdefault(username, []).append(time.time())


def clear_failures(username: str) -> None:
    _failed.pop(username, None)


def login(username: str, password: str) -> tuple[str, CurrentUser] | None:
    with anon_conn() as conn:
        row = conn.execute(
            "SELECT user_id, username, full_name, role, password_hash, active "
            "FROM users WHERE username = %s",
            (username,),
        ).fetchone()
        if not row or not row["active"] or not verify_password(password, row["password_hash"]):
            return None
        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) "
            "VALUES (%s, %s, now() + make_interval(hours => %s))",
            (_token_hash(token), row["user_id"], config.SESSION_HOURS),
        )
    return token, load_user(row["user_id"])


def logout(token: str) -> None:
    with anon_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = %s", (_token_hash(token),))


_USER_SQL = (
    "SELECT u.user_id, u.username, u.full_name, u.role, "
    "COALESCE(array_agg(a.department_id ORDER BY a.department_id) "
    "         FILTER (WHERE a.department_id IS NOT NULL), '{}') AS departments "
    "FROM users u LEFT JOIN user_department_access a ON a.user_id = u.user_id "
)


def _to_user(row) -> CurrentUser:
    return CurrentUser(row["user_id"], row["username"], row["full_name"], row["role"], list(row["departments"]))


def load_user(user_id: int) -> CurrentUser:
    """One query: user + department scope (keeps round trips low with the cloud database)."""
    with anon_conn() as conn:
        row = conn.execute(_USER_SQL + "WHERE u.user_id = %s AND u.active GROUP BY u.user_id",
                           (user_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return _to_user(row)


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = authorization.split(" ", 1)[1].strip()
    if not token or len(token) > 200:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return token


def current_user(authorization: str | None = Header(default=None)) -> CurrentUser:
    """FastAPI dependency used by every protected route: valid, unexpired session + active user."""
    token = _bearer(authorization)
    with anon_conn() as conn:
        row = conn.execute(
            _USER_SQL + "JOIN sessions s ON s.user_id = u.user_id "
            "WHERE s.token_hash = %s AND s.expires_at > now() AND u.active GROUP BY u.user_id",
            (_token_hash(token),),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return _to_user(row)


def current_token(authorization: str | None = Header(default=None)) -> str:
    return _bearer(authorization)


def require_content_reader(user: CurrentUser) -> None:
    """System admins manage the platform but cannot read document content."""
    if not user.can_read_content:
        raise HTTPException(status_code=403, detail="Your role cannot read document content")
