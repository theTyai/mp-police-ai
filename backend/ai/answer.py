"""Answer orchestration: decide the path for a question and produce the answer.

    question -> query_router (language, intent, filters)
      list / count  -> records.search (exact SQL over all case records) -> structured.build   (no LLM)
      qa            -> hybrid_search (exact + keyword + vector, permission-filtered) -> LLM -> validator

Used by the streaming chat (backend.chat.stream) and the plain /api/ask endpoint.
"""
import time

from common import llm

from backend.retrieval import hybrid_search, query_router, records
from backend.security import CurrentUser

from . import prompts, structured, validator


def route(user: CurrentUser, question: str, history: list[dict] | None = None) -> dict:
    """Language, intent and filters for a question (with follow-up context from the conversation), plus the
    exact records result for list/count questions."""
    understood = query_router.understand(question, history or [], records.vocab(user), records.anchor_date(user))
    lang, intent, filters = understood["language"], understood["intent"], understood["filters"]
    result = None
    if intent in ("list", "count"):
        result = records.search(user, filters, limit=understood["limit"])
        if intent == "list" and not result["total"] and not filters.record_filters():
            intent, result = "qa", None      # nothing structured at all: try the documents instead
        elif result["total"] == 0 and result.get("relaxed"):
            # nothing in the requested period, but there are such cases at other times: show those instead,
            # clearly labelled, and keep the original question's filters for the explanation
            asked = filters
            filters = records.without_time(filters)
            filters.inherited = [g for g in asked.inherited if g != "time"]
            result = records.search(user, filters, limit=understood["limit"])
            result["relaxed_from"] = asked
    return {"language": lang, "intent": intent, "filters": filters, "records": result,
            "followup": understood["followup"]}


def records_summary(plan: dict) -> dict | None:
    """Compact, JSON-safe description of a records result (stored with the message, used by the UI)."""
    r = plan["records"]
    if r is None:
        return None
    return {"total": r["total"], "filters": plan["filters"].to_dict(),
            "filters_text": structured.describe_filters(plan["filters"], "en").strip(" ()") or "all records in scope",
            "breakdown": r["breakdown"], "shown": len(r["rows"]),
            "relaxed_from": structured.describe_filters(r["relaxed_from"], "en").strip(" ()")
            if r.get("relaxed_from") else None}


def structured_answer(plan: dict) -> tuple[str, list[dict], list[str]]:
    text = structured.build(plan["language"], plan["intent"], plan["records"], plan["filters"],
                            asked=plan["records"].get("relaxed_from"))
    return validator.validate(text, [], plan["records"])


def qa_messages(question: str, history: list[dict], hits: list[dict], lang: str) -> list[dict]:
    return [{"role": "system", "content": prompts.system_prompt(lang)}, *prompts.history_messages(history),
            {"role": "user", "content": prompts.user_prompt(question, hits, lang)}]


def ask(user: CurrentUser, question: str, k: int | None = None, history: list[dict] | None = None) -> dict:
    """Non-streaming answer (used by /api/ask and the security checks)."""
    history = history or []
    t0 = time.perf_counter()
    plan = route(user, question, history)
    lang = plan["language"]
    if plan["records"] is not None:
        answer, citations, warnings = structured_answer(plan)
        return {"question": question, "language": lang, "intent": plan["intent"], "answer": answer,
                "citations": citations, "warnings": warnings, "evidence": [], "records": records_summary(plan),
                "timing": {"total_seconds": round(time.perf_counter() - t0, 2)}, "llm": None}
    hits = hybrid_search.search(user, query_router.retrieval_query(question, history), mode="hybrid", k=k)
    t_search = time.perf_counter() - t0
    if not hits:
        return {"question": question, "language": lang, "intent": "qa", "answer": prompts.NOT_FOUND[lang],
                "citations": [], "warnings": ["No permitted evidence matched the question; the model was not called."],
                "evidence": [], "records": None, "timing": {"search_seconds": round(t_search, 2)}, "llm": None}
    out = llm.chat_messages(qa_messages(question, history, hits, lang))
    answer, citations, warnings = validator.validate(out["text"], hits)
    warnings += llm.output_warnings(out["stats"])
    return {"question": question, "language": lang, "intent": "qa", "answer": answer, "citations": citations,
            "warnings": warnings, "evidence": validator.evidence_list(hits), "records": None,
            "timing": {"search_seconds": round(t_search, 2), "total_seconds": round(time.perf_counter() - t0, 2)},
            "llm": out["stats"]}
