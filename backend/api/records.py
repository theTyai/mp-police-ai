"""Structured case records: exact query and full CSV export (scope-limited by RLS)."""
from datetime import datetime

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend import audit
from backend.ai import answer
from backend.retrieval import records
from backend.retrieval.query_router import Filters
from backend.security import CurrentUser, current_user, require_content_reader

router = APIRouter(prefix="/api/records", tags=["records"])


class QueryIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class ExportIn(BaseModel):
    filters: dict = Field(default_factory=dict)


@router.post("/query")
def query(body: QueryIn, user: CurrentUser = Depends(current_user)):
    """How a question is routed, and the exact records result if it is a list/count question."""
    require_content_reader(user)
    plan = answer.route(user, body.question)
    result = plan["records"] or records.search(user, plan["filters"])
    result.setdefault("relaxed", None)
    audit.log(user.user_id, user.username, "records_query", {"question": body.question, "total": result["total"]})
    return {"intent": plan["intent"], "language": plan["language"], "filters": plan["filters"].to_dict(),
            "total": result["total"], "breakdown": result["breakdown"], "rows": result["rows"]}


@router.post("/export")
def export(body: ExportIn, user: CurrentUser = Depends(current_user)):
    """All matching rows as CSV. Filters can only narrow the result; scope always comes from the session."""
    require_content_reader(user)
    n, text = records.export_csv(user, Filters.from_dict(body.filters))
    audit.log(user.user_id, user.username, "records_export", {"rows": n, "filters": body.filters}, required=True)
    name = f"case_records_{datetime.now():%Y%m%d_%H%M}.csv"
    return Response(content="﻿" + text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
