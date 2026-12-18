"""Chat: streamed answers, conversation history, feedback and Word export of an answer."""
import io

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend import audit, reports
from backend.chat import store
from backend.chat.stream import sse, stream_answer
from backend.security import CurrentUser, current_user, require_content_reader

router = APIRouter(prefix="/api", tags=["chat"])


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=64)
    regenerate: bool = False


class RenameIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class FeedbackIn(BaseModel):
    rating: int = Field(ge=-1, le=1)


@router.post("/chat/stream")
def chat_stream(body: ChatIn, user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    print(f"[chat] question from {user.username}{' (regenerate)' if body.regenerate else ''}", flush=True)

    def gen():
        try:
            yield from stream_answer(user, body.conversation_id, body.message, body.regenerate)
        except Exception as exc:  # never leak internals into the stream
            print(f"[chat] error: {type(exc).__name__}: {exc}", flush=True)
            yield sse("error", {"message": "Something went wrong while answering. Please try again."})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/conversations")
def conversations(user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    return {"conversations": store.list_conversations(user)}


@router.get("/conversations/{conv_id}")
def conversation_messages(conv_id: str, user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    msgs = store.get_messages(user, conv_id)
    if msgs is None:
        raise HTTPException(status_code=404, detail="Not found")
    return {"conversation_id": conv_id, "messages": msgs}


@router.patch("/conversations/{conv_id}")
def conversation_rename(conv_id: str, body: RenameIn, user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    if not store.rename(user, conv_id, body.title):
        raise HTTPException(status_code=404, detail="Not found")
    return {"ok": True}


@router.delete("/conversations/{conv_id}")
def conversation_delete(conv_id: str, user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    if not store.delete(user, conv_id):
        raise HTTPException(status_code=404, detail="Not found")
    audit.log(user.user_id, user.username, "conversation_delete", {"conversation_id": conv_id})
    return {"ok": True}


@router.post("/messages/{msg_id}/feedback")
def message_feedback(msg_id: int, body: FeedbackIn, user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    if not store.set_feedback(user, msg_id, body.rating):
        raise HTTPException(status_code=404, detail="Not found")
    audit.log(user.user_id, user.username, "feedback", {"msg_id": msg_id, "rating": body.rating})
    return {"ok": True}


@router.get("/messages/{msg_id}/report")
def message_report(msg_id: int, user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    row = store.get_message(user, msg_id)  # RLS: only the user's own messages
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    item = {"question": row["question"] or "", "answer": row["content"], "citations": row["citations"] or [],
            "warnings": row["warnings"] or [], "llm": (row["stats"] or {}).get("llm")}
    report_id, data = reports.answer_report(user, item)
    audit.log(user.user_id, user.username, "report_export",
              {"report_id": report_id, "msg_id": msg_id,
               "cited_doc_ids": sorted({c["doc_id"] for c in item["citations"] if c.get("doc_id")})}, required=True)
    return StreamingResponse(
        io.BytesIO(data), media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{report_id}.docx"'})
