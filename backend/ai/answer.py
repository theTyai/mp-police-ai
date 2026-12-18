"""Answer orchestration: decide the path for a question and produce the answer.

    question -> query_router (language, intent, filters)
      chat          -> fixed friendly reply (greeting, thanks, "what can you do?")
      list / count  -> records.search (exact SQL over all case records) -> structured.build   (no LLM)
      qa / draft    -> hybrid_search (exact + keyword + vector, permission-filtered) -> LLM -> validator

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
        if intent == "list" and not result["total"] and (filters.person or not filters.record_filters()):
            intent, result = "qa", None      # no such row in the registers: the documents may still mention it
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


def chat_answer(question: str, lang: str) -> str:
    return prompts.CHAT[query_router.chat_kind(question) or "about"][lang]


def qa_messages(question: str, history: list[dict], hits: list[dict], lang: str,
                mode: str = "qa") -> tuple[list[dict], list[dict]]:
    """(messages, passages that fit). The model has a fixed memory and Ollama cuts a longer prompt without any
    error, so the size is checked here: the best passages go in first, older chat turns are dropped first."""
    size = llm.estimate_tokens
    system = prompts.system_prompt(lang, mode)
    room = llm.prompt_budget() - size(system) - size(prompts.user_prompt(question, [], lang))
    past: list[dict] = []
    if query_router.refers_back(question) or mode == "draft":      # a new topic needs no old chat in the prompt
        spent = 0
        for m in reversed(prompts.history_messages(history)):
            spent += size(m["content"])
            if spent > room * 0.3:
                break
            past.insert(0, m)
        while past and past[0]["role"] == "assistant":
            past.pop(0)
        room -= sum(size(m["content"]) for m in past)
    used: list[dict] = []
    for h in hits:
        cost = size(h["content"]) + size(f"{h['filename']} {h['location']}") + 25
        if cost > room:
            if not used:        # always give the model at least part of the best passage
                used.append({**h, "content": h["content"][:max(300, int(len(h["content"]) * room / cost * 0.9))]})
            break
        used.append(h)
        room -= cost
    return [{"role": "system", "content": system}, *past,
            {"role": "user", "content": prompts.user_prompt(question, used, lang)}], used


def find_passages(user: CurrentUser, question: str, history: list[dict], lang: str, intent: str,
                  k: int | None = None) -> tuple[list[dict], list[dict]]:
    """Permission-filtered document search for a qa / draft question.
    Returns (messages for the model, passages that fit); both are empty when nothing matched."""
    hits = hybrid_search.search(user, query_router.retrieval_query(question, history), mode="hybrid", k=k)
    return qa_messages(question, history, hits, lang, intent) if hits else ([], [])


def ask(user: CurrentUser, question: str, k: int | None = None, history: list[dict] | None = None) -> dict:
    """Non-streaming answer (used by /api/ask and the security checks). Same steps as backend.chat.stream."""
    history = history or []
    t0 = time.perf_counter()
    plan = route(user, question, history)
    lang, intent = plan["language"], plan["intent"]

    def reply(answer: str, citations=(), warnings=(), evidence=(), records=None, llm_stats=None, **timing) -> dict:
        timing.setdefault("total_seconds", round(time.perf_counter() - t0, 2))
        return {"question": question, "language": lang, "intent": intent, "answer": answer,
                "citations": list(citations), "warnings": list(warnings), "evidence": list(evidence),
                "records": records, "timing": timing, "llm": llm_stats}

    if intent == "chat":
        return reply(chat_answer(question, lang))
    if plan["records"] is not None:
        text, citations, warnings = structured_answer(plan)
        return reply(text, citations, warnings, records=records_summary(plan))
    messages, hits = find_passages(user, question, history, lang, intent, k=k)
    t_search = round(time.perf_counter() - t0, 2)
    if not hits:
        return reply(prompts.NOT_FOUND[lang],
                     warnings=["No permitted evidence matched the question; the model was not called."],
                     search_seconds=t_search)
    out = llm.chat_messages(messages)
    text, citations, warnings = validator.validate(out["text"], hits, question=question)
    warnings += llm.output_warnings(out["stats"])
    return reply(text, citations, warnings, validator.evidence_list(hits), llm_stats=out["stats"],
                 search_seconds=t_search)
