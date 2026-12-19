"""Streamed chat answers (Server-Sent Events): meta -> sources -> token... -> done (or error).

Steps, in order (the step name is printed with any error):
  loading the conversation -> understanding the question -> writing the records answer  (list / count)
                                                         -> searching the documents -> generating the answer  (qa)
  -> checking citations and saving the answer

Database connections are short: one to load/save, none while the model is generating.
"""
import json
import time

from common import errors, llm
from common.db import user_conn

from backend import audit
from backend.ai import answer, validator
from backend.retrieval import query_router
from backend.security import CurrentUser

from .store import _uuid, redact_lost_access

TITLE_LEN = 60


def sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _load_conversation(user: CurrentUser, cid: str | None, message: str, regenerate: bool):
    """Create or open the conversation, store the user message, return (cid, title, history, message, user_msg_id)."""
    with user_conn(user.user_id) as conn:
        if cid:
            row = conn.execute("SELECT conv_id, title FROM conversations WHERE conv_id = %s", (cid,)).fetchone()
            if not row:
                return None
            title = row["title"]
        else:
            title = message[:TITLE_LEN] + ("..." if len(message) > TITLE_LEN else "")
            cid = str(conn.execute("INSERT INTO conversations (user_id, title) VALUES (%s, %s) RETURNING conv_id",
                                   (user.user_id, title)).fetchone()["conv_id"])
        rows = conn.execute("SELECT msg_id, role, content, stats, citations, evidence FROM messages WHERE conv_id = %s "
                            "ORDER BY msg_id DESC LIMIT 12", (cid,)).fetchall()[::-1]
        rows = redact_lost_access(conn, user, rows)      # nothing the officer may no longer see reaches the model
        # assistant messages remember the filters they used, so follow-up questions can build on them
        history = [{"msg_id": r["msg_id"], "role": r["role"], "content": r["content"],
                    "filters": (r["stats"] or {}).get("filters") if isinstance(r["stats"], dict) else None}
                   for r in rows]
        user_msg_id = None
        if regenerate:
            if history and history[-1]["role"] == "assistant":
                conn.execute("DELETE FROM messages WHERE msg_id = %s", (history[-1]["msg_id"],))
                history = history[:-1]
            if history and history[-1]["role"] == "user":
                message = history[-1]["content"]
                history = history[:-1]
        else:
            user_msg_id = conn.execute(
                "INSERT INTO messages (conv_id, user_id, role, content, language) VALUES (%s,%s,'user',%s,%s) "
                "RETURNING msg_id",
                (cid, user.user_id, message, query_router.detect_language(message))).fetchone()["msg_id"]
        conn.execute("UPDATE conversations SET updated_at = now() WHERE conv_id = %s", (cid,))
    return cid, title, history, message, user_msg_id


class Steps:
    """The step being worked on, and how long each step took (printed after every answer:
    "[chat] 9.4 s: loading the conversation 0.3 | understanding the question 0.6 | ...")."""

    def __init__(self):
        self.name, self.seconds, self._t = "starting", {}, time.perf_counter()

    def start(self, name: str):
        now = time.perf_counter()
        self.seconds[self.name] = self.seconds.get(self.name, 0) + now - self._t
        self.name, self._t = name, now

    def summary(self) -> str:
        self.start("done")
        parts = [f"{n} {s:.1f}" for n, s in self.seconds.items() if n != "starting" and s >= 0.05]
        return f"{sum(self.seconds.values()):.1f} s: " + " | ".join(parts)


def stream_answer(user: CurrentUser, conv_id: str | None, message: str, regenerate: bool = False):
    """Yield the answer as SSE events. If any step fails, the console gets the full report (common.errors) and
    the officer gets one short message naming the step, never internals."""
    steps = Steps()
    try:
        yield from _answer(user, conv_id, message, regenerate, steps)
    except Exception as exc:
        errors.report("chat", exc, steps.name)
        yield sse("error", {"message": f"Something went wrong while {steps.name}. Please try again."})
    finally:
        print(f"[chat] {steps.summary()}", flush=True)


