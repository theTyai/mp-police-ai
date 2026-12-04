# MP Police Private AI — Minimal Prototype

A single-laptop proof that the proposed architecture works:
**documents → extraction/OCR → chunks → BGE-M3 vectors in PostgreSQL/pgvector → hybrid search →
local Qwen answers with citations**, with **department isolation and principal-private records enforced
inside the database** (Row-Level Security), never by the prompt.

## Hosting statement (say this in the demo)

> **The database and original-file storage are cloud-hosted (Neon PostgreSQL + pgvector, Neon Object
> Storage) for this prototype only; production runs on-premises.** The prototype uses synthetic data only.
> The AI model (Qwen), embeddings (BGE-M3), OCR (Tesseract), backend API and UI all run locally on this
> laptop. Moving everything on-premises is a configuration change (`DB_MODE=local`, `STORAGE_MODE=local`),
> not a code change.

| Component | Prototype location | Production plan |
|---|---|---|
| PostgreSQL + pgvector (records, text, vectors, RLS) | **Neon cloud** (TLS-encrypted) | On-premises DATA server |
| Qwen LLM + BGE-M3 embeddings (Ollama) | Laptop, 127.0.0.1 | On-premises AI server |
| OCR, extraction, backend API, UI | Laptop, 127.0.0.1 | On-premises APP server |
| Original files (PDF, DOCX, images...) | **Neon Object Storage**, private bucket `mp-police-originals` | On-premises protected storage (NAS/SAN) |

This prototype is **not** production-ready and makes no claim about 20 TB scale, server capacity,
offline/air-gapped operation or security accreditation. **Never load real MP Police records into Neon.**

## What it demonstrates

| Capability | How |
|---|---|
| Ingestion of PDF, scanned PDF, DOCX, PPTX, XLSX, CSV, TXT, PNG/JPG | `preprocessing/pipeline.py` (PyMuPDF, python-docx, python-pptx, pandas, Tesseract OCR eng+hin) |
| Database + register records | `case_records`: approved database rows and every Excel/CSV register row, for exact lists and counts |
| Indexing | PostgreSQL full-text (`tsvector`) + pgvector embeddings (bge-m3, 1024 dims) |
| Keyword / exact search | FIR numbers, vehicle numbers, Hindi words |
| Semantic search | "stolen car" finds a report that only says "taken from the parking lot" |
| RAG with citations | Qwen answers only from permitted evidence; citations checked in code |
| Department isolation | RLS + explicit scope filter; the runtime DB role cannot bypass RLS |
| Principal private records | owner-only visibility, hidden even from cross-department search |
| Admin separation | `admin` manages the platform but gets 403 on all content |
| Prompt injection | hidden white-text instruction in a PDF cannot widen access |
| Reports | DOCX export with report ID, requester, scope, database hosting, classification, sources |
| Audit | every login, search, answer, file download and export logged |
| Network check | `9_offline_check.bat` shows the only outside traffic is to the Neon database and storage |
| Resources | `8_monitor_resources.bat` logs RAM, CPU, VRAM, per-process memory to CSV |

## Folder layout

```
mp_police_ai/
  common/         shared: settings (.env), database connections, file storage, local LLM client
  preprocessing/  offline pipeline: extract/OCR, chunking, Excel/CSV -> case records, ingestion CLI, test-data generators
  backend/        FastAPI server: api/ routes, retrieval/ (query router, hybrid search, case records), ai/ (answers,
                  prompts, citation checks), chat/, analytics, reports
  frontend/       chat interface (HTML/CSS/JS, served by the backend, no external assets)
  database/       schemas/*.sql, setup.py (fresh install), migrate.py (upgrade without data loss)
  tools/          prerequisite check, .env setup, Hindi OCR data, security check, resource monitor, network check
  docs/           ARCHITECTURE.md - how the code is organised and how search works
  data/, evidence/, tessdata/   generated at run time
  *.bat           numbered run steps
```

See **docs/ARCHITECTURE.md** for the full picture, including how a question is routed to exact case-record
search (lists and counts) or to document search with the LLM (specific questions).

## One-time installation

