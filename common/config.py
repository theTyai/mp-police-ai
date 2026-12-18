"""Loads settings from the .env file in the project root (no external packages)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SAMPLE_DIR = DATA_DIR / "sample_docs"
ORIGINALS_DIR = DATA_DIR / "originals"
DB_SEED_DIR = DATA_DIR / "db_seed"
EVIDENCE_DIR = ROOT / "evidence"


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]          # DATABASE_URL='...'  /  AWS_REGION="..."
        # .env wins over existing environment variables, so stray system-wide AWS_* or PG* values
        # (for example from an AWS CLI setup) can never be used by accident.
        os.environ[key] = value


_load_env(ROOT / ".env")


def get(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


# DB_MODE: "neon" = cloud-hosted PostgreSQL for this prototype only; "local" = PostgreSQL on this machine.
# Production is planned fully on-premises; only the database location changes between the two modes.
DB_MODE = get("DB_MODE", "neon").lower()
if DB_MODE not in ("neon", "local"):
    raise SystemExit("DB_MODE in .env must be 'neon' or 'local'")
PG_SSLMODE = get("PG_SSLMODE", "require" if DB_MODE == "neon" else "prefer")
# Neon recommends channel_binding=require (SCRAM channel binding over TLS). Leave empty for local.
PG_CHANNEL_BINDING = get("PG_CHANNEL_BINDING", "")
DB_LOCATION = ("Neon cloud PostgreSQL (prototype only - production runs on-premises)"
               if DB_MODE == "neon" else "Local PostgreSQL on this machine")

PG_HOST = get("PG_HOST", "127.0.0.1")
PG_PORT = int(get("PG_PORT", "5432"))
PG_DATABASE = get("PG_DATABASE", "neondb" if DB_MODE == "neon" else "mp_ai")
# Admin role used only by setup_db.py: "neondb_owner" on Neon, "postgres" locally
PG_SUPERUSER = get("PG_SUPERUSER", "neondb_owner" if DB_MODE == "neon" else "postgres")
PG_SUPERUSER_PASSWORD = get("PG_SUPERUSER_PASSWORD")
# DATABASE_URL (Neon "Connect" string) overrides PG_HOST/PORT/DATABASE/SUPERUSER/PASSWORD/SSL settings.
DATABASE_URL = get("DATABASE_URL")
DB_URL_NOTE = ""
if DATABASE_URL:
    from urllib.parse import parse_qs, unquote, urlparse
    _u = urlparse(DATABASE_URL)
    if _u.scheme not in ("postgresql", "postgres"):
        raise SystemExit("DATABASE_URL must start with postgresql://")
    PG_HOST = _u.hostname or PG_HOST
    PG_PORT = _u.port or 5432
    PG_DATABASE = (_u.path or "/").lstrip("/") or PG_DATABASE
    PG_SUPERUSER = unquote(_u.username or PG_SUPERUSER)
    PG_SUPERUSER_PASSWORD = unquote(_u.password or "")
    _q_params = {k: v[0] for k, v in parse_qs(_u.query).items()}
    PG_SSLMODE = _q_params.get("sslmode", PG_SSLMODE)
    PG_CHANNEL_BINDING = _q_params.get("channel_binding", PG_CHANNEL_BINDING)
# Neon's "-pooler" host is PgBouncer in transaction mode. The prototype uses the DIRECT host:
# setup DDL, per-transaction identity and psycopg's prepared statements are all simplest there.
if "-pooler." in PG_HOST and get("NEON_USE_POOLER", "false").lower() != "true":
    PG_HOST = PG_HOST.replace("-pooler.", ".", 1)
    DB_URL_NOTE = "Neon pooled host converted to the direct host (set NEON_USE_POOLER=true to keep it)."

PG_OWNER_USER = get("PG_OWNER_USER", "mp_owner")
PG_OWNER_PASSWORD = get("PG_OWNER_PASSWORD")
PG_APP_USER = get("PG_APP_USER", "mp_app")
PG_APP_PASSWORD = get("PG_APP_PASSWORD")
# If the owner role is the database admin itself (e.g. PG_OWNER_USER=neondb_owner), use the admin password.
OWNER_IS_ADMIN = PG_OWNER_USER == PG_SUPERUSER
if OWNER_IS_ADMIN:
    PG_OWNER_PASSWORD = PG_SUPERUSER_PASSWORD
if PG_APP_USER in (PG_SUPERUSER, PG_OWNER_USER):
    raise SystemExit(f"PG_APP_USER in .env must be its own role (for example mp_app), not '{PG_APP_USER}': "
                     "the API role must not own the tables or be an admin, or row-level security would not apply.")

# Original files: "s3" = Neon Object Storage (cloud, prototype only), "local" = data/originals on this laptop.
AWS_ENDPOINT_URL_S3 = get("AWS_ENDPOINT_URL_S3")
AWS_ACCESS_KEY_ID = get("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = get("AWS_SECRET_ACCESS_KEY")
AWS_REGION = get("AWS_REGION", "us-east-1")
S3_BUCKET = get("S3_BUCKET", "mp-police-originals")
STORAGE_MODE = get("STORAGE_MODE", "s3" if AWS_ENDPOINT_URL_S3 else "local").lower()
if STORAGE_MODE not in ("s3", "local"):
    raise SystemExit("STORAGE_MODE in .env must be 's3' or 'local'")
STORAGE_LOCATION = (f"Neon Object Storage bucket '{S3_BUCKET}' (prototype only - production runs on-premises)"
                    if STORAGE_MODE == "s3" else "Local folder data/originals on this machine")

OLLAMA_URL = get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
LLM_MODEL = get("LLM_MODEL", "qwen3.5:4b")
EMBED_MODEL = get("EMBED_MODEL", "bge-m3")
EMBED_DIM = int(get("EMBED_DIM", "1024"))
LLM_NUM_CTX = int(get("LLM_NUM_CTX", "8192"))      # instructions + history + passages + answer must all fit in this
LLM_MAX_TOKENS = int(get("LLM_MAX_TOKENS", "1000"))  # cap answer length so generation time is predictable
LLM_TIMEOUT = int(get("LLM_TIMEOUT", "240"))        # seconds before an answer is abandoned with a clear error
LLM_KEEP_ALIVE = get("LLM_KEEP_ALIVE", "24h")       # keep both models in the GPU between questions (reloading costs ~10 s each)
LLM_TEMPERATURE = float(get("LLM_TEMPERATURE", "0.1"))

TESSERACT_CMD = get("TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
OCR_LANGS = get("OCR_LANGS", "eng+hin")
OCR_DPI = int(get("OCR_DPI", "200"))              # render scanned PDF pages at this resolution for OCR
OCR_MAX_SIDE = int(get("OCR_MAX_SIDE", "2400"))   # larger images are scaled down before OCR (much faster)
# Project-local language data (created by tools/install_hindi_ocr.py) is used when present.
_local_tessdata = ROOT / "tessdata"
TESSDATA_DIR = get("TESSDATA_DIR", str(_local_tessdata) if (_local_tessdata / "hin.traineddata").exists() else "")

TOP_K = int(get("TOP_K", "6"))
# "last 2 months" etc. count back from: "latest_record" (newest case date in scope; prototype default because the
# synthetic data ends in 2025) or "today" (use this with live data).
RELATIVE_DATES_FROM = get("RELATIVE_DATES_FROM", "latest_record").lower()
if RELATIVE_DATES_FROM not in ("latest_record", "today"):
    raise SystemExit("RELATIVE_DATES_FROM in .env must be 'latest_record' or 'today'")
# Questions answered by the model at the same time. One GPU answers one question fastest; others wait their turn.
LLM_MAX_CONCURRENT = max(1, int(get("LLM_MAX_CONCURRENT", "1")))
# Vector search: "exact" (scan every chunk, best for < ~50k chunks) or "hnsw" (approximate index, see tools/optimize_db.py)
VECTOR_INDEX = get("VECTOR_INDEX", "exact").lower()
MIN_VECTOR_SIM = float(get("MIN_VECTOR_SIM", "0.45"))
CHUNK_CHARS = int(get("CHUNK_CHARS", "1200"))
CHUNK_OVERLAP = int(get("CHUNK_OVERLAP", "200"))

API_HOST = get("API_HOST", "127.0.0.1")
API_PORT = int(get("API_PORT", "8000"))
API_URL = get("API_URL", "http://127.0.0.1:8000").rstrip("/")
DEMO_PASSWORD = get("DEMO_PASSWORD")
PUBLISHED_PASSWORDS = ("", "Demo@2026")           # printed in old versions of the public README: never acceptable
SESSION_HOURS = int(get("SESSION_HOURS", "8"))


def drop_admin_credentials() -> None:
    """Forget the owner and admin database passwords. The API calls this at startup: it only needs the restricted
    runtime role, so a bug in the API cannot use a role that row-level security does not apply to."""
    global PG_SUPERUSER_PASSWORD, PG_OWNER_PASSWORD, DATABASE_URL
    PG_SUPERUSER_PASSWORD = PG_OWNER_PASSWORD = DATABASE_URL = ""
    for key in ("PG_SUPERUSER_PASSWORD", "PG_OWNER_PASSWORD", "DATABASE_URL", "PGPASSWORD"):
        os.environ.pop(key, None)


def _q(value) -> str:
    """Quote a libpq connection-string value (passwords may contain spaces, quotes, = or \\)."""
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def dsn(user: str, password: str, database: str | None = None) -> str:
    db = database or PG_DATABASE
    parts = {"host": PG_HOST, "port": PG_PORT, "dbname": db, "user": user, "password": password,
             "sslmode": PG_SSLMODE, "connect_timeout": 15, "application_name": "mp_police_ai"}
    if PG_CHANNEL_BINDING:
        parts["channel_binding"] = PG_CHANNEL_BINDING
    return " ".join(f"{k}={_q(v)}" for k, v in parts.items())
