"""Password hashing, sessions and the current-user dependency.

Scope (which departments a user can see) is ALWAYS loaded from the database for the
session token. Nothing in a request body can widen it.
"""
import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass, field, replace

from fastapi import Depends, Header, HTTPException

from common import config
from common.db import anon_conn

PBKDF2_ITERATIONS = 200_000
MAX_FAILED = 5
LOCK_SECONDS = 300
MAX_FAILED_ADDRESS = 30                # all usernames together, from one computer
# (username, address) and (None, address) -> times of recent failures. Counting per computer means a stranger
# typing wrong passwords elsewhere cannot lock an officer out.
_failed: dict[tuple, list[float]] = {}
_failed_lock = threading.Lock()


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
    include_private: bool = True      # the officer's own private records (principal); off when they search a subset

    @property
    def can_read_content(self) -> bool:
        return self.role in ("department_user", "principal")

    @property
    def private_owner(self) -> int:
        """Owner id used by the scope SQL for private records; 0 matches nobody."""
        return self.user_id if self.include_private else 0

    def narrowed(self, departments: list[str] | None, include_private: bool = True) -> "CurrentUser":
        """The same officer, searching only some of their permitted departments.
        It can only take departments away, never add one; PostgreSQL RLS still checks every row."""
        if departments is None:
            return self
        keep = [d for d in self.departments if d in set(departments)]
        if not keep and not (include_private and self.role == "principal"):
            raise HTTPException(status_code=400, detail="Choose at least one department you have access to.")
        return replace(self, departments=keep, include_private=include_private and self.include_private)


def _recent(key: tuple, now: float) -> list[float]:
    recent = [t for t in _failed.get(key, []) if now - t < LOCK_SECONDS]
    if recent:
        _failed[key] = recent
    else:
        _failed.pop(key, None)
    return recent


def is_locked(username: str, address: str = "") -> bool:
    now = time.time()
    with _failed_lock:
        return (len(_recent((username.lower(), address), now)) >= MAX_FAILED
                or len(_recent((None, address), now)) >= MAX_FAILED_ADDRESS)


def record_failure(username: str, address: str = "") -> None:
    now = time.time()
    with _failed_lock:
        if len(_failed) > 10_000:             # made-up usernames must not fill the memory
            for key in list(_failed):
                _recent(key, now)
        for key in ((username.lower(), address), (None, address)):
            _failed.setdefault(key, []).append(now)


def clear_failures(username: str, address: str = "") -> None:
    with _failed_lock:
        _failed.pop((username.lower(), address), None)


# checked when the username does not exist, so both cases take equally long and usernames cannot be guessed by timing
_DUMMY_HASH = hash_password(secrets.token_hex(8))


def login(username: str, password: str) -> tuple[str, CurrentUser] | None:
    with anon_conn() as conn:
        row = conn.execute(
            "SELECT user_id, username, full_name, role, password_hash, active "
            "FROM users WHERE username = %s",
            (username,),
        ).fetchone()
        valid = verify_password(password, row["password_hash"] if row else _DUMMY_HASH)
        if not row or not row["active"] or not valid:
            return None
        conn.execute("DELETE FROM sessions WHERE expires_at < now()")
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


def content_reader(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    """Route dependency: the signed-in user, refused (403) if their role cannot read content (system admins
    manage the platform but cannot read it). Use `user: CurrentUser = Depends(content_reader)` on every route
    that returns case or document content."""
    if not user.can_read_content:
        raise HTTPException(status_code=403, detail="Your role cannot read document content")
    return user
