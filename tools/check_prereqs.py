"""Check that everything the prototype needs is installed and reachable."""
import importlib
import shutil
import subprocess
import sys
from pathlib import Path

from common import config  # noqa: E402

ok_all = True
warnings = 0


def check(name: str, ok: bool, hint: str = ""):
    global ok_all
    ok_all &= ok
    print(f"  [{'OK' if ok else 'MISSING'}] {name}" + ("" if ok else f"  -> {hint}"))


def warn(name: str, ok: bool, hint: str = ""):
    """Optional item: reported, but does not block the prototype."""
    global warnings
    warnings += 0 if ok else 1
    print(f"  [{'OK' if ok else 'WARN'}] {name}" + ("" if ok else f"  -> {hint}"))


print("Python")
check(f"Python {sys.version.split()[0]} (3.10+ needed)", sys.version_info >= (3, 10), "install Python 3.11 or 3.12")
for mod, pkg in [("fastapi", "fastapi"), ("uvicorn", "uvicorn"), ("psycopg", "psycopg[binary]"),
                 ("pymupdf", "pymupdf"), ("docx", "python-docx"), ("pptx", "python-pptx"),
                 ("openpyxl", "openpyxl"), ("pandas", "pandas"), ("pytesseract", "pytesseract"),
                 ("reportlab", "reportlab"), ("PIL", "pillow"), ("psutil", "psutil"), ("requests", "requests"), ("boto3", "boto3"),
                 ("psycopg_pool", "psycopg-pool")]:
    try:
        importlib.import_module(mod)
        check(pkg, True)
    except ImportError:
        check(pkg, False, "run scripts\\1_install.bat")

print("\nTesseract OCR")
exe = config.TESSERACT_CMD if Path(config.TESSERACT_CMD).exists() else shutil.which("tesseract")
check(f"tesseract executable ({exe or config.TESSERACT_CMD})", bool(exe),
      "install from https://github.com/UB-Mannheim/tesseract/wiki and tick Hindi; or fix TESSERACT_CMD in .env")
if exe:
    cmd = [exe, "--list-langs"] + (["--tessdata-dir", config.TESSDATA_DIR] if config.TESSDATA_DIR else [])
    langs = subprocess.run(cmd, capture_output=True, text=True).stdout.split()
    if config.TESSDATA_DIR:
        print(f"  using project language data: {config.TESSDATA_DIR}")
    check("English language data (eng)", "eng" in langs, "reinstall Tesseract")
    warn("Hindi language data (hin) - needed only for OCR of scanned Hindi pages", "hin" in langs,
         "run scripts\\1c_install_hindi_ocr.bat (no admin needed)")

print("\nOllama")
from common import llm as ollama_client  # noqa: E402
h = ollama_client.health()
check(f"Ollama server at {config.OLLAMA_URL}", h.get("ok", False), "start the Ollama app or run: ollama serve")
if h.get("ok"):
    check(f"LLM model {config.LLM_MODEL}", h["llm_present"], f"ollama pull {config.LLM_MODEL}")
    check(f"embedding model {config.EMBED_MODEL}", h["embed_present"], f"ollama pull {config.EMBED_MODEL}")

print(f"\nDatabase ({config.DB_MODE}): {config.DB_LOCATION}")
if config.DB_URL_NOTE:
    print(f"  note: {config.DB_URL_NOTE}")
pw = config.PG_SUPERUSER_PASSWORD or ""
if not pw or pw.startswith(("change-me", "<")):
    check("database password set in .env", False,
          "run scripts\\1b_configure_env.bat and paste your Neon connection string")
