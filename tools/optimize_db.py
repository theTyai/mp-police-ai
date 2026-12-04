"""Database health and speed-up tool.

  python -m tools.optimize_db                     report sizes, row counts and a recommendation; refresh statistics
  python -m tools.optimize_db --vector-index      build the approximate vector index (HNSW, half precision)
  python -m tools.optimize_db --drop-vector-index remove it again

Why an index is optional: without it, each document question compares the query vector with EVERY chunk
(exact search). That is accurate and fast enough below roughly 50,000 chunks. Above that, an HNSW index
answers in milliseconds, but it needs storage (about 2.5 KB per chunk at half precision), and Neon's free
plan has a small storage limit. This tool checks the space first.

After building the index, set VECTOR_INDEX=hnsw in .env and restart the API.
"""
import argparse
import sys

import psycopg

from common import config

INDEX_NAME = "chunks_embedding_hnsw"
BYTES_PER_CHUNK = 2600          # half-precision 1024-dim vector + HNSW graph links, measured approximately


def _mb(n: int | None) -> str:
    return f"{(n or 0) / 1024 / 1024:,.1f} MB"


def report(conn) -> dict:
    db_size = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    print(f"Database: {config.DB_LOCATION}")
    print(f"Total size: {_mb(db_size)} (limit set in .env: {config.get('DB_STORAGE_LIMIT_MB', '512')} MB)\n")
    print(f"{'table':<16}{'rows':>12}{'size':>14}")
    sizes = {}
    for t in ("documents", "chunks", "case_records", "case_register", "conversations", "messages", "audit_log"):
        if not conn.execute("SELECT to_regclass(%s) IS NOT NULL", (f"public.{t}",)).fetchone()[0]:
            continue
        rows = conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        size = conn.execute("SELECT pg_total_relation_size(%s)", (t,)).fetchone()[0]
        sizes[t] = rows
        print(f"{t:<16}{rows:>12,}{_mb(size):>14}")
    has_index = conn.execute("SELECT to_regclass(%s) IS NOT NULL", (f"public.{INDEX_NAME}",)).fetchone()[0]
    print(f"\nVector index ({INDEX_NAME}): {'present' if has_index else 'not created'}; "
          f"VECTOR_INDEX in .env: {config.VECTOR_INDEX}")
    chunks = sizes.get("chunks", 0)
    if not has_index and chunks > 50_000:
        print(f"Recommendation: {chunks:,} chunks - an HNSW index will make document questions much faster. "
              "Run: python -m tools.optimize_db --vector-index")
    elif has_index and config.VECTOR_INDEX != "hnsw":
        print("Recommendation: the index exists but is not used. Set VECTOR_INDEX=hnsw in .env and restart the API.")
    elif not has_index and config.VECTOR_INDEX == "hnsw":
        print("WARNING: VECTOR_INDEX=hnsw but the index does not exist; searches fall back to slow scans. "
              "Build it or set VECTOR_INDEX=exact.")
    else:
        print("Recommendation: nothing to change.")
    return {"db_size": db_size, "chunks": chunks, "has_index": has_index}


def build_index(conn, info: dict, force: bool) -> None:
    if info["has_index"]:
        print("The vector index already exists.")
        return
    need = info["chunks"] * BYTES_PER_CHUNK
    limit = int(config.get("DB_STORAGE_LIMIT_MB", "512")) * 1024 * 1024
    free = limit - info["db_size"]
    print(f"\nEstimated index size: {_mb(need)}; free space under the limit: {_mb(free)}")
    if need > free * 0.8 and not force:
        sys.exit("Not enough room under DB_STORAGE_LIMIT_MB. Free space, raise the limit in .env if your plan "
                 "allows more, or run again with --force.")
    print("Building (this can take several minutes on a small cloud database)...")
    conn.execute("SET maintenance_work_mem = '128MB'")
    conn.execute(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {INDEX_NAME} ON chunks "
                 f"USING hnsw ((embedding::halfvec({config.EMBED_DIM})) halfvec_cosine_ops) "
                 "WITH (m = 16, ef_construction = 64)")
    print("Done. Now set VECTOR_INDEX=hnsw in .env and restart the API (scripts\\5_start_api.bat).")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vector-index", action="store_true", help="build the HNSW vector index")
    ap.add_argument("--drop-vector-index", action="store_true", help="remove the HNSW vector index")
    ap.add_argument("--force", action="store_true", help="build even if the size check fails")
    args = ap.parse_args()
    try:
        with psycopg.connect(config.dsn(config.PG_OWNER_USER, config.PG_OWNER_PASSWORD), autocommit=True) as conn:
            info = report(conn)
            for t in ("chunks", "case_records", "documents"):
                conn.execute(f"ANALYZE {t}")
            print("Statistics refreshed (ANALYZE).")
            if args.drop_vector_index:
                conn.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {INDEX_NAME}")
                print("Vector index removed. Set VECTOR_INDEX=exact in .env.")
            elif args.vector_index:
                build_index(conn, info, args.force)
    except psycopg.Error as exc:
        sys.exit(f"ERROR: {str(exc).splitlines()[0]}")


if __name__ == "__main__":
    main()
