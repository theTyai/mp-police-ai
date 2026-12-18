"""Ingestion pipeline (offline preprocessing).

For every file in a folder's manifest.csv:
  validate -> store original (Neon storage or local) -> extract text / OCR -> chunk -> embed (bge-m3)
  -> save document + chunks + vectors, and for Excel/CSV registers also one case_records row per case.
Also loads the approved case-register database rows into case_register and case_records.

  python -m preprocessing.pipeline                          # data/sample_docs (skips files already ingested)
  python -m preprocessing.pipeline --folder data\\bulk_docs  # any folder with its own manifest.csv
  python -m preprocessing.pipeline --reset                  # delete ALL documents first
"""
import argparse
import csv
import hashlib
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from common import config, storage
from common import llm as ollama_client
from common.db import owner_conn, vec_literal

from .chunking import chunk_sections
from .extractors import SUPPORTED, extract
from .tables import insert_records, records_from_file

MAX_BYTES = 50 * 1024 * 1024
# magic bytes: a renamed .exe must not pass as a PDF
MAGIC = {".pdf": [b"%PDF"], ".docx": [b"PK"], ".pptx": [b"PK"], ".xlsx": [b"PK"],
         ".png": [b"\x89PNG"], ".jpg": [b"\xff\xd8"], ".jpeg": [b"\xff\xd8"],
         ".tif": [b"II*\x00", b"MM\x00*"], ".tiff": [b"II*\x00", b"MM\x00*"]}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def validate(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext not in SUPPORTED:
        return f"unsupported type {ext}"
    size = path.stat().st_size
    if size == 0:
        return "empty file"
    if size > MAX_BYTES:
        return "file larger than 50 MB"
    if ext in MAGIC:
        head = path.read_bytes()[:8]
        if not any(head.startswith(m) for m in MAGIC[ext]):
            return "file content does not match its extension"
    if path.read_bytes()[:2] == b"MZ":
        return "executable content"
    return None


def load_case_register(conn) -> int:
    seed = config.DB_SEED_DIR / "case_register.csv"
    if not seed.exists():
        print("  (no data/db_seed/case_register.csv - skipping structured data)")
        return 0
    with open(seed, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    conn.execute("TRUNCATE case_register RESTART IDENTITY")
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO case_register (fir_no, department_id, district, police_station, category, "
            "reported_on, status) VALUES (%(fir_no)s, %(department_id)s, %(district)s, "
            "%(police_station)s, %(category)s, %(reported_on)s, %(status)s)", rows)
    sync_case_register_records(conn)
    return len(rows)


def sync_case_register_records(conn) -> int:
    """Copy the approved database rows into case_records (source='database')."""
    conn.execute("DELETE FROM case_records WHERE source = 'database'")
    return conn.execute(
        "INSERT INTO case_records (source, department_id, visibility, fir_no, case_date, district, police_station, "
        "offence, status, row_ref) SELECT 'database', department_id, 'department', fir_no, reported_on, district, "
        "police_station, category, status, 'case_register #' || case_id FROM case_register").rowcount


def db_call(fn, attempts: int = 3):
    """Run fn(conn) on a fresh, short-lived owner connection. Retries if the cloud database dropped
    the connection or is waking up from idle suspend (Neon)."""
    import psycopg
    for attempt in range(1, attempts + 1):
        try:
            with owner_conn() as conn:
                result = fn(conn)
                conn.commit()
                return result
        except psycopg.OperationalError as exc:
            if attempt == attempts:
                raise
            wait = 3 * attempt
            print(f"     database connection problem ({str(exc).splitlines()[0][:80]}); retrying in {wait}s ...")
            time.sleep(wait)


def _prepare(path_str: str, title: str = ""):
    """Worker process: extract (+OCR) and chunk one file. Runs in parallel across CPU cores."""
    import os
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")  # one thread per Tesseract when several run in parallel
    try:
        sections = extract(Path(path_str))
        chunks = chunk_sections(sections, title)
        records = records_from_file(Path(path_str))   # structured rows for Excel/CSV case registers
        return {"ok": True, "chunks": chunks, "records": records, "sections": len(sections),
                "ocr": sum(1 for s in sections if s.ocr),
                "pages": max([s.page_no or 0 for s in sections] + [len(sections)])}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc).splitlines()[0][:250] if str(exc) else ''}"}


