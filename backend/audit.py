"""Audit logging. Every search, answer, file access, export and login is recorded."""
import json

from common.db import user_conn


def log(user_id: int | None, username: str | None, action: str, detail: dict | None = None) -> None:
    try:
        with user_conn(user_id) as conn:
            conn.execute(
                "INSERT INTO audit_log (user_id, username, action, detail) VALUES (%s, %s, %s, %s)",
                (user_id, username, action, json.dumps(detail or {}, ensure_ascii=False, default=str)),
            )
    except Exception as exc:  # auditing must never break the request, but must be visible
        print(f"[audit] FAILED to write audit record: {exc}")
