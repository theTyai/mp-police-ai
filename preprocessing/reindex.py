"""Re-cut and re-embed documents that were ingested by the first version. Keeps documents, chats and case records.

  * spreadsheets: read again from storage, so every passage holds whole rows
  * everything else: the stored text is kept (no new OCR); each passage gets the document title and FIR number on top

Safe to stop and run again: finished documents are skipped, and each document is replaced in one step.

  python -m preprocessing.reindex
"""
import sys
import tempfile
import time
from pathlib import Path

from common import llm, storage
from common.db import vec_literal

from .chunking import chunk_sections, header
from .extractors import extract
from .pipeline import db_call

TABLES = ("xlsx", "xls", "csv")


def new_chunks(doc: dict, old: list[dict]) -> list[dict]:
    if doc["file_type"] in TABLES:
        data = storage.read(doc["storage_path"])
        if data is None:
            raise ValueError("original file not found in storage")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"file.{doc['file_type']}"
            path.write_bytes(data)
            return chunk_sections(extract(path), doc["title"] or doc["filename"])
    head = header(doc["title"] or doc["filename"], "\n".join(c["content"] for c in old))
    return [{**c, "content": c["content"] if c["content"].startswith("[Document: ") else head + c["content"]}
            for c in old]


def reindex(doc: dict) -> int:
    old = db_call(lambda conn: conn.execute(
        "SELECT chunk_index, page_no, location, content FROM chunks WHERE doc_id = %s ORDER BY chunk_index",
        (doc["doc_id"],)).fetchall())
    chunks = new_chunks(doc, old)
    if not chunks:
        raise ValueError("no text")
    vectors = llm.embed([c["content"] for c in chunks], batch_size=32)

    def save(conn):
        conn.execute("DELETE FROM chunks WHERE doc_id = %s", (doc["doc_id"],))
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (doc_id, department_id, visibility, owner_id, chunk_index, page_no, location, "
                "content, embedding) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::vector)",
                [(doc["doc_id"], doc["department_id"], doc["visibility"], doc["owner_id"], c["chunk_index"],
                  c["page_no"], c["location"], c["content"], vec_literal(v)) for c, v in zip(chunks, vectors)])
        conn.execute("UPDATE documents SET chunk_count = %s, index_version = 2 WHERE doc_id = %s",
                     (len(chunks), doc["doc_id"]))

    db_call(save)
    return len(chunks)


def main() -> None:
    docs = db_call(lambda conn: conn.execute(
        "SELECT doc_id, filename, title, file_type, storage_path, department_id, visibility, owner_id FROM documents "
        "WHERE index_version < 2 ORDER BY doc_id").fetchall())
    if not docs:
        print("Search index is already up to date.")
        return
    h = llm.health()
    if not h.get("ok") or not h.get("embed_present"):
        sys.exit("ERROR: start Ollama first (the embedding model is needed), then run this again.")
    print(f"Updating the search index of {len(docs)} document(s). You can stop and continue later.")
    t0, failed = time.perf_counter(), []
    for i, doc in enumerate(docs, start=1):
        try:
            n = reindex(doc)
            if i % 10 == 0 or i == len(docs) or n > 50:
                print(f"  [{i}/{len(docs)}] {doc['filename']}: {n} passage(s)", flush=True)
        except Exception as exc:
            failed.append(doc["filename"])
            print(f"  [{i}/{len(docs)}] ! {doc['filename']}: {(str(exc).splitlines() or ['error'])[0][:200]}", flush=True)
    print(f"Done in {(time.perf_counter() - t0) / 60:.1f} min. Failed: {len(failed)}")
    if failed:
        print("  Run this again to retry the failed ones; their old passages are still searchable.")
        sys.exit(1)


if __name__ == "__main__":
    main()
