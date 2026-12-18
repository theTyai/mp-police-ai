# MP Police Sahayak — Private AI Prototype

A single-laptop proof that the proposed MP Police Private AI platform works. Officers ask questions in
**English, हिंदी or Hinglish** and get answers from documents and case records they are **allowed** to see,
with sources they can check:

- **Exact lists and counts** ("Ujjain ke fake KYC call ki details bhejo jo pichhle 2 mahine mein aaye",
  "Katni mein kitne vehicle missing cases?") come straight from the database, so every number is exact
  and the full list can be downloaded as CSV.
- **Questions about specific cases or documents** ("FIR 145/2025 mein aaropi kaun hai?") are answered by a
  local AI model (Qwen) from the best-matching passages, with numbered citations.
- **Permissions are enforced inside the database** (PostgreSQL Row-Level Security), never by the AI prompt.

> New to AI, RAG or this codebase? Read **[docs/PROJECT_GUIDE.md](docs/PROJECT_GUIDE.md)**: it explains every
> idea from scratch (LLMs, embeddings, vector search, RAG, Row-Level Security), how each part of this code works,
> why each decision was made, and a dated work log. It is updated as the project grows.

## Hosting statement (say this in the demo)

> **The database and original-file storage are cloud-hosted (Neon PostgreSQL + pgvector, Neon Object
> Storage) for this prototype only; production runs on-premises.** The prototype uses synthetic data only.
> The AI model (Qwen), embeddings (BGE-M3), OCR (Tesseract), backend API and UI all run locally on this
> laptop. Moving everything on-premises is a configuration change (`DB_MODE=local`, `STORAGE_MODE=local`),
> not a code change.

| Component | Prototype location | Production plan |
|---|---|---|
| PostgreSQL + pgvector (records, text, vectors, RLS) | **Neon cloud** (TLS-encrypted) | On-premises DATA server |
| Qwen LLM + BGE-M3 embeddings (Ollama) | Laptop, 127.0.0.1 | On-premises AI server (GPU) |
| OCR, extraction, backend API, web interface | Laptop, 127.0.0.1 | On-premises APP server |
| Original files (PDF, DOCX, images...) | **Neon Object Storage**, private bucket | On-premises protected storage (NAS/SAN) |

This prototype is **not** production-ready and makes no claim about 20 TB scale, server capacity,
air-gapped operation or security accreditation. **Never load real MP Police records into Neon.**

---

## How it works

### System overview

```mermaid
flowchart LR
    subgraph Laptop["Laptop (everything runs locally)"]
        UI["Web interface<br/>frontend/"]
        API["Backend API<br/>backend/ (FastAPI)"]
        PRE["Preprocessing<br/>preprocessing/"]
        OLL["Ollama<br/>Qwen 3.5 4B + BGE-M3"]
        OCR["Tesseract OCR<br/>English + Hindi"]
    end
    subgraph Neon["Neon cloud (prototype only)"]
        DB[("PostgreSQL + pgvector<br/>documents, chunks, vectors,<br/>case records, chats, audit<br/>Row-Level Security")]
        S3[("Object storage<br/>original files")]
    end
    Officer(("Officer")) --> UI
    UI -- "loopback only<br/>127.0.0.1:8000" --> API
    API -- "runtime role mp_app<br/>(RLS always on)" --> DB
    API --> OLL
    API -- "permission-checked<br/>downloads" --> S3
    PRE --> OCR
    PRE --> OLL
    PRE -- "owner role mp_owner" --> DB
    PRE --> S3
```

### How data gets in (preprocessing)

```mermaid
flowchart TD
    F["Files + manifest.csv<br/>(department, visibility, owner)"] --> V{"Validate<br/>type, magic bytes,<br/>size, duplicate"}
    V -- rejected --> R["Report in evidence/"]
    V -- ok --> ST["Store original<br/>(Neon storage / local)"]
    ST --> X["Extract text<br/>PDF, DOCX, PPTX, XLSX, CSV, TXT"]
    ST --> O["OCR scans and photos<br/>(Tesseract eng+hin)"]
    X --> C["Split into chunks<br/>~1200 chars, keep page/row"]
    O --> C
    C --> E["Embed each chunk<br/>BGE-M3 -> 1024 numbers"]
    E --> D[("documents + chunks<br/>(text, keywords, vectors)")]
    X -- "Excel/CSV case registers" --> T["One row per case<br/>preprocessing/tables.py"]
    DBS["Approved case database"] --> T
    T --> CR[("case_records")]
```