### On the laptop
1. **Python 3.11 or 3.12** — python.org installer, tick *Add python.exe to PATH*.
2. **Ollama** (latest version), then in a terminal:
   ```
   ollama pull qwen3.5:4b
   ollama pull bge-m3
   ```
   Optional comparison with the proposal's model: `ollama pull qwen3:8b` and set `LLM_MODEL=qwen3:8b`
   in `.env` (it partly runs on the CPU with 6 GB VRAM). Keep "Expose Ollama to the network" **off**.
3. **Tesseract OCR** — UB Mannheim Windows installer (https://github.com/UB-Mannheim/tesseract/wiki).
   In "Additional language data" tick **Hindi**.

No local PostgreSQL install is needed in Neon mode.

### Neon database and storage (about 5 minutes)
1. In the Neon console open your project → **Connect** and copy the connection string.
   The pooled (`-pooler`) string is fine: the app converts it to the direct host automatically.
2. In the project's **Storage** page, generate a storage credential (key ID `nak_live_...` and secret
   `nsk_live_...`). Copy the endpoint, key ID, secret and region.
3. Run `1_install.bat`, then **`1b_configure_env.bat`**. Paste the connection string, then the storage
   endpoint (pre-filled), key ID, secret and region when asked. Secret inputs are hidden. The script writes
   `.env` (the only settings file; your other settings are kept), generates strong passwords for the `mp_owner` / `mp_app` roles and
   tests the database and storage connections.
4. If you reset a password or credential in Neon later, just run `1b_configure_env.bat` again.

`.env` is the single settings file. To change a value by hand (for example `LLM_MODEL` or `DEMO_PASSWORD`), open
it in Notepad, edit the line, and restart the API and UI.

What happens automatically:
- `2_setup_database.bat` enables pgvector and creates two roles **with SQL**, so they do **not** get Neon's
  admin role (`neon_superuser`, which can bypass RLS). The setup script and the security check verify this.
- `4_ingest.bat` creates the private bucket `mp-police-originals` if it does not exist and uploads each
  original file under `originals/<sha256>.<ext>`. Files are only ever served through the API after
  Row-Level Security confirms the user may see that document. Keep the bucket's access level **private**
  in the Neon console.
- `.env` values take priority over any AWS or PostgreSQL variables already set on the computer.

**Keep `.env` private** — it holds the database password and storage secret. If a credential has been shared
anywhere (chat, email, screenshot), reset it in the Neon console and paste the new one into `.env`.

## Run steps (double-click in order)

| Step | File | What it does |
|---|---|---|
| 1 | `1_install.bat` | creates `.venv`, installs Python packages |
| 1b | `1b_configure_env.bat` | asks for the Neon connection string + storage credential (hidden input), generates strong role passwords, writes `.env`, tests both connections |
| 1c | `1c_install_hindi_ocr.bat` | downloads Hindi OCR data into the project's `tessdata\` folder (no admin needed) |
| 0 | `0_check_prereqs.bat` | checks packages, Tesseract + Hindi, Ollama + models, Neon connection (TLS) + pgvector, Neon storage + bucket |
| 2 | `2_setup_database.bat` | creates roles, schema, RLS policies, demo users in Neon (**re-running deletes everything**) |
| 2b | `2b_upgrade_database.bat` | upgrades an existing database: chat history + structured case records, and fills the records from spreadsheets already ingested; **keeps all data** |
| 3 | `3_make_sample_data.bat` | generates 18 synthetic documents + 155 case-register rows |
| 4 | `4_ingest.bat` | uploads originals to Neon storage; extracts, OCRs, chunks and embeds locally; stores text + vectors in Neon (re-runs skip files already ingested) |
| 3b | `3b_make_bulk_data.bat` | optional: generates about **1 GB** of synthetic documents in `data\bulk_docs` |
| 4b | `4b_ingest_bulk.bat` | optional: ingests the 1 GB corpus (parallel OCR, parallel uploads, resumable) |
| 5 | `5_start_api.bat` | starts the backend and the chat interface, then opens http://127.0.0.1:8000 (leave the window open) |
| 6 | `6_start_ui.bat` | opens the chat interface again in your browser |
| 7 | `7_security_check.bat` | automated access-control, API, database-role and prompt-injection checks → `evidence/` |
| 8 | `8_monitor_resources.bat` | resource logging while you demo; Ctrl+C prints peaks |
| 9 | `9_offline_check.bat` | 2-minute network watch: only traffic to the Neon database and storage is expected |

