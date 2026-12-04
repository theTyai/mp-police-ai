"""Interactive .env setup: asks for the Neon connection string and storage credential, generates strong
passwords for the two app roles, writes .env and tests both connections.

Run:  1b_configure_env.bat   (or: .venv\\Scripts\\python -m tools.configure_env)
Secrets are typed/pasted into hidden prompts and written only to .env on this computer.
"""
import getpass
import re
import secrets
import string
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
TEMPLATE = r"""# Prototype settings, written by 1b_configure_env.bat. KEEP THIS FILE PRIVATE (credentials).
#
# HOSTING STATEMENT
#   For this prototype the PostgreSQL + pgvector database and the original-file storage are
#   cloud-hosted on Neon.
#   Production runs fully on-premises. Only synthetic data is used in the prototype.
#   The AI model, embeddings, OCR, backend and UI all run on this laptop.

# --- Database mode: neon (cloud, prototype only) | local (PostgreSQL on this machine) ---
DB_MODE=neon

# --- Neon database ---
# Paste the connection string from Neon console > Connect, exactly as shown (quotes are fine).
# The "-pooler" host is converted to the direct host automatically.
DATABASE_URL='postgresql://neondb_owner:<password>@ep-weathered-grass-bi7e09ru-pooler.c-5.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require'
# (Instead of DATABASE_URL you can set PG_HOST, PG_PORT, PG_DATABASE, PG_SSLMODE,
#  PG_CHANNEL_BINDING, PG_SUPERUSER and PG_SUPERUSER_PASSWORD separately.)

# --- Neon Object Storage for original files (S3-compatible) ---
# Neon console > Storage: generate a credential and paste the key ID and secret below.
AWS_ENDPOINT_URL_S3="https://br-broad-boat-bid8szy4.storage.c-5.ap-southeast-1.aws.neon.tech"
AWS_ACCESS_KEY_ID="<nak_live_...>"
AWS_SECRET_ACCESS_KEY="<nsk_live_...>"
AWS_REGION="ap-southeast-1"
S3_BUCKET=mp-police-originals
# STORAGE_MODE=s3 when AWS_ENDPOINT_URL_S3 is set, otherwise local. Force with STORAGE_MODE=local.

# Two roles created by setup_db.py. Neon needs strong passwords: 12+ characters with
# lowercase, uppercase, a number and a symbol, no character repeated 3 times. CHANGE THESE.
# Owner role: creates tables, used by ingestion (table owner, so not filtered by RLS)
PG_OWNER_USER=mp_owner
PG_OWNER_PASSWORD=Own3r#Prototype-Change
# Runtime role: used by the API. Not the table owner, no BYPASSRLS -> RLS always applies
PG_APP_USER=mp_app
PG_APP_PASSWORD=Run7ime#Prototype-Change

# --- For DB_MODE=local instead: remove DATABASE_URL and the AWS_* lines, then set: ---
# DB_MODE=local
# STORAGE_MODE=local
# PG_HOST=127.0.0.1
# PG_DATABASE=mp_ai
# PG_SSLMODE=prefer
# PG_CHANNEL_BINDING=
# PG_SUPERUSER=postgres
# PG_SUPERUSER_PASSWORD=<postgres password>

# --- Ollama (local, on this laptop) ---
OLLAMA_URL=http://127.0.0.1:11434
LLM_MODEL=qwen3.5:4b
EMBED_MODEL=bge-m3
EMBED_DIM=1024
LLM_NUM_CTX=8192
LLM_TEMPERATURE=0.1

# --- OCR (local) ---
TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
OCR_LANGS=eng+hin

# --- Retrieval ---
TOP_K=6
MIN_VECTOR_SIM=0.45
CHUNK_CHARS=1200
CHUNK_OVERLAP=200

# --- App (local) ---
API_HOST=127.0.0.1
API_PORT=8000
API_URL=http://127.0.0.1:8000
DEMO_PASSWORD=Demo@2026
SESSION_HOURS=8
"""
DEFAULT_ROLE_PASSWORDS = {"Own3r#Prototype-Change", "Run7ime#Prototype-Change", ""}
KEY_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


def parse_env(path: Path) -> dict:
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = KEY_RE.match(line)
            if m and not line.lstrip().startswith("#"):
                v = m.group(2).strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                    v = v[1:-1]
                values[m.group(1)] = v
    return values


def strong_password() -> str:
    alphabet = string.ascii_letters + string.digits + "#%+-_@"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(22))
        if (re.search("[a-z]", pw) and re.search("[A-Z]", pw) and re.search(r"\d", pw)
                and re.search("[^A-Za-z0-9]", pw) and not re.search(r"(.)\1\1", pw)):
            return pw


def ask_secret(prompt: str) -> str:
    print(prompt)
    print("  (input is hidden: paste with right-click or Ctrl+V, then press Enter)")
    return getpass.getpass("  > ").strip().strip("'\"")


