"""Create roles, pgvector extension, schema, RLS policies and demo users.

Works with both database modes (DB_MODE in .env):
  neon  - cloud-hosted PostgreSQL for this prototype only (production runs on-premises).
          Uses the existing database (default "neondb") and the Neon owner role (default "neondb_owner").
  local - PostgreSQL installed on this machine; creates the database if needed.

Run once (re-running DELETES all data):   python -m database.setup
"""
import re
import sys
from pathlib import Path

import psycopg
from psycopg import sql

from backend.security import hash_password
from common import config

SCHEMAS = Path(__file__).resolve().parent / "schemas"


def load_schema(name: str) -> str:
    text = (SCHEMAS / name).read_text(encoding="utf-8")
    return text.replace("__APP_ROLE__", config.PG_APP_USER).replace("__EMBED_DIM__", str(config.EMBED_DIM))

PROTOTYPE_TABLES = ("case_records", "messages", "conversations", "audit_log", "chunks", "documents", "case_register", "sessions",
                    "user_department_access", "users", "departments")

DEPARTMENTS = [
    ("D01", "Crime Branch"),
    ("D02", "Cyber Cell"),
    ("D03", "Traffic Police"),
    ("HQ", "Headquarters - Principal Office"),
]
# username, full name, role, departments, active
USERS = [
    ("dept1", "Officer, Crime Branch", "department_user", ["D01"], True),
    ("dept2", "Officer, Cyber Cell", "department_user", ["D02"], True),
    ("dept3", "Officer, Traffic Police", "department_user", ["D03"], True),
    ("principal", "Principal Officer", "principal", ["D01", "D02", "D03", "HQ"], True),
    ("admin", "System Administrator (no content access)", "admin", [], True),
    ("disabled1", "Disabled test account", "department_user", ["D01"], False),
]


def fail(msg: str) -> None:
    print(f"\nERROR: {msg}")
    sys.exit(1)


def check_password(name: str, pw: str) -> None:
    """Neon requires strong passwords for roles created with SQL (about 60 bits of entropy)."""
    problems = []
    if len(pw) < 12:
        problems.append("at least 12 characters")
    if not (re.search(r"[a-z]", pw) and re.search(r"[A-Z]", pw) and re.search(r"\d", pw)
            and re.search(r"[^A-Za-z0-9]", pw)):
        problems.append("lowercase, uppercase, a number and a symbol")
    if re.search(r"(.)\1\1", pw):
        problems.append("no character repeated 3 times in a row")
    if problems:
        fail(f"{name} in .env is too weak. Use: " + "; ".join(problems) + ".")


def check_demo_password() -> None:
    if config.DEMO_PASSWORD in config.PUBLISHED_PASSWORDS or len(config.DEMO_PASSWORD) < 10:
        fail("Set your own DEMO_PASSWORD in .env (10 or more characters). The old default is printed in the public "
             "README, so it is no longer accepted.")


