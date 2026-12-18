"""Audit log (principal and admin only; RLS also restricts audit rows)."""
from fastapi import APIRouter, Depends, HTTPException

from common.db import user_conn

from backend.audit import visible_detail
from backend.security import CurrentUser, current_user

router = APIRouter(prefix="/api", tags=["admin"])


@router.get("/audit")
def audit_log(limit: int = 100, user: CurrentUser = Depends(current_user)):
    if user.role not in ("admin", "principal"):
        raise HTTPException(status_code=403, detail="Forbidden")
    with user_conn(user.user_id) as conn:
        rows = conn.execute(
            "SELECT audit_id, ts, user_id, username, action, detail FROM audit_log ORDER BY audit_id DESC LIMIT %s",
            (max(1, min(limit, 500)),)).fetchall()
    for r in rows:
        own = r.pop("user_id") == user.user_id
        r["detail"] = visible_detail(user.role, own, r["detail"])
    return {"rows": rows}
