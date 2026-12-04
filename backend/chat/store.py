"""Conversation storage: list, open, rename, delete chats and rate answers.

Row-Level Security on conversations/messages means every query only ever sees the current user's own rows.
"""
import uuid

from common.db import user_conn

from backend.security import CurrentUser


def _uuid(value: str | None) -> str | None:
    try:
        return str(uuid.UUID(str(value))) if value else None
    except ValueError:
        return None


# ---------------------------------------------------------------- conversations
def list_conversations(user: CurrentUser, limit: int = 100) -> list[dict]:
    with user_conn(user.user_id) as conn:
        return conn.execute(
            "SELECT conv_id, title, created_at, updated_at FROM conversations "
            "ORDER BY updated_at DESC LIMIT %s", (limit,)).fetchall()


def get_messages(user: CurrentUser, conv_id: str) -> list[dict] | None:
    cid = _uuid(conv_id)
    if not cid:
        return None
    with user_conn(user.user_id) as conn:
        if not conn.execute("SELECT 1 FROM conversations WHERE conv_id = %s", (cid,)).fetchone():
            return None
        return conn.execute(
            "SELECT msg_id, role, content, language, citations, evidence, warnings, stats, feedback, created_at "
            "FROM messages WHERE conv_id = %s ORDER BY msg_id", (cid,)).fetchall()


def rename(user: CurrentUser, conv_id: str, title: str) -> bool:
    cid = _uuid(conv_id)
    if not cid:
        return False
    with user_conn(user.user_id) as conn:
        r = conn.execute("UPDATE conversations SET title = %s WHERE conv_id = %s RETURNING conv_id",
                         (title.strip()[:120] or "New chat", cid)).fetchone()
    return bool(r)


def delete(user: CurrentUser, conv_id: str) -> bool:
    cid = _uuid(conv_id)
    if not cid:
        return False
    with user_conn(user.user_id) as conn:
        r = conn.execute("DELETE FROM conversations WHERE conv_id = %s RETURNING conv_id", (cid,)).fetchone()
    return bool(r)


def set_feedback(user: CurrentUser, msg_id: int, rating: int) -> bool:
    with user_conn(user.user_id) as conn:
        r = conn.execute("UPDATE messages SET feedback = %s WHERE msg_id = %s AND role = 'assistant' "
                         "RETURNING msg_id", (rating if rating in (-1, 1) else None, msg_id)).fetchone()
    return bool(r)


def get_message(user: CurrentUser, msg_id: int) -> dict | None:
    with user_conn(user.user_id) as conn:
        row = conn.execute(
            "SELECT m.msg_id, m.content, m.language, m.citations, m.warnings, m.stats, m.conv_id, "
            "(SELECT q.content FROM messages q WHERE q.conv_id = m.conv_id AND q.msg_id < m.msg_id "
            " AND q.role = 'user' ORDER BY q.msg_id DESC LIMIT 1) AS question "
            "FROM messages m WHERE m.msg_id = %s AND m.role = 'assistant'", (msg_id,)).fetchone()
    return row