else:
  try:
      import psycopg
      admin_db = config.PG_DATABASE if config.DB_MODE == "neon" else "postgres"
      with psycopg.connect(config.dsn(config.PG_SUPERUSER, config.PG_SUPERUSER_PASSWORD, admin_db)) as c:
          ver = c.execute("SHOW server_version").fetchone()[0]
          check(f"PostgreSQL {ver} at {config.PG_HOST} reachable as {config.PG_SUPERUSER}", True)
          # Neon's proxy terminates TLS, so server-side pg_stat_ssl cannot see it: ask the client side.
          tls = bool(c.pgconn.ssl_in_use)
          if config.DB_MODE == "neon":
              cb = f", channel binding {config.PG_CHANNEL_BINDING}" if config.PG_CHANNEL_BINDING else ""
              check(f"connection is encrypted (TLS, sslmode {config.PG_SSLMODE}{cb})", tls,
                    "the connection string must contain sslmode=require")
          vec = c.execute("SELECT default_version FROM pg_available_extensions WHERE name='vector'").fetchone()
          check(f"pgvector extension available{(' (' + vec[0] + ')') if vec else ''}", bool(vec),
                "Neon includes pgvector; for local PostgreSQL install pgvector (README)")
          roles = {r[0] for r in c.execute("SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)",
                                            ([config.PG_OWNER_USER, config.PG_APP_USER],)).fetchall()}
      if not roles:
          warn("prototype database roles created", False, "not yet - run scripts\\2_setup_database.bat next")
      for role, rpw in ((config.PG_OWNER_USER, config.PG_OWNER_PASSWORD), (config.PG_APP_USER, config.PG_APP_PASSWORD)):
          if role not in roles:
              continue
          try:
              with psycopg.connect(config.dsn(role, rpw)) as rc:
                  rc.execute("SELECT 1")
              check(f"role {role} can log in with the password in .env", True)
          except Exception as rexc:
              hint = ("password in .env does not match the database: run scripts\\2_setup_database.bat (then 3 and 4)"
                      if "password authentication failed" in str(rexc) else str(rexc).splitlines()[0][:150])
              check(f"role {role} can log in with the password in .env", False, hint)
  except Exception as exc:
      first = str(exc).strip().splitlines()[0][:200]
      if "password authentication failed" in str(exc):
          hint = "wrong password: run scripts\\1b_configure_env.bat and paste the CURRENT connection string from Neon"
      elif config.DB_MODE == "neon":
          hint = "check the connection string (scripts\\1b_configure_env.bat) and your internet connection"
      else:
          hint = "check PG_SUPERUSER_PASSWORD and that the PostgreSQL service runs"
      check("database connection", False, f"{first} -> {hint}")

print(f"\nOriginal file storage ({config.STORAGE_MODE}): {config.STORAGE_LOCATION}")
if config.DB_MODE == "neon" and config.STORAGE_MODE == "local":
    warn("Neon Object Storage configured", False,
         "originals are kept on this laptop; run scripts\\1b_configure_env.bat to add the Neon storage credential")
for key, default in (("PG_OWNER_PASSWORD", "Own3r#Prototype-Change"), ("PG_APP_PASSWORD", "Run7ime#Prototype-Change")):
    if getattr(config, key) == default and not (key == "PG_OWNER_PASSWORD" and config.OWNER_IS_ADMIN):
        warn(f"{key} changed from the example value", False, "run scripts\\1b_configure_env.bat (generates strong passwords)")
try:
    from common import storage
    if config.STORAGE_MODE == "s3":
        storage._s3().list_buckets()
        check(f"Neon Object Storage reachable at {config.AWS_ENDPOINT_URL_S3}", True)
        check(f"bucket '{config.S3_BUCKET}' ready ({storage.ensure_ready()})", True)
    else:
        check(f"local storage folder ({storage.ensure_ready()})", True)
except Exception as exc:
    check("file storage", False, f"{exc}. Check AWS_ENDPOINT_URL_S3 / AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY in .env")

if ok_all:
    print("\nAll required prerequisites OK." + (f" {warnings} optional warning(s) above." if warnings else ""))
else:
    print("\nFix the MISSING items above, then run this check again.")
sys.exit(0 if ok_all else 1)