def main() -> None:
    print("=== MP Police Private AI - .env setup ===")
    print("Database and file storage are cloud-hosted on Neon for this prototype only; production runs on-premises.\n")
    old = parse_env(ENV)
    if ENV.exists():
        ans = input("An existing .env will be replaced (your other settings are kept). Continue? [Y/n]: ")
        if ans.strip().lower() in ("n", "no"):
            sys.exit("Cancelled - .env not changed.")
    template = TEMPLATE
    new: dict[str, str] = {}

    # ---- database
    while True:
        url = ask_secret("1) Paste the Neon connection string (starts with postgresql://):")
        u = urlparse(url)
        if u.scheme in ("postgresql", "postgres") and u.hostname and u.username and u.password:
            break
        print("  That does not look like a full connection string with user and password. Try again.\n")
    print(f"  OK: user '{unquote(u.username)}', host '{u.hostname}', database '{u.path.lstrip('/')}', "
          f"password {len(unquote(u.password))} characters")
    new["DATABASE_URL"] = url
    new["DB_MODE"] = "neon"

    # ---- storage
    print("\n2) Neon Object Storage for original files (press Enter on the endpoint to skip and store files locally)")
    default_ep = old.get("AWS_ENDPOINT_URL_S3") or re.search(r'AWS_ENDPOINT_URL_S3="([^"]*)"', TEMPLATE).group(1)
    ep = input(f"  Storage endpoint [{default_ep}]: ").strip().strip("'\"") or default_ep
    if ep and not ep.startswith("<"):
        key_id = input("  Access key ID (nak_live_...): ").strip().strip("'\"")
        secret = ask_secret("  Secret access key (nsk_live_...):")
        region = input("  Region [ap-southeast-1]: ").strip().strip("'\"") or "ap-southeast-1"
        if not key_id.startswith("nak_") or not secret.startswith("nsk_"):
            print("  WARNING: key ID should start with nak_ and the secret with nsk_ (check the Neon console).")
        new.update(AWS_ENDPOINT_URL_S3=ep, AWS_ACCESS_KEY_ID=key_id, AWS_SECRET_ACCESS_KEY=secret,
                   AWS_REGION=region, STORAGE_MODE="s3")
    else:
        new["STORAGE_MODE"] = "local"
        print("  Skipped: original files will be stored in data/originals on this laptop.")

    # ---- role passwords
    for key in ("PG_OWNER_PASSWORD", "PG_APP_PASSWORD"):
        if old.get(key, "") in DEFAULT_ROLE_PASSWORDS:
            new[key] = strong_password()
    if "PG_OWNER_PASSWORD" in new or "PG_APP_PASSWORD" in new:
        print("\n3) Generated strong passwords for the mp_owner / mp_app database roles (saved in .env).")

    # ---- build .env from the template, keeping the user's other custom values
    secret_keys = {"DATABASE_URL", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_ENDPOINT_URL_S3", "AWS_REGION"}
    out_lines, written = [], set()
    for line in template.splitlines():
        m = KEY_RE.match(line)
        if not m or line.lstrip().startswith("#"):
            out_lines.append(line)
            continue
        key = m.group(1)
        if key in new:
            value = new[key]
        elif key in old and key not in secret_keys and key != "STORAGE_MODE":
            value = old[key]
        elif key in secret_keys and new.get("STORAGE_MODE") == "local" and key.startswith("AWS_"):
            out_lines.append("# " + line)  # storage skipped: leave the AWS lines commented out
            continue
        else:
            value = m.group(2).strip().strip("'\"")
        quoted = f"'{value}'" if key in secret_keys else value
        out_lines.append(f"{key}={quoted}")
        written.add(key)
    for key in ("STORAGE_MODE",):  # not an active line in the template
        if key in new and key not in written:
            out_lines.append(f"{key}={new[key]}")
    for key in ("PG_OWNER_PASSWORD", "PG_APP_PASSWORD", "DEMO_PASSWORD", "LLM_MODEL", "TESSERACT_CMD"):
        if key not in written and key in old:
            out_lines.append(f"{key}={old[key]}")

    ENV.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    print(f"Wrote {ENV}")

    # ---- test connections with the new settings
    print("\nTesting connections ...")
    import importlib
    import os
    for k in list(os.environ):
        if k.startswith(("PG_", "AWS_")) or k in ("DATABASE_URL", "DB_MODE", "STORAGE_MODE", "S3_BUCKET"):
            os.environ.pop(k)
    from common import config
    importlib.reload(config)
    ok = True
    try:
        import psycopg
        with psycopg.connect(config.dsn(config.PG_SUPERUSER, config.PG_SUPERUSER_PASSWORD)) as c:
            ver = c.execute("SHOW server_version").fetchone()[0]
        print(f"  [OK] Neon PostgreSQL {ver} at {config.PG_HOST}")
        if config.DB_URL_NOTE:
            print(f"       note: {config.DB_URL_NOTE}")
    except Exception as exc:
        ok = False
        print(f"  [FAILED] database: {str(exc).splitlines()[0]}")
        print("           If the password was reset in Neon, copy the NEW connection string and run this again.")
    if config.STORAGE_MODE == "s3":
        try:
            from common import storage
            importlib.reload(storage)
            storage._s3().list_buckets()
            print(f"  [OK] Neon Object Storage at {config.AWS_ENDPOINT_URL_S3}")
        except Exception as exc:
            ok = False
            print(f"  [FAILED] storage: {str(exc).splitlines()[0]}")
    print("\nDone. Next: 0_check_prereqs.bat, then 2_setup_database.bat." if ok
          else "\nFix the FAILED item(s) and run 1b_configure_env.bat again.")


if __name__ == "__main__":
    main()
