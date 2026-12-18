"""Documents: list, permission-checked file download, raw hybrid search and a non-streaming answer."""
import io
import mimetypes

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from common import config, llm, storage
from common.db import user_conn

from backend import audit
from backend.ai import answer
from backend.http_files import attachment
from backend.retrieval import hybrid_search
from backend.security import CurrentUser, current_user, require_content_reader

router = APIRouter(prefix="/api", tags=["documents"])


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    mode: str = Field(default="hybrid", pattern="^(hybrid|keyword|vector)$")
    k: int = Field(default=config.TOP_K, ge=1, le=20)


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    k: int = Field(default=config.TOP_K, ge=1, le=12)


@router.get("/documents")
def list_documents(user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    with user_conn(user.user_id) as conn:
        docs = conn.execute(
            "SELECT doc_id, filename, title, department_id, visibility, file_type, page_count, "
            "chunk_count, ingested_at FROM documents ORDER BY department_id, filename").fetchall()
    return {"scope": user.departments, "documents": docs}


@router.get("/documents/{doc_id}/file")
def get_file(doc_id: int, user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    with user_conn(user.user_id) as conn:  # RLS: returns nothing if not permitted
        doc = conn.execute("SELECT filename, storage_path FROM documents WHERE doc_id = %s", (doc_id,)).fetchone()
    if not doc:
        audit.log(user.user_id, user.username, "file_denied_or_missing", {"doc_id": doc_id})
        raise HTTPException(status_code=404, detail="Not found")
    data = storage.read(doc["storage_path"])
    if data is None:
        raise HTTPException(status_code=404, detail="Not found")
    audit.log(user.user_id, user.username, "file_download", {"doc_id": doc_id, "filename": doc["filename"]},
              required=True)
    media = mimetypes.guess_type(doc["filename"])[0] or "application/octet-stream"
    return StreamingResponse(io.BytesIO(data), media_type=media,
                             headers=attachment(doc["filename"]))


@router.post("/search")
def search(body: SearchIn, user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    results = hybrid_search.search(user, body.query, body.mode, body.k)
    audit.log(user.user_id, user.username, "search",
              {"query": body.query, "mode": body.mode, "doc_ids": sorted({r["doc_id"] for r in results})})
    return {"query": body.query, "mode": body.mode, "scope": user.departments, "results": results}


@router.post("/ask")
def ask(body: AskIn, user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    try:
        result = answer.ask(user, body.question, body.k)
    except llm.OllamaError as exc:
        raise HTTPException(status_code=503, detail=f"Local model error: {exc}")
    audit.log(user.user_id, user.username, "ask", {
        "question": body.question, "intent": result["intent"],
        "evidence_doc_ids": sorted({e["doc_id"] for e in result["evidence"]}),
        "records_total": (result.get("records") or {}).get("total"), "warnings": result["warnings"]})
    return result