def main() -> None:
    check_demo_password()
    neon = config.DB_MODE == "neon"
    print(f"Database mode: {config.DB_MODE.upper()} - {config.DB_LOCATION}")
    if config.DB_URL_NOTE:
        print(f"  note: {config.DB_URL_NOTE}")
    if not config.PG_SUPERUSER_PASSWORD or config.PG_SUPERUSER_PASSWORD.startswith(("change-me", "<")):
        fail("Set DATABASE_URL (or PG_SUPERUSER_PASSWORD) in .env "
             + ("(the neondb_owner password from the Neon console)." if neon
                else "(the postgres password chosen when installing PostgreSQL)."))
    if neon and (config.PG_HOST in ("127.0.0.1", "localhost") or "<" in config.PG_HOST):
        fail("DB_MODE=neon but PG_HOST is local. Copy the host from your Neon connection string "
             "(looks like ep-xxxx-xxxx.<region>.aws.neon.tech).")
    if not config.OWNER_IS_ADMIN:
        check_password("PG_OWNER_PASSWORD", config.PG_OWNER_PASSWORD)
    check_password("PG_APP_PASSWORD", config.PG_APP_PASSWORD)

    admin_db = config.PG_DATABASE if neon else "postgres"
    print(f"Connecting to {config.PG_HOST}:{config.PG_PORT}/{admin_db} as {config.PG_SUPERUSER} "
          f"(sslmode={config.PG_SSLMODE}) ...")
    try:
        admin = psycopg.connect(config.dsn(config.PG_SUPERUSER, config.PG_SUPERUSER_PASSWORD, admin_db),
                                autocommit=True)
    except Exception as exc:
        fail(f"Cannot connect as {config.PG_SUPERUSER}: {exc}")

    with admin:
        print(f"  server: PostgreSQL {admin.execute('SHOW server_version').fetchone()[0]}")
        # Only LOGIN + PASSWORD are set. New roles get the safe defaults (NOSUPERUSER, NOBYPASSRLS,
        # NOCREATEDB, NOCREATEROLE). Naming those attributes in ALTER ROLE is refused on managed
        # PostgreSQL such as Neon (PostgreSQL 16+), so they are verified below instead of set.
        roles_to_manage = [(config.PG_APP_USER, config.PG_APP_PASSWORD)]
        if config.OWNER_IS_ADMIN:
            print(f"  owner role: using the admin role {config.PG_OWNER_USER} as table owner (not modified)")
        else:
            roles_to_manage.insert(0, (config.PG_OWNER_USER, config.PG_OWNER_PASSWORD))
        for role, pw in roles_to_manage:
            exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            verb = "ALTER" if exists else "CREATE"
            admin.execute(sql.SQL(f"{verb} ROLE {{}} WITH LOGIN PASSWORD {{}}").format(
                sql.Identifier(role), sql.Literal(pw)))
            attrs = admin.execute("SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb "
                                  "FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            if attrs[0] or attrs[1]:
                fail(f"Role {role} has SUPERUSER or BYPASSRLS. Drop it in the Neon console and run this again.")
            if role == config.PG_APP_USER and (attrs[2] or attrs[3]):
                fail(f"Role {role} can create roles/databases. Drop it in the Neon console and run this again.")
            print(f"  role {role}: {'password updated' if exists else 'created'} "
                  f"(no superuser, no RLS bypass)")

        if not neon:
            if not admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (config.PG_DATABASE,)).fetchone():
                admin.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
                    sql.Identifier(config.PG_DATABASE), sql.Identifier(config.PG_OWNER_USER)))
                print(f"  database {config.PG_DATABASE}: created")
            else:
                print(f"  database {config.PG_DATABASE}: exists")

        if not admin.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'").fetchone():
            fail("The pgvector extension is not available on this PostgreSQL server.")

    # extension + schema privileges, inside the application database
    with psycopg.connect(config.dsn(config.PG_SUPERUSER, config.PG_SUPERUSER_PASSWORD), autocommit=True) as db:
        db.execute("CREATE EXTENSION IF NOT EXISTS vector")
        ver = db.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()[0]
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}").format(
            sql.Identifier(config.PG_DATABASE), sql.Identifier(config.PG_OWNER_USER),
            sql.Identifier(config.PG_APP_USER)))
        if not config.OWNER_IS_ADMIN:
            db.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(sql.Identifier(config.PG_OWNER_USER)))
        db.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(config.PG_APP_USER)))
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        print(f"  pgvector {ver}: enabled")

        # Tables left by an earlier run may belong to a different owner role. Let the current owner
        # role act as that role so schema.sql can drop and recreate everything cleanly.
        old_owners = [r[0] for r in db.execute(
            "SELECT DISTINCT pg_get_userbyid(c.relowner) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname = ANY(%s) "
            "AND pg_get_userbyid(c.relowner) <> %s",
            (list(PROTOTYPE_TABLES), config.PG_OWNER_USER)).fetchall()]
        for old in old_owners:
            try:
                db.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(old), sql.Identifier(config.PG_OWNER_USER)))
                print(f"  earlier tables owned by {old}: {config.PG_OWNER_USER} can now replace them")
            except Exception as exc:
                fail(f"Existing prototype tables are owned by role '{old}' and cannot be replaced ({exc}). "
                     f"Open the Neon SQL editor and run:  DROP TABLE IF EXISTS {', '.join(PROTOTYPE_TABLES)} CASCADE;  "
                     "then run this script again.")

    with psycopg.connect(config.dsn(config.PG_OWNER_USER, config.PG_OWNER_PASSWORD)) as own:
        for name in ("01_core.sql", "02_chat.sql", "03_records.sql", "04_performance.sql", "05_security.sql"):
            own.execute(load_schema(name))
        with own.cursor() as cur:
            cur.executemany("INSERT INTO departments VALUES (%s, %s)", DEPARTMENTS)
        for username, name, role, depts, active in USERS:
            uid = own.execute(
                "INSERT INTO users (username, full_name, role, password_hash, active) "
                "VALUES (%s, %s, %s, %s, %s) RETURNING user_id",
                (username, name, role, hash_password(config.DEMO_PASSWORD), active)).fetchone()[0]
            if depts:
                with own.cursor() as cur:
                    cur.executemany("INSERT INTO user_department_access VALUES (%s, %s)", [(uid, d) for d in depts])
        own.commit()
    print("  schema, RLS policies and demo users: created")

    # prove the runtime role cannot bypass RLS
    with psycopg.connect(config.dsn(config.PG_APP_USER, config.PG_APP_PASSWORD)) as app:
        r = app.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user").fetchone()
        if r[0] or r[1]:
            fail("Runtime role has SUPERUSER or BYPASSRLS - RLS would not apply.")
        if app.execute("SELECT 1 FROM pg_roles WHERE rolname = 'neon_superuser'").fetchone():
            if app.execute("SELECT pg_has_role(current_user, 'neon_superuser', 'MEMBER')").fetchone()[0]:
                fail("Runtime role is a member of neon_superuser (it would bypass RLS). "
                     "Create it with SQL (this script), not in the Neon console.")
        n = app.execute("SELECT count(*) FROM documents").fetchone()[0]
        if n != 0:
            fail("Runtime role sees rows without an identity - RLS is not working.")
    print("  runtime role check: no SUPERUSER, no BYPASSRLS, not neon_superuser, sees 0 rows without identity")

    print("\nDone. Demo users (password from DEMO_PASSWORD in .env):")
    for username, name, role, depts, active in USERS:
        print(f"  {username:<10} {role:<16} {','.join(depts) or '-':<16} {'' if active else '(disabled)'}")


if __name__ == "__main__":
    main()
