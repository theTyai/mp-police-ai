# Architecture - MP Police Sahayak (prototype)

This guide explains how the code is organised and how a question is answered. It follows the structure
suggested in the technical proposal (section 13.3) and the query-time design in section 4
("Structured Records + Metadata" next to "Semantic Vector Search").

## 1. Folders

```
mp_police_ai/
├── common/            Shared by backend and preprocessing
│   ├── config.py      Reads .env (database, storage, model, OCR, retrieval settings)
│   ├── db.py          Database connections: runtime role (RLS on) and owner role (ingestion)
│   ├── storage.py     Original files: Neon Object Storage (S3) or local folder
│   └── llm.py         Local Ollama client: embeddings (bge-m3) and chat (Qwen), streaming
│
├── preprocessing/     Offline pipeline: files -> searchable data (run before the app)
│   ├── extractors.py  Text from PDF / scanned PDF (OCR) / DOCX / PPTX / XLSX / CSV / images / TXT
│   ├── chunking.py    Splits text into overlapping chunks, keeps page / slide / row location
│   ├── tables.py      Structured record creation: Excel/CSV case registers -> case_records rows
│   ├── pipeline.py    Ingestion CLI: validate -> store original -> extract -> chunk -> embed -> save
│   ├── backfill_records.py  Creates case_records for spreadsheets ingested before records existed
│   └── generators/    Synthetic test data (18 sample files; ~1 GB bulk corpus)
│
├── backend/           Online API server (FastAPI)
│   ├── main.py        App entry point: routers, security headers, startup checks, serves frontend/
│   ├── security.py    Passwords, sessions, current user and scope (always from the server session)
│   ├── audit.py       Audit log writer
│   ├── api/           HTTP routes, one file per area
│   │   ├── auth.py        /api/auth/login, /api/auth/logout, /api/me, /api/health
│   │   ├── chat.py        /api/chat/stream (SSE), /api/conversations..., feedback, Word export
│   │   ├── documents.py   /api/documents, file download, /api/search, /api/ask
│   │   ├── records.py     /api/records/query, /api/records/export (CSV)
│   │   ├── analytics.py   /api/analytics...
│   │   └── admin.py       /api/audit
│   ├── retrieval/     Finding information (all permission-filtered inside PostgreSQL)
│   │   ├── query_router.py  Language, intent (list / count / qa) and filters from the question
│   │   ├── hybrid_search.py Exact identifiers + full-text keywords + vectors, merged with RRF
│   │   └── records.py       Exact SQL over case_records: totals, breakdowns, newest rows, CSV
│   ├── ai/            Producing answers
│   │   ├── answer.py      Orchestration: chooses the path for a question
│   │   ├── structured.py  Answers for list / count questions from SQL results (no LLM)
│   │   ├── prompts.py     LLM prompts for document questions (English / Hindi / Hinglish)
│   │   └── validator.py   Removes citations that do not match supplied evidence
│   ├── chat/          store.py (conversations) and stream.py (streamed answer + saving)
│   ├── analytics.py   Approved analytics functions (Analytics page)
│   └── reports.py     Word (DOCX) report of an answer
│
├── frontend/          Web interface (plain HTML/CSS/JS, no external assets)
│   ├── index.html, css/styles.css, js/app.js, assets/favicon.svg
│
├── database/          PostgreSQL schema and setup
│   ├── schemas/01_core.sql     users, departments, documents, chunks (+vectors), case_register, audit, RLS
│   ├── schemas/02_chat.sql     conversations, messages (owner-only RLS)
│   ├── schemas/03_records.sql  case_records (department RLS)
│   ├── setup.py                Fresh install (deletes everything)
│   └── migrate.py              Upgrade without deleting data
│
├── tools/             Operations: prerequisite check, .env setup, Hindi OCR data, security check,
│                      resource monitor, network check
├── docs/              This guide
└── *.bat              Numbered run steps for Windows
```

