"""Sign-in, sign-out, current user and health."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from common import config, llm
from common.db import anon_conn

from backend import audit, security
from backend.security import CurrentUser, current_token, current_user

router = APIRouter(prefix="/api", tags=["auth"])


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


def department_names() -> dict:
    """All department names (not secret: lets the search picker show which departments exist)."""
    try:
        with anon_conn() as conn:
            return {r["department_id"]: r["name"] for r in conn.execute("SELECT department_id, name FROM departments ORDER BY department_id")}
    except Exception:
        return {}


def user_dict(u: CurrentUser) -> dict:
    return {"user_id": u.user_id, "username": u.username, "full_name": u.full_name,
            "role": u.role, "departments": u.departments, "can_read_content": u.can_read_content,
            "department_names": department_names()}


def _database_ok() -> bool:
    try:
        with anon_conn() as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False


@router.get("/health")
def health():
    """Public: only whether the service is up, nothing about where or on what it runs."""
    return {"database": _database_ok()}


@router.get("/status")
def status(user: CurrentUser = Depends(current_user)):
    return {"database": _database_ok(), "db_mode": config.DB_MODE, "db_location": config.DB_LOCATION,
            "storage_mode": config.STORAGE_MODE, "storage_location": config.STORAGE_LOCATION,
            "ollama": llm.health(), "llm_model": config.LLM_MODEL, "embed_model": config.EMBED_MODEL,
            "llm": llm.status(), "vector_index": config.VECTOR_INDEX}


@router.post("/auth/login")
def login(body: LoginIn, request: Request):
    address = request.client.host if request.client else "unknown"
    if security.is_locked(body.username, address):
        audit.log(None, body.username, "login_locked")
        raise HTTPException(status_code=429, detail="Too many failed attempts. Try again later.")
    result = security.login(body.username, body.password)
    if not result:
        security.record_failure(body.username, address)
        audit.log(None, body.username, "login_failed")
        raise HTTPException(status_code=401, detail="Invalid username or password")
    security.clear_failures(body.username, address)
    token, user = result
    audit.log(user.user_id, user.username, "login")
    return {"token": token, "user": user_dict(user)}


@router.post("/auth/logout")
def logout(token: str = Depends(current_token), user: CurrentUser = Depends(current_user)):
    security.logout(token)
    audit.log(user.user_id, user.username, "logout")
    return {"ok": True}


@router.get("/me")
def me(user: CurrentUser = Depends(current_user)):
    return user_dict(user)