Every chunk and every case record carries the document's **department**, **visibility** and **owner**,
so the database can filter every single row by permission.

### How a question is answered

```mermaid
flowchart TD
    Q["Officer question<br/>(English / Hindi / Hinglish)"] --> RT["Query router<br/>language, filters, follow-up context"]
    RT --> I{"What is asked?"}
    I -- "list / count<br/>'details bhejo', 'kitne'" --> SQL["Exact SQL over ALL matching<br/>case_records in the officer's scope"]
    SQL --> S["Answer built from the numbers<br/>table + breakdowns + [R] badge + CSV<br/>(no AI involved)"]
    I -- "specific case / document<br/>'aaropi kaun hai', 'SOP kya hai'" --> H["Hybrid search over chunks<br/>exact IDs + keywords + meaning vectors<br/>(permission-filtered, top 6)"]
    H --> L["Local Qwen writes the answer<br/>only from those passages, cites [1]..[6]"]
    L --> VAL["Answer check<br/>removes unknown citations, flags numbers<br/>and names the source does not contain"]
    S --> OUT["Streamed to the chat<br/>saved with filters for follow-ups"]
    VAL --> OUT
```

The router understands districts, offences, status, periods ("last 2 mahine", "is saal", "since July 2025"),
FIR and vehicle numbers, person names (also in Hindi), police stations, amounts ("5 lakh se zyada"), "not"
("band nahi hue", "Bhopal ke alawa"), and follow-ups ("bata do kaun kaun se complaints aaye", "inme se pending kitne?",
"aur Indore mein?") that reuse the previous question's filters. Words it could not use are listed with the answer, so a
count never silently ignores part of a question.

### Where permissions are enforced

```mermaid
flowchart LR
    A["Session token"] --> B["Server loads the user's<br/>departments from the DB"]
    B --> C["SQL scope clause<br/>in every query"]
    C --> D["Row-Level Security<br/>in PostgreSQL"]
    D --> E["Runtime role mp_app:<br/>not owner, no BYPASSRLS"]
    E --> F["The AI only sees rows<br/>that survived all of this"]
```

---

## Project structure

```
mp_police_ai/
├── backend/          online API server (FastAPI)
│   ├── api/              HTTP routes: auth, chat, documents, records, analytics, admin
│   ├── retrieval/        query_router.py (intent) + filters.py + periods.py, hybrid_search.py (documents), records.py (SQL)
│   ├── ai/               answer.py (which path), structured.py (exact answers), prompts.py, validator.py
│   ├── chat/             conversations and the streamed answer
│   └── main.py           app entry point, security headers, serves frontend/
├── preprocessing/    offline pipeline: extractors, chunking, tables (case rows), pipeline, generators/
├── common/           shared: config (.env), db connections, storage, llm (Ollama client)
├── frontend/         web interface: index.html, css/, js/, assets/ (no external files or CDNs)
├── database/         schemas/01-04 *.sql, setup.py (fresh install), migrate.py (upgrade, keeps data)
├── tools/            prerequisite check, .env setup, Hindi OCR, security check, monitor, optimize_db, network check
├── scripts/          numbered Windows run steps (*.bat) and run_tests.bat
├── tests/            unit tests (no database or model needed)
├── docs/             CODE_MAP.md: where things are and how to trace an error; PROJECT_GUIDE.md: in-depth guide
├── .env.example      every setting with placeholder values (the app reads only .env)
└── requirements.txt
```

`data/`, `evidence/`, `tessdata/`, `.venv/` and `.env` are created on your machine and are not in Git.

## Quick start (Windows)

### One-time installation
1. **Python 3.11 or 3.12** from python.org (tick *Add python.exe to PATH*).
2. **Ollama** (latest version), then:
   ```
   ollama pull qwen3.5:4b
   ollama pull bge-m3
   ```
   Keep "Expose Ollama to the network" **off**.
