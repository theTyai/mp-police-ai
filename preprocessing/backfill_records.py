"""Create case_records for Excel/CSV documents that were ingested before structured records existed.

Reads each original file back from storage (Neon Object Storage or data/originals), parses its case-register
sheets and inserts one row per case. Also syncs the approved case-register database rows.
Safe to run again: documents that already have records are skipped.

  python -m preprocessing.backfill_records
"""
import sys
import tempfile
import time
from pathlib import Path

from common import config, storage
from common.db import owner_conn

from .pipeline import sync_case_register_records
from .tables import insert_records, records_from_file


def main() -> None:
    print(f"Database: {config.DB_LOCATION}")
    print(f"Original files: {config.STORAGE_LOCATION}")
    t0 = time.perf_counter()
    with owner_conn() as conn:
        n_db = sync_case_register_records(conn)
        conn.commit()
        print(f"  approved database rows copied into case_records: {n_db}")
        docs = conn.execute(
            "SELECT d.doc_id, d.filename, d.storage_path, d.department_id, d.visibility, d.owner_id FROM documents d "
            "WHERE d.file_type IN ('xlsx', 'xls', 'csv') "
            "AND NOT EXISTS (SELECT 1 FROM case_records r WHERE r.doc_id = d.doc_id) ORDER BY d.doc_id").fetchall()
    print(f"  spreadsheets without records: {len(docs)}")
    total, failed = 0, []
    for i, d in enumerate(docs, start=1):
        try:
            data = storage.read(d["storage_path"])
            if data is None:
                raise ValueError("original file not found in storage")
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"file{Path(d['filename']).suffix.lower()}"
                path.write_bytes(data)
                records = records_from_file(path)
            with owner_conn() as conn:
                n = insert_records(conn, records, d["doc_id"], d["department_id"], d["visibility"], d["owner_id"])
                conn.commit()
            total += n
            print(f"  [{i}/{len(docs)}] {d['filename']}: {n} record(s)", flush=True)
        except Exception as exc:
            failed.append(d["filename"])
            print(f"  [{i}/{len(docs)}] ! {d['filename']}: {str(exc).splitlines()[0][:200]}", flush=True)
    with owner_conn() as conn:
        n_all = conn.execute("SELECT count(*) AS n FROM case_records").fetchone()["n"]
    print(f"\nAdded {total} record(s) from documents in {time.perf_counter() - t0:.0f} s. "
          f"case_records now holds {n_all} rows.")
    if failed:
        print(f"Failed ({len(failed)}): {', '.join(failed[:15])} - run again to retry.")
        sys.exit(1)


if __name__ == "__main__":
    main()