def _answer(user: CurrentUser, conv_id: str | None, message: str, regenerate: bool, steps: Steps):
    t0 = time.perf_counter()
    steps.start("loading the conversation")
    loaded = _load_conversation(user, _uuid(conv_id), message.strip(), regenerate)
    if loaded is None:
        yield sse("error", {"message": "Conversation not found."})
        return
    cid, title, history, message, user_msg_id = loaded

    # 1. route the question (with the conversation for follow-ups): list / count -> exact records; qa -> documents
    steps.start("understanding the question")
    plan = answer.route(user, message, history)
    lang, intent = plan["language"], plan["intent"]
    yield sse("meta", {"conversation_id": cid, "title": title, "language": lang, "intent": intent,
                       "user_msg_id": user_msg_id})

    hits, records_info, llm_stats, warnings = [], answer.records_summary(plan), None, []
    text, finished, citations = "", False, []
    try:
        if intent == "chat":
            text = answer.chat_answer(message, lang)
            yield sse("token", {"t": text})
        elif plan["records"] is not None:
            # 2a. exact answer from SQL over all matching case records
            steps.start("writing the records answer")
            yield sse("sources", {"evidence": [], "records": records_info,
                                  "search_seconds": round(time.perf_counter() - t0, 2)})
            text, citations, warnings = answer.structured_answer(plan)
            yield sse("token", {"t": text})
        else:
            # 2b. permission-filtered hybrid document search, then the local LLM
            steps.start("searching the documents")
            yield sse("status", {"text": "Searching your documents"})
            messages, hits = answer.find_passages(user, message, history, lang, intent)
            yield sse("sources", {"evidence": validator.evidence_list(hits), "records": None,
                                  "search_seconds": round(time.perf_counter() - t0, 2)})
            if not hits:
                text = answer.prompts.NOT_FOUND[lang]
                warnings = ["No permitted document matched the question; the model was not called."]
                yield sse("token", {"t": text})
            else:
                steps.start("waiting for the model to start answering")  # loading + reading the prompt
                for kind, value in llm.chat_stream(messages):
                    if kind == "token":
                        if not text:
                            steps.start("writing the answer with the local model")
                        text += value
                        yield sse("token", {"t": value})
                    elif kind == "queued":
                        yield sse("status", {"text": "Waiting for the model: another question is being answered"})
                    else:
                        llm_stats = value
                warnings += llm.output_warnings(llm_stats)
        finished = True
    except llm.OllamaError as exc:
        errors.report("chat", exc, steps.name)
        yield sse("error", {"message": f"Local model error: {exc}"})
        warnings.append(f"Model error: {exc}")
    finally:
        # 3. validate citations and save (also when the officer pressed Stop)
        steps.start("checking citations and saving the answer")
        if not finished and text:
            warnings.append("Generation was stopped before the answer was complete.")
        if plan["records"] is not None or intent == "chat":
            cleaned, citations, more = text, (citations if finished else []), []
        else:
            cleaned, citations, more = (validator.validate(text, hits, question=message) if text
                                        else ("", [], []))
        warnings += more
        timing = {"total_seconds": round(time.perf_counter() - t0, 2)}
        msg_id = None
        if cleaned:
            msg_id = _save_answer(user, cid, cleaned, lang, citations, hits, warnings, {
                "llm": llm_stats, "timing": timing, "intent": intent, "records": records_info,
                "filters": plan["filters"].to_dict(), "followup": plan["followup"], "scope": user.departments})
        audit.log(user.user_id, user.username, "chat", {
            "conversation_id": cid, "question": message[:500], "language": lang, "intent": intent, "scope": user.departments,
            "regenerate": regenerate, "evidence_doc_ids": sorted({h["doc_id"] for h in hits}),
            "records_total": records_info["total"] if records_info else None,
            "filters": records_info["filters_text"] if records_info else None,
            "cited_doc_ids": sorted({c["doc_id"] for c in citations if c.get("doc_id")}), "warnings": warnings,
            "completed": finished})
    if finished:
        yield sse("done", {"msg_id": msg_id, "answer": cleaned, "citations": citations, "warnings": warnings,
                           "llm": llm_stats, "timing": timing, "language": lang, "intent": intent,
                           "records": records_info, "conversation_id": cid})


def _save_answer(user: CurrentUser, cid: str, text: str, lang: str, citations: list, hits: list, warnings: list,
                 stats: dict) -> int:
    with user_conn(user.user_id) as conn:
        return conn.execute(
            "INSERT INTO messages (conv_id, user_id, role, content, language, citations, evidence, "
            "warnings, stats) VALUES (%s,%s,'assistant',%s,%s,%s,%s,%s,%s) RETURNING msg_id",
            (cid, user.user_id, text, lang, json.dumps(citations, ensure_ascii=False),
             json.dumps(validator.evidence_list(hits), ensure_ascii=False),
             json.dumps(warnings, ensure_ascii=False),
             json.dumps(stats, ensure_ascii=False, default=str))).fetchone()["msg_id"]
