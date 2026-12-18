"""Audit logging. Every search, answer, file access, export and login is recorded."""
import json

from fastapi import HTTPException

from common import errors
from common.db import user_conn


def log(user_id: int | None, username: str | None, action: str, detail: dict | None = None,
        required: bool = False) -> None:
    """Write one audit record. required=True is for data leaving the system (downloads, exports): if it cannot be
    recorded, it does not happen."""
    try:
        with user_conn(user_id) as conn:
            conn.execute(
                "INSERT INTO audit_log (user_id, username, action, detail) VALUES (%s, %s, %s, %s)",
                (user_id, username, action, json.dumps(detail or {}, ensure_ascii=False, default=str)),
            )
    except Exception as exc:
        errors.report("audit", exc, f"writing the '{action}' audit record")
        if required:
            raise HTTPException(status_code=503, detail="The audit log is not available, so this was not allowed. "
                                                        "Please try again in a minute.")


# What an administrator may read: that something happened, never what was asked or found.
_ADMIN_KEYS = {"doc_id", "msg_id", "conversation_id", "report_id", "intent", "language", "mode", "name", "explain",
               "rows", "total", "records_total", "regenerate", "completed", "rating"}
# Names of files and sources may belong to another officer's private documents.
_SOURCE_KEYS = {"cited", "filename"}


def visible_detail(role: str, own: bool, detail: dict | None) -> dict:
    detail = detail or {}
    if own:
        return detail
    if role == "principal":
        return {k: v for k, v in detail.items() if k not in _SOURCE_KEYS}
    return {k: v for k, v in detail.items() if k in _ADMIN_KEYS}