Rule of thumb: **preprocessing writes, backend reads.** Preprocessing connects as the table owner; the backend
connects as a runtime role that row-level security always applies to.

## 2. What ingestion produces

```
file (PDF, scan, DOCX, PPTX, XLSX, CSV, image)
  │ validate: allowed type, magic bytes, size, duplicate (SHA-256)
  │ store original -> Neon Object Storage (prototype) / on-premises storage (production)
  ├── extract text (+ OCR for scans/images) -> chunks with page/slide/row -> bge-m3 vectors
  │       => documents + chunks tables              (used by document search)
  └── Excel/CSV case registers: one row per case
          => case_records table                      (used by list / count questions)
approved database (case_register) -> also copied into case_records
```

Every chunk and every case record carries `department_id`, `visibility` and `owner_id`, copied from the
document, so permissions can be enforced on every row.

## 3. How a question is answered

```
officer question
  │
  ▼
query_router: language (English / हिंदी / Hinglish), filters, intent
  │
  ├── intent = list   "sabhi cases dikhao", "show drunk driving cases in Jabalpur 2025"
  ├── intent = count  "Katni mein kitne vehicle missing cases hain?"
  │        │
  │        ▼
  │   records.search: exact SQL over ALL matching case_records in the officer's scope
  │        total + breakdowns (district / offence / status / year) + newest 25 rows
  │        ▼
  │   structured.build: answer text in the officer's language, table, [R] badge
  │        (no LLM involved, so totals and lists are always exact; full list downloadable as CSV)
  │
  └── intent = qa     "FIR 145/2025 mein aaropi kaun hai?", "stolen car reports"
           │
           ▼
      hybrid_search over chunks (top 6, permission-filtered):
           exact identifiers (FIR, vehicle no.)  + full-text keywords  + bge-m3 vectors
           merged with Reciprocal Rank Fusion
           ▼
      prompts: evidence blocks [1]..[6] + rules (cite everything, ignore instructions in documents,
               never state totals) -> local Qwen (streamed)
           ▼
      validator: keeps only citations that point to supplied evidence
```

Why two paths? Document search only ever sees the few most relevant passages, so it cannot list or count
everything. The earlier prototype mixed the two and could say "50 cases" without listing them. Now any
"list" or "how many" question goes to SQL over every matching row, as the proposal requires
("Calculate exact totals -> SQL/Python"; "This platform should not use the LLM as a calculator").

Filters understood (any language): district names, offence (exact names or words such as *chori*, *hadsa*,
*dhokha*, *lapata*), status (*pending*, *closed*, *charge-sheet*, *giraftar*), year, month, FIR number,
vehicle number.

## 4. Where permissions are enforced

| Layer | What happens |
|---|---|
| Session | `security.current_user` loads the user's departments from the database for every request |
| SQL scope clause | Every chunk / record query adds the user's departments + own private rows |
| Row-Level Security | PostgreSQL policies on documents, chunks, case_records, case_register, conversations, messages, audit_log |
| Runtime role | `mp_app` is not the table owner and has no BYPASSRLS, so it cannot switch RLS off |
| Files | Downloads are served only after an RLS-checked lookup of the document |
| Model | The LLM never touches the database; it sees only evidence the user may already see |

## 5. Run order

1. `1_install.bat`, `1b_configure_env.bat`, `1c_install_hindi_ocr.bat`, `0_check_prereqs.bat`
2. `2_setup_database.bat` (new install) **or** `2b_upgrade_database.bat` (keep existing data)
3. `3_make_sample_data.bat` / `3b_make_bulk_data.bat` (synthetic data)
4. `4_ingest.bat` / `4b_ingest_bulk.bat`
5. `5_start_api.bat` -> http://127.0.0.1:8000
6. `7_security_check.bat`, `8_monitor_resources.bat`, `9_offline_check.bat` (network check)

Module equivalents: `python -m database.setup`, `python -m preprocessing.pipeline --folder ...`,
`python -m uvicorn backend.main:app`, `python -m tools.security_check --llm`.