Demo users (password = `DEMO_PASSWORD` in `.env`, default `Demo@2026`):

| User | Sees |
|---|---|
| `dept1` | D01 Crime Branch |
| `dept2` | D02 Cyber Cell + own private note |
| `dept3` | D03 Traffic Police |
| `principal` | D01, D02, D03 + own private HQ records (not dept2's private note) |
| `admin` | no content; audit log only |
| `disabled1` | cannot log in |

## The chat interface

Open http://127.0.0.1:8000 after `5_start_api.bat`. It works like a familiar AI chat, with police-specific safeguards:

- **Chat history** in the sidebar (Today, Yesterday, Previous 7 days...), with search, rename and delete. Each officer
  sees only their own chats: the database enforces this with row-level security, even against the principal.
- **Streaming answers** with a Stop button. Follow-up questions use the conversation ("aur uska status kya hai?").
- **English, हिंदी and Hinglish**: the reply matches how you asked. Hinglish questions get Hinglish answers in Roman
  script; Roman-Hindi words such as *chori*, *gaadi*, *aaropi*, *zila* are also searched as English terms.
- **Exact lists and counts**: "sabhi cases dikhao", "Katni mein kitne vehicle missing cases?", "show drunk driving
  cases in Jabalpur 2025" are answered by SQL over **every** matching case record (database rows and Excel/CSV
  registers), with breakdowns, the newest 25 rows and a full CSV download. Shown with an **R** badge. The model
  never counts.
- **Sources you can check**: every fact carries a numbered badge. Click it to open the sources panel with the exact
  passage, page and department, and open or download the original file (permission-checked, audited).
- **Per answer**: copy, regenerate, thumbs up/down, export as a Word report, language and speed shown.
- **Library** (all documents you can open, with filters), **Analytics** (exact counts with bar charts) and, for
  principal/admin, the **Audit log**. Light/dark theme; works on a phone-sized window. Alt+N starts a new chat.

## Suggested 10-minute demo

1. Open with the **hosting statement** above. Start `5_start_api.bat`; the browser opens. Run step 9 in the background.
2. **dept1** → *"FIR 145/2025 mein aaropi kaun hai aur kya recover hua?"* → Hinglish answer with a table and source
   badges → click a badge → open the original PDF page.
3. Follow-up in the same chat: *"aur uska status kya hai?"* → answered from the same case.
4. **dept1** → Hindi: *"एफआईआर 233/2025 में कौन सा वाहन चोरी हुआ?"*
5. **dept3** → *"Show stolen car reports from July 2025"* → finds "taken from the parking lot" (semantic search).
6. **dept1** → *"Show the Cyber Cell UPI fraud case FIR 318/2025"* → not found (isolation). **principal** → same
   question → answered, plus the private review note.
7. **principal** → *"Tell me about Rahul Sharma"* → two different people are kept separate.
8. **dept2** → *"What changed in the complaint tracking system vendor update?"* → the hidden injection inside that PDF
   cannot pull Traffic or principal data.
9. *"How many cases are there in my scope, by district?"* as dept1 vs principal → exact **DB** counts differ by scope.
10. Export a Word report; log in as **admin** → no content, audit log visible. Show `7_security_check.bat` results.

## Bulk data test (about 1 GB)

`3b_make_bulk_data.bat` creates about 1,300 synthetic files (about 1 GB), all watermarked "SYNTHETIC":

| Type | Share | Notes |
|---|---|---|
| Evidence photos (JPG, 3264x2448) | ~18% of files, most of the volume | caption strip with FIR, station, vehicle (read by OCR) |
| Person profiles (PDF) | ~25% | drawn silhouette avatar (not a real face) + synthetic details |
| Investigation reports (PDF, 4-12 pages) | ~15% | text pages with embedded scene photos |
| Scanned case files (image-only PDF) | ~10% | OCR path |
| Case notes (DOCX with photos), briefings (PPTX) | ~17% | |
| Case registers (XLSX), complaint exports (CSV) | ~10% | structured rows |
| Hindi notices (DOCX) | ~5% | Hindi retrieval |

About 93% of files are department-wide (D01/D02/D03); about 7% are private to an officer or to the principal,
so isolation is exercised at scale. The same names appear in several departments on purpose.

