"""Upgrade an existing database WITHOUT deleting anything.

Adds (if missing) the chat-history tables, the structured case_records table with their RLS policies,
and the performance indexes.
Then fill case_records from existing spreadsheets with:  python -m preprocessing.backfill_records

  python -m database.migrate      (safe to run many times)
"""
import sys

import psycopg

from common import config

from .setup import load_schema


def main() -> None:
    print(f"Database: {config.DB_LOCATION}")
    try:
        with psycopg.connect(config.dsn(config.PG_OWNER_USER, config.PG_OWNER_PASSWORD)) as conn:
            if not conn.execute("SELECT to_regclass('public.users') IS NOT NULL").fetchone()[0]:
                sys.exit("The base tables do not exist yet. Run scripts\\2_setup_database.bat first.")
            for name in ("02_chat.sql", "03_records.sql", "04_performance.sql", "05_security.sql"):
                conn.execute(load_schema(name))
                print(f"  applied {name}")
            conn.commit()
            n_docs = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
            n_conv = conn.execute("SELECT count(*) FROM conversations").fetchone()[0]
            n_rec = conn.execute("SELECT count(*) FROM case_records").fetchone()[0]
    except psycopg.Error as exc:
        sys.exit(f"ERROR: {str(exc).splitlines()[0]}")
    print(f"  kept: {n_docs} documents, {n_conv} conversations; case_records rows: {n_rec}")


if __name__ == "__main__":
    main()
