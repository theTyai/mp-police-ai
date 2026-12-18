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


HIDDEN = ("This saved answer is hidden because it used records you can no longer access. "
          "Ask the question again to search the records you can see now.")


def redact_lost_access(conn, user: CurrentUser, rows: list[dict]) -> list[dict]:
    """Saved answers contain text from documents. If the officer has since lost access to any of those documents
    or departments (transfer, changed permissions), the saved copy must disappear as well."""
    ids = {x["doc_id"] for r in rows for key in ("citations", "evidence") for x in (r.get(key) or [])
           if isinstance(x, dict) and x.get("doc_id")}
    visible = {d["doc_id"] for d in conn.execute("SELECT doc_id FROM documents WHERE doc_id = ANY(%s)",
                                                 (sorted(ids),)).fetchall()} if ids else set()
    scope, lost = set(user.departments), False
    out = []
    for r in rows:
        used = {x["doc_id"] for key in ("citations", "evidence") for x in (r.get(key) or [])
                if isinstance(x, dict) and x.get("doc_id")}
        stats = r.get("stats") if isinstance(r.get("stats"), dict) else {}
        if r.get("role", "assistant") == "assistant":
            # an answer also repeats what earlier answers in the same chat said
            gone = not used <= visible or not set(stats.get("scope") or []) <= scope
            lost = lost or gone
            if lost and (gone or used):
                r = {**r, "content": HIDDEN, "citations": [], "evidence": [], "warnings": [], "stats": {}}
        out.append(r)
    return out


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
        rows = conn.execute(
            "SELECT msg_id, role, content, language, citations, evidence, warnings, stats, feedback, created_at "
            "FROM messages WHERE conv_id = %s ORDER BY msg_id", (cid,)).fetchall()
        return redact_lost_access(conn, user, rows)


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
            "SELECT m.msg_id, m.content, m.language, m.citations, m.evidence, m.warnings, m.stats, m.conv_id, "
            "(SELECT q.content FROM messages q WHERE q.conv_id = m.conv_id AND q.msg_id < m.msg_id "
            " AND q.role = 'user' ORDER BY q.msg_id DESC LIMIT 1) AS question "
            "FROM messages m WHERE m.msg_id = %s AND m.role = 'assistant'", (msg_id,)).fetchone()
        return redact_lost_access(conn, user, [row])[0] if row else None