def main() -> None:
    from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder", default=str(config.SAMPLE_DIR))
    ap.add_argument("--reset", action="store_true", help="delete ALL documents and chunks first")
    ap.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 4) - 2)),
                    help="parallel extraction/OCR processes")
    ap.add_argument("--uploads", type=int, default=4, help="parallel upload + database-save threads")
    args = ap.parse_args()
    folder = Path(args.folder)
    manifest_path = folder / "manifest.csv"
    if not manifest_path.exists():
        sys.exit(f"ERROR: {manifest_path} not found. Run the data generator or create a manifest.")

    h = ollama_client.health()
    if not h.get("ok"):
        sys.exit(f"ERROR: Ollama not reachable at {config.OLLAMA_URL}: {h.get('error')}")
    if not h.get("embed_present"):
        sys.exit(f"ERROR: embedding model '{config.EMBED_MODEL}' not pulled. Run: ollama pull {config.EMBED_MODEL}")

    print(f"Database: {config.DB_LOCATION}" + (f"  [{config.DB_URL_NOTE}]" if config.DB_URL_NOTE else ""))
    print(f"Original files: {config.STORAGE_LOCATION}")
    try:
        print(f"  storage: {storage.ensure_ready()}")
    except Exception as exc:
        sys.exit(f"ERROR: file storage not ready: {exc}")
    print("Loading the embedding model (first time can take up to a minute) ...", flush=True)
    t = time.perf_counter()
    ollama_client.embed(["warm-up"])
    print(f"  embedding model ready ({time.perf_counter() - t:.1f} s)")

    def prepare_db(conn):
        if args.reset:
            conn.execute("TRUNCATE chunks, documents RESTART IDENTITY CASCADE")
            print("Reset: all documents and chunks deleted.")
        users = {r["username"]: r["user_id"] for r in conn.execute("SELECT user_id, username FROM users")}
        depts = {r["department_id"] for r in conn.execute("SELECT department_id FROM departments")}
        known = {(r["sha256"], r["department_id"], r["visibility"], r["owner_id"]) for r in conn.execute(
            "SELECT sha256, department_id, visibility, owner_id FROM documents")}
        return users, depts, known

    users, depts, known_hashes = db_call(prepare_db)
    with open(manifest_path, encoding="utf-8") as f:
        entries = list(csv.DictReader(f))
    listed = {e["filename"] for e in entries}
    for p in folder.iterdir():
        if p.is_file() and p.name not in listed and p.name not in ("manifest.csv", "canaries.json"):
            print(f"  SKIP (not in manifest): {p.name}")

    report = {"db_mode": config.DB_MODE, "folder": str(folder), "started": datetime.now().isoformat(timespec="seconds"),
              "workers": args.workers, "uploads": args.uploads, "files": []}
    t_all = time.perf_counter()

    # ---- 1. quick checks (no heavy work): validation, permissions, duplicates
    todo, skipped = [], 0
    for e in entries:
        path = folder / e["filename"]
        rec = {"filename": e["filename"], "department_id": e["department_id"], "visibility": e["visibility"]}
        try:
            if not path.exists():
                raise ValueError("file not found")
            if e["department_id"] not in depts:
                raise ValueError(f"unknown department {e['department_id']}")
            if e["visibility"] not in ("department", "private"):
                raise ValueError("visibility must be 'department' or 'private'")
            owner_id = users.get(e.get("owner") or "") if e.get("owner") else None
            if e["visibility"] == "private" and not owner_id:
                raise ValueError("private document needs a valid owner username")
            problem = validate(path)
            if problem:
                raise ValueError(f"rejected: {problem}")
            digest = sha256(path)
            # the same file may be registered once per department (or private owner)
            scope = (digest, e["department_id"], e["visibility"], owner_id)
            if scope in known_hashes:
                skipped += 1
                rec["status"] = "duplicate - already ingested"
                report["files"].append(rec)
                continue
            known_hashes.add(scope)
            todo.append((e, path, digest, owner_id, rec))
        except Exception as exc:
            rec.update(status="failed", error=str(exc))
            report["files"].append(rec)
            print(f"  ! {e['filename']}: {exc}")
    total_mb = sum(p.stat().st_size for _, p, _, _, _ in todo) / 2**20
    print(f"\n{len(todo)} file(s) to ingest ({total_mb:,.0f} MB), {skipped} already ingested. "
          f"Extraction/OCR workers: {args.workers}, upload threads: {args.uploads}\n", flush=True)

    def upload_and_save(e, path, digest, owner_id, prep, vectors):
        stored_ref = storage.save(path, digest)

        def save(conn):
            row = conn.execute(
                "INSERT INTO documents (filename, title, department_id, visibility, owner_id, file_type, "
                "sha256, storage_path, page_count, chunk_count, index_version) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,2) "
                "ON CONFLICT DO NOTHING RETURNING doc_id",
                (e["filename"], e.get("title") or e["filename"], e["department_id"], e["visibility"], owner_id,
                 path.suffix.lower().lstrip("."), digest, stored_ref, prep["pages"], len(prep["chunks"]))).fetchone()
            if not row:
                return None
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chunks (doc_id, department_id, visibility, owner_id, chunk_index, page_no, "
                    "location, content, embedding) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::vector)",
                    [(row["doc_id"], e["department_id"], e["visibility"], owner_id, c["chunk_index"], c["page_no"],
                      c["location"], c["content"], vec_literal(v)) for c, v in zip(prep["chunks"], vectors)])
            insert_records(conn, prep.get("records") or [], row["doc_id"], e["department_id"], e["visibility"], owner_id)
            return row["doc_id"]

        return db_call(save)

    # ---- 2. pipeline: parallel extraction -> embeddings (GPU) -> parallel upload + save
    done = 0
    pending = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool, ThreadPoolExecutor(max_workers=args.uploads) as up:
        futures = [pool.submit(_prepare, str(path), e.get("title") or e["filename"]) for e, path, _, _, _ in todo]
        for (e, path, digest, owner_id, rec), fut in zip(todo, futures):
            t0 = time.perf_counter()
            prep = fut.result()
            if not prep["ok"] or not prep.get("chunks"):
                rec.update(status="failed", error=prep.get("error") or "no text could be extracted")
                report["files"].append(rec)
                done += 1
                print(f"  [{done}/{len(todo)}] ! {e['filename']}: {rec['error']}", flush=True)
                continue
            try:
                vectors = ollama_client.embed([c["content"] for c in prep["chunks"]], batch_size=32)
            except Exception as exc:
                rec.update(status="failed", error=f"embedding: {exc}")
                report["files"].append(rec)
                done += 1
                print(f"  [{done}/{len(todo)}] ! {e['filename']}: {rec['error']}", flush=True)
                continue
            rec.update(sections=prep["sections"], ocr_sections=prep["ocr"], chunks=len(prep["chunks"]),
                       case_records=len(prep.get("records") or []),
                       chars=sum(len(c["content"]) for c in prep["chunks"]), embed_seconds=round(time.perf_counter() - t0, 2),
                       mb=round(path.stat().st_size / 2**20, 2))
            pending[up.submit(upload_and_save, e, path, digest, owner_id, prep, vectors)] = rec
            # report finished uploads as they complete
            for f in [f for f in pending if f.done()]:
                done += 1
                _finish(f, pending.pop(f), report, done, len(todo))
        for f in as_completed(list(pending)):
            done += 1
            _finish(f, pending.pop(f), report, done, len(todo))

    print("\nLoading structured case-register data ...", flush=True)
    n_cases = db_call(load_case_register)

    def totals_q(conn):
        return conn.execute(
            "SELECT (SELECT count(*) FROM documents) AS docs, (SELECT count(*) FROM chunks) AS chunks, "
            "(SELECT count(*) FROM chunks WHERE embedding IS NULL) AS missing_vectors, "
            "(SELECT count(*) FROM case_records) AS case_records, "
            "pg_size_pretty(pg_database_size(current_database())) AS db_size, "
            "pg_database_size(current_database()) AS db_bytes").fetchone()

    totals = db_call(totals_q)
    try:
        report["storage"] = storage.usage()
    except Exception as exc:
        report["storage"] = {"error": str(exc)}
    failed = [f["filename"] for f in report["files"] if f.get("status") == "failed"]
    indexed = [f for f in report["files"] if f.get("status") == "indexed"]
    elapsed = time.perf_counter() - t_all
    report.update(finished=datetime.now().isoformat(timespec="seconds"), total_seconds=round(elapsed, 1),
                  case_register_rows=n_cases, totals=totals, failed=failed,
                  ingested_mb=round(sum(f.get("mb", 0) for f in indexed), 1))
    config.EVIDENCE_DIR.mkdir(exist_ok=True)
    out = config.EVIDENCE_DIR / f"ingest_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"\nThis run: {len(indexed)} file(s), {report['ingested_mb']:,} MB ingested in {elapsed / 60:.1f} min")
    print(f"Database now: {totals['docs']} documents, {totals['chunks']} chunks, missing vectors: "
          f"{totals['missing_vectors']}, database size: {totals['db_size']}")
    if totals["db_bytes"] > 0.8 * 1024**3 and config.DB_MODE == "neon":
        print("WARNING: database is above 800 MB; the Neon Free plan allows 1 GB per project.")
    print(f"Case-register rows: {n_cases}; structured case records in total: {totals['case_records']}")
    print(f"Original files in storage: {report['storage']}")
    if failed:
        print(f"FAILED files ({len(failed)}): {', '.join(failed[:20])}{' ...' if len(failed) > 20 else ''}")
        print("  Re-run the same command to retry them; files already ingested are skipped.")
    print(f"Ingestion report: {out}")


def _finish(fut, rec, report, done, total):
    try:
        doc_id = fut.result()
        rec.update(status="indexed", doc_id=doc_id)
        print(f"  [{done}/{total}] {rec['filename']}: {rec['chunks']} chunk(s), {rec['ocr_sections']} OCR, "
              f"{rec['mb']} MB", flush=True)
    except Exception as exc:
        rec.update(status="failed", error=f"upload/save: {str(exc).splitlines()[0][:250]}")
        print(f"  [{done}/{total}] ! {rec['filename']}: {rec['error']}", flush=True)
    report["files"].append(rec)


if __name__ == "__main__":
    main()