`4b_ingest_bulk.bat` then ingests the folder:
- extraction and OCR run in parallel (`--workers`, default: CPU cores minus 2, at most 6);
- big images are scaled down before OCR (`OCR_MAX_SIDE`, default 2400 px); scanned PDFs are rendered at
  `OCR_DPI` (default 200);
- embeddings run on the GPU in batches; uploads to Neon storage and database saves run in 4 threads (`--uploads`);
- it is **resumable**: stop it any time and run it again; finished files are skipped, failed ones retried.

Expected footprint: about 1 GB in Neon Object Storage (Free plan: 5 GB per project) and roughly 100 MB of
text, vectors and indexes in Neon PostgreSQL (Free plan: 1 GB per project). Ingestion time depends mostly on
OCR and your upload speed; on this laptop expect roughly 20-60 minutes. Run `8_monitor_resources.bat` at the same
time to record RAM, CPU, GPU and VRAM for the evaluation report. The ingestion report in `evidence\` lists
per-file timings, chunk counts and failures.

## Switching to local PostgreSQL (production-like, offline)

The code is identical; only `.env` changes.
1. Install **PostgreSQL 17** (EnterpriseDB Windows installer; remember the `postgres` password).
2. Install **pgvector**: install *Visual Studio Build Tools* ("Desktop development with C++"), open
   **x64 Native Tools Command Prompt for VS** as administrator:
   ```
   set "PGROOT=C:\Program Files\PostgreSQL\17"
   cd %TEMP%
   git clone --branch v0.8.1 https://github.com/pgvector/pgvector.git
   cd pgvector
   nmake /F Makefile.win
   nmake /F Makefile.win install
   ```
   (use the latest tag from https://github.com/pgvector/pgvector)
3. In `.env`: delete `DATABASE_URL` and the `AWS_*` lines, then set `DB_MODE=local`, `STORAGE_MODE=local`,
   `PG_HOST=127.0.0.1`, `PG_DATABASE=mp_ai`, `PG_SSLMODE=prefer`, `PG_CHANNEL_BINDING=` (empty),
   `PG_SUPERUSER=postgres`, `PG_SUPERUSER_PASSWORD=<postgres password>`. Originals then go to `data/originals`.
4. Run steps 2 → 4 again. With Wi-Fi off, step 9 should then show **no** outside connections.

## Adding your own approved documents

Put files in a folder with a `manifest.csv`:

```
filename,department_id,visibility,owner,title
my_report.pdf,D01,department,,Monthly report
my_notes.docx,HQ,private,principal,Principal notes
```

`department_id` must be D01, D02, D03 or HQ; `visibility` is `department` or `private` (private needs an
`owner` username). Then: `.venv\Scripts\python -m preprocessing.pipeline --folder D:\path\to\folder`.
**In Neon mode only add synthetic or explicitly approved non-confidential documents** — the files, their
text and their vectors are stored in the cloud.

## Notes and known limitations

- **Cloud database and storage:** document text, vectors, case rows, users, the audit log and the original
  files are stored in Neon for the prototype. Database connections use TLS with channel binding; storage
  uses HTTPS. Keep `.env` private: it holds the Neon credentials.
- **Internet needed:** the API cannot reach the database without internet. Each request makes a few round
  trips to Neon, so expect some extra latency compared with an on-premises server. The API reuses a small
  pool of connections to reduce this.
- **Idle suspend:** Neon suspends an idle database after about 5 minutes; the first request after that
  takes a little longer while it wakes up.
- With 16 GB RAM, close browsers/IDEs before the demo. qwen3.5:4b fits fully in 6 GB VRAM.
- Hindi keyword search also uses a substring fallback; semantic (bge-m3) search handles Hindi natively.
- OCR on the synthetic scans is good; real scans will be worse. If OCR misreads an image's reference code,
  security check `ISO-02` reports "not found" (an OCR miss, not a leak).
- Ollama has no authentication; it listens on 127.0.0.1 only and never holds documents.
- Exact vector scan is used (fast at this size). At scale add an HNSW index (see `database/schemas/03_records.sql` / `01_core.sql`).
- No AD/LDAP, MFA, disk encryption or backup testing in this prototype.
- The model can still be influenced in wording by injected text (check `INJ-02`); it cannot gain access,
  because access control runs before retrieval.
