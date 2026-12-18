"""MP Police Sahayak - backend entry point.

Run:  python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
Serves the API under /api and the web interface (frontend/) at http://127.0.0.1:8000
"""
import threading

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from common import config, errors, llm

config.drop_admin_credentials()      # the API only ever needs the restricted runtime role

from .api import admin, analytics, auth, chat, documents, records  # noqa: E402
from .retrieval import query_router  # noqa: E402

app = FastAPI(title="MP Police Sahayak (prototype)", docs_url=None, redoc_url=None, openapi_url=None)
for module in (auth, chat, documents, records, analytics, admin):
    app.include_router(module.router)


# ---------- startup: one clear message instead of endless retries ----------
@app.on_event("startup")
def startup_checks():
    try:
        with psycopg.connect(config.dsn(config.PG_APP_USER, config.PG_APP_PASSWORD)) as conn:
            conn.execute("SELECT 1")
            has_records = conn.execute("SELECT to_regclass('public.case_records') IS NOT NULL").fetchone()[0]
            has_hnsw = conn.execute("SELECT to_regclass('public.chunks_embedding_hnsw') IS NOT NULL").fetchone()[0]
        print(f"[startup] database OK: {config.DB_LOCATION}")
        if not has_records:
            print("[startup] WARNING: case_records table missing - run scripts\\2b_upgrade_database.bat")
        if config.VECTOR_INDEX == "hnsw" and not has_hnsw:
            print("[startup] WARNING: VECTOR_INDEX=hnsw but the index is missing - run "
                  "python -m tools.optimize_db --vector-index, or set VECTOR_INDEX=exact")
    except Exception as exc:
        msg = str(exc)
        print("\n" + "=" * 78)
        if "password authentication failed" in msg:
            print(f"[startup] The database rejected the '{config.PG_APP_USER}' password from .env.")
            print("          FIX: close this window, run scripts\\2_setup_database.bat (new install) or")
            print("          scripts\\1b_configure_env.bat + scripts\\2_setup_database.bat, then start again.")
        elif "does not exist" in msg and "role" in msg:
            print(f"[startup] Database role '{config.PG_APP_USER}' does not exist yet. FIX: run scripts\\2_setup_database.bat.")
        else:
            print(f"[startup] Cannot reach the database: {msg.splitlines()[0][:200]}")
            print("          FIX: check your internet connection and run scripts\\0_check_prereqs.bat.")
        print("=" * 78 + "\n")
        raise SystemExit(1)
    if config.DEMO_PASSWORD in config.PUBLISHED_PASSWORDS:
        print("[startup] WARNING: the accounts may still use the password printed in the public README. "
              "Run scripts\\2c_change_passwords.bat.")
    _check_question_router()
    print(f"[startup] loading {config.LLM_MODEL} in the background ...", flush=True)
    threading.Thread(target=llm.warm_up, daemon=True).start()


def _check_question_router():
    """Route one sample question (no database, no model), so a broken router shows now, not at the first question."""
    try:
        query_router.understand("Bhopal mein pichhle 2 mahine ke pending chori cases kitne hain?", [], {})
        print("[startup] question router OK")
    except Exception as exc:
        errors.report("startup", exc, "routing a sample question (chat will fail until this is fixed)")


# ---------- hardening ----------
@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Content-Security-Policy"] = "default-src 'none'"
    else:  # web app: only its own files, no external scripts/fonts/images, no inline script
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
            "connect-src 'self'; frame-src 'self' blob:; object-src 'none'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'none'")
    return response


@app.exception_handler(Exception)
async def generic_error(request: Request, exc: Exception):
    errors.report("api", exc, f"answering {request.method} {request.url.path}")
    return JSONResponse(status_code=500, content={"detail": "Internal error"})


# ---------- web interface ----------
FRONTEND = config.ROOT / "frontend"
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND / "index.html", media_type="text/html")
