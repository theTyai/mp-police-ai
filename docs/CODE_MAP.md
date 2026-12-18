# Code map: where things are, and where to look when something breaks

One page. For the full design, read `PROJECT_GUIDE.md`.

## 1. Read the error first

Every failure prints the same shape in the API window:

```
[chat] FAILED while understanding the question
       AttributeError: module 'backend.retrieval.query_router' has no attribute 'understand'
       at  backend/ai/answer.py:23 in route
       via backend/chat/stream.py:88 in _answer
```

| Line | Tells you |
|---|---|
| `[chat]` | the area: `chat`, `api`, `startup`, `audit` (ingestion prints `! file: error (at file:line)`) |
| `while ...` | the step that failed (table in section 2) |
| second line | the Python error and its message |
| `at` | **open this file at this line first**: the innermost place in our own code |
| `via` | who called it, outermost last |

The officer only sees "Something went wrong while understanding the question. Please try again."

## 2. The journey of a question, step by step

The step names below are the exact words printed after `while`.

| Step | File | What happens |
|---|---|---|
| loading the conversation | `backend/chat/stream.py` `_load_conversation` | opens/creates the chat, saves the question, reads the last 12 messages |
| understanding the question | `backend/ai/answer.py` `route` → `backend/retrieval/query_router.py` `understand` | language, filters, intent (chat / list / count / qa / draft), follow-ups |
| | `backend/retrieval/filters.py` | district, offence, status, FIR, vehicle, person, police station, amount |
| | `backend/retrieval/periods.py` | "last 2 mahine", "is saal", date ranges |
| | `backend/retrieval/records.py` | list / count: exact SQL over `case_records` (no AI) |
| writing the records answer | `backend/ai/structured.py` | the table and totals for list / count |
| searching the documents | `backend/ai/answer.py` `find_passages` → `backend/retrieval/hybrid_search.py` | exact + keyword + vector search, only in the officer's scope |
| waiting for the model to start answering | `common/llm.py` `chat_stream` | Ollama loads Qwen (if needed) and reads the prompt built in `backend/ai/prompts.py` |
| writing the answer with the local model | `common/llm.py` `chat_stream` | the words stream to the officer |
| checking citations and saving the answer | `backend/ai/validator.py`, `backend/chat/stream.py` `_save_answer` | removes bad citations, warns on unsupported numbers / names, saves |

`/api/ask` (`backend/ai/answer.py` `ask`) runs the same steps without streaming.

After every answer one line shows where the time went (seconds per step):

```
[chat] 9.4 s: loading the conversation 0.3 | understanding the question 0.6 | searching the documents 1.1 | waiting for the model to start answering 2.9 | writing the answer with the local model 4.2 | checking citations and saving the answer 0.3
```

A big "waiting for the model to start answering" means the model was being loaded into the GPU or the prompt is
too long; big "loading" / "understanding" / "saving" times mean the database is slow (Neon is far away).

## 3. Symptom → where to look

| What you see | Look at |
|---|---|
| "Something went wrong while ..." | the console report (section 1), then the file on its `at` line |
| `[startup] FAILED while routing a sample question` | `backend/retrieval/query_router.py` is broken: chat will fail until it is fixed |
| "Cannot reach the database" at startup | `.env` and the internet connection; `scripts\0_check_prereqs.bat` |
| "Local model error" | Ollama is not running or the model is missing (`ollama ps`) |
| A table when you expected an explanation (or the reverse) | intent: `query_router.py` `detect_intent`; add the question to `tests/test_query_router.py` |
| A count that ignores part of the question | `filters.py` `extract_filters`; the ignored words are shown under the answer |
| The right document is not in "All sources" | search: `hybrid_search.py`, or the file was never ingested (`preprocessing/`) |
| The right document is there but the answer is wrong | the model or the prompt: `prompts.py`, `common/llm.py` |
| A file failed during ingestion | the `! file: error (at ...)` line; extraction is `preprocessing/extractors.py` |

## 4. Folders

```
backend/api/         HTTP routes only: check the user, call one function, log to audit
backend/ai/          answer.py (which path), structured.py, prompts.py, validator.py
backend/retrieval/   query_router.py, filters.py, periods.py, language.py, hybrid_search.py, records.py
backend/chat/        stream.py (the steps above), store.py (conversations)
common/              config (.env), db, llm (Ollama), storage, errors (the report format)
preprocessing/       ingestion: extractors -> chunking -> embeddings -> database
database/            SQL schemas, setup and upgrade
tests/               unit tests, no database or model needed
```

## 5. House rules (DRY, KISS, YAGNI)

- **Run `scripts\run_tests.bat` before every commit.** `tests/test_wiring.py` fails if any file calls a function
  that no longer exists, which is exactly how the `understand` crash happened (an old copy of
  `query_router.py` was committed over the new one).
- One job per file. If a file passes about 400 lines, split it by job (as `filters.py` and `periods.py` were).
- One place for each thing: errors go through `common/errors.py`; the answer steps live in `backend/ai/answer.py`
  and both `/api/chat/stream` and `/api/ask` use them.
- Plain functions and plain rules. Add a class, a setting or a layer only when a real question needs it.
- When you fix a wrong answer, add that question to a test first, so it cannot come back.