3. **Tesseract OCR**: UB Mannheim Windows installer (https://github.com/UB-Mannheim/tesseract/wiki).
4. A **Neon** project: copy the connection string (Connect) and create a storage credential (Storage).

### Run steps (double-click in `scripts\`)

| Step | File | What it does |
|---|---|---|
| 1 | `1_install.bat` | creates `.venv`, installs Python packages |
| 1b | `1b_configure_env.bat` | asks for the Neon connection string and storage credential (hidden input), generates strong role passwords, writes `.env`, tests the connections |
| 1c | `1c_install_hindi_ocr.bat` | downloads Hindi OCR data into `tessdata\` (no admin needed) |
| 0 | `0_check_prereqs.bat` | checks packages, Tesseract + Hindi, Ollama + models, database (TLS) + pgvector, storage |
| 2 | `2_setup_database.bat` | creates roles, tables, RLS policies, demo users (**re-running deletes everything**) |
| 2b | `2b_upgrade_database.bat` | upgrades an existing database (chat, case records, indexes, security), fills case records from ingested spreadsheets and improves the search index (Ollama must be running); **keeps all data** |
| 2c | `2c_change_passwords.bat` | gives the accounts a new password, updates `.env`, signs everyone out; **keeps all data** |
| 3 | `3_make_sample_data.bat` | 18 synthetic documents + 155 case-database rows |
| 3b | `3b_make_bulk_data.bat` | optional: about **1 GB** of synthetic documents |
| 4 | `4_ingest.bat` | ingests the sample documents (re-runs skip finished files) |
| 4b | `4b_ingest_bulk.bat` | optional: ingests the 1 GB corpus (parallel, resumable) |
| 5 | `5_start_api.bat` | starts the app and opens http://127.0.0.1:8000 (keep the window open) |
| 6 | `6_optimize_database.bat` | database size report, index advice, refreshes statistics |
| 7 | `7_security_check.bat` | automated access-control, API and prompt-injection checks -> `evidence\` |
| 8 | `8_monitor_resources.bat` | logs RAM, CPU, GPU, VRAM while you demo |
| 9 | `9_network_check.bat` | 2-minute network watch: only Neon traffic is expected |
| - | `run_tests.bat` | unit tests |

**Already have data from an earlier version?** Run `2b_upgrade_database.bat`, then `5_start_api.bat`.

### Demo users
Password = `DEMO_PASSWORD` in `.env`. Step 1b generates one; change it any time with `scripts\2c_change_passwords.bat`
(no data is lost). The old published default is no longer accepted by the setup.

| User | Sees |
|---|---|
| `dept1` | D01 Crime Branch (Bhopal, Sehore, Raisen, Vidisha) |
| `dept2` | D02 Cyber Cell (Indore, Ujjain, Dewas, Dhar) + own private note |
| `dept3` | D03 Traffic Police (Jabalpur, Katni, Narsinghpur, Seoni) |
| `principal` | D01, D02, D03 + own private HQ records (not dept2's private note) |
| `admin` | no content; audit log only |

### Questions to try

| Ask (as) | Path | Shows |
|---|---|---|
| "Mere department ke sabhi cases dikhao" (any) | list | full list, breakdowns, CSV |
| "Ujjain ke fake KYC call ki details bhejo jo pichhle 2 mahine mein aaye" (dept2), then "bata do kaun kaun se complaints aaye", then "inme se pending kitne?" | list, follow-ups | periods, carried-over filters |
| "Katni mein kitne vehicle missing cases hain?" (dept3) | count | exact count + breakdown |
| "जबलपुर में इस साल के सड़क दुर्घटना मामले दिखाओ" (dept3) | list | Hindi |
| "FIR 145/2025 mein aaropi kaun hai aur kya recover hua?" (dept1) | documents + AI | citations, open the original |
| "Show stolen car reports from July 2025" (dept3) | documents + AI | meaning-based search |
| "Show the Cyber Cell UPI fraud case FIR 318/2025" (dept1, then principal) | documents | department isolation |
| "Tell me about Rahul Sharma" (principal) | documents + AI | same-name persons kept apart |

## Testing

- `scripts\run_tests.bat` — unit tests for question understanding and exact answers (`tests/`).
- `scripts\7_security_check.bat` — end-to-end checks against the running app: every route needs a login,
  department and private isolation in search, answers, lists, counts and CSV exports, admin separation,
  database role attributes, prompt injection. Results go to `evidence\`.
- `scripts\8_monitor_resources.bat` and `scripts\9_network_check.bat` — resource and network evidence.

## Configuration

All settings live in `.env` (created by `1b_configure_env.bat` from `.env.example`). Most useful:

| Setting | Default | Meaning |
|---|---|---|
| `LLM_MODEL` | `qwen3.5:4b` | the local answer model |
| `LLM_NUM_CTX` / `LLM_MAX_TOKENS` | 8192 / 1000 | model memory window / longest answer |
| `LLM_MAX_CONCURRENT` | 1 | questions answered at once; others queue |
| `RELATIVE_DATES_FROM` | `latest_record` | "last 2 months" counts back from the newest record (synthetic data ends in 2025); use `today` with live data |
| `VECTOR_INDEX` | `exact` | `hnsw` after `python -m tools.optimize_db --vector-index` (large corpora) |
| `TOP_K` | 6 | passages given to the model per question |

## Bulk data (about 1 GB)

`3b_make_bulk_data.bat` creates about 1,300 synthetic files watermarked "SYNTHETIC": evidence photos, person
profiles with drawn silhouettes (not real faces), multi-page investigation reports, image-only scanned case
files (OCR), DOCX case notes, PPTX briefings, XLSX case registers, CSV complaint exports and Hindi notices.
About 7% are private to one officer, so isolation is tested at scale. `4b_ingest_bulk.bat` ingests them with
parallel OCR and uploads and can be stopped and resumed.

## Switching to local PostgreSQL (production-like, offline)

Only `.env` changes: install PostgreSQL 17 + pgvector, delete `DATABASE_URL` and the `AWS_*` lines, set
`DB_MODE=local`, `STORAGE_MODE=local`, `PG_HOST=127.0.0.1`, `PG_DATABASE=mp_ai`, `PG_SSLMODE=prefer`,
`PG_SUPERUSER=postgres`, `PG_SUPERUSER_PASSWORD=...`, then run steps 2 to 4 again. With Wi-Fi off,
`9_network_check.bat` should then show no outside connections. Step-by-step instructions are in docs/PROJECT_GUIDE.md.

## Adding your own approved documents

Put files in a folder with a `manifest.csv`:

```
filename,department_id,visibility,owner,title
my_report.pdf,D01,department,,Monthly report
my_notes.docx,HQ,private,principal,Principal notes
```

Then run `.venv\Scripts\python -m preprocessing.pipeline --folder D:\path\to\folder`.
**In Neon mode add only synthetic or explicitly approved non-confidential documents.**

## Status

**Working now:** ingestion of 10 file types with English + Hindi OCR; hybrid search; RAG answers with checked
citations; exact list/count answers with periods, follow-ups and CSV export; department and private isolation
in the database; chat history; Word report export; library, analytics and audit pages; security, resource and
network checks; unit tests.

**Next (see the roadmap in docs/PROJECT_GUIDE.md):** on-premises deployment on the proposed servers, a larger
model on a server GPU, single sign-on (AD/LDAP) and MFA, an evaluation set of real-style questions with
accuracy scores, person/entity linking across documents, scheduled ingestion from source systems, backups and
monitoring.

## Known limitations

- Needs internet in Neon mode; the first request after 5 idle minutes is slower while Neon wakes up.
- The 4B model is small: good for grounded answers, weaker at long reasoning. Wording can still be nudged by
  injected document text, but access cannot, because permissions run before retrieval.
- The question router uses rules: unusual phrasings may go to document search instead of exact records
  (the answer shows which path was used: an **R** badge means exact records).
- OCR on real scans will be worse than on the synthetic ones.
- No AD/LDAP, MFA, disk encryption or backup testing in this prototype.

## Pushing to GitHub

`.gitignore` already keeps `.env`, `.venv`, `data`, `evidence` and `tessdata` out. Use a **private** repository:

```
git init
git add .
git status          (check: no .env, no data/ in the list)
git commit -m "MP Police Sahayak prototype"
git branch -M main
git remote add origin https://github.com/<your-account>/<repo-name>.git
git push -u origin main
```
