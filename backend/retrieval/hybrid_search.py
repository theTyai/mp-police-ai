"""Hybrid retrieval: exact identifiers + full-text keywords + semantic vectors, merged with RRF.

Permission enforcement happens twice, inside PostgreSQL:
  1. Row-Level Security on the chunks table (runtime role, identity set per transaction).
  2. An explicit scope clause built from the server-side session (defence in depth).
Nothing from the request body can change either.

Speed: the question is embedded (local bge-m3) while the exact and keyword searches run in the database.
Vector search scans every chunk by default (exact, best below ~50k chunks). With VECTOR_INDEX=hnsw an
approximate HNSW index is used instead (create it with: python -m tools.optimize_db --vector-index).
"""
import re
from concurrent.futures import ThreadPoolExecutor

from common import config
from common.db import user_conn, vec_literal
from common.llm import embed_one

from backend.security import CurrentUser

RRF_K = 60
_EMBEDDER = ThreadPoolExecutor(max_workers=4, thread_name_prefix="embed")

# identifiers worth matching exactly: FIR numbers, vehicle registrations, case/canary codes, long numbers
_ID_PATTERNS = [
    re.compile(r"\b\d{1,5}/\d{4}\b"),                                   # FIR 145/2025
    re.compile(r"\b[A-Z]{2}\s?\d{1,2}\s?[A-Z]{1,3}\s?\d{3,4}\b", re.I),  # MP04CX7781
    re.compile(r"\b[A-Z]{2,}-[A-Z0-9-]{2,}\b"),                          # CANARY-D01-01, CASE-...
    re.compile(r"\b\d{6,}\b"),                                           # phone / account numbers
]
_SPLIT = re.compile(r"[\s,.;:!?()\[\]{}\"'।|<>*\\]+")
_STOP = set("""a an the of in on at to for from by with and or is are was were be been
what which who whom whose where when why how all any about please find show list give tell me
documents document report reports record records related relating regarding between
का की के है में और से को पर ने भी यह वह क्या कौन""".split())

_SCOPE_SQL = (
    "((c.visibility = 'department' AND c.department_id = ANY(%(depts)s)) "
    " OR (c.visibility = 'private' AND c.owner_id = %(uid)s))"
)
_SELECT = (
    "SELECT c.chunk_id, c.doc_id, c.location, c.page_no, c.content, c.department_id, "
    "c.visibility, d.filename, d.title "
    "FROM chunks c JOIN documents d ON d.doc_id = c.doc_id "
)


def find_identifiers(query: str) -> list[str]:
    ids = []
    for pat in _ID_PATTERNS:
        ids.extend(m.group(0) for m in pat.finditer(query))
    return list(dict.fromkeys(ids))


def keyword_terms(query: str) -> list[str]:
    terms = [t for t in _SPLIT.split(query.lower()) if t and t not in _STOP and len(t) > 1]
    return list(dict.fromkeys(terms))[:20]


def _params(user: CurrentUser, **extra) -> dict:
    return {"depts": user.departments, "uid": user.user_id, **extra}


def exact_search(conn, user: CurrentUser, query: str, limit: int) -> list[dict]:
    ids = find_identifiers(query)
    # non-ASCII terms (e.g. Hindi) also get a substring match, independent of the FTS parser
    ids += [t for t in keyword_terms(query) if not t.isascii() and len(t) >= 3]
    rows: list[dict] = []
    for ident in ids:
        compact = re.sub(r"\s+", "", ident)
        rows += conn.execute(
            _SELECT + "WHERE " + _SCOPE_SQL + " AND (c.content ILIKE %(pat)s "
            "OR regexp_replace(c.content, '\\s', '', 'g') ILIKE %(cpat)s) "
            "ORDER BY c.doc_id, c.chunk_index LIMIT %(lim)s",
            _params(user, pat=f"%{ident}%", cpat=f"%{compact}%", lim=limit),
        ).fetchall()
    seen, out = set(), []
    for r in rows:
        if r["chunk_id"] not in seen:
            seen.add(r["chunk_id"])
            out.append(r)
    return out[:limit]


def keyword_search(conn, user: CurrentUser, query: str, limit: int) -> list[dict]:
    terms = keyword_terms(query)
    if not terms:
        return []
    ts_query = " or ".join(terms)   # websearch syntax: never raises on odd input
    return conn.execute(
        _SELECT.replace("SELECT ", "SELECT ts_rank(c.tsv, q) AS kw_score, ", 1)
        + ", websearch_to_tsquery('simple', %(q)s) q "
        "WHERE " + _SCOPE_SQL + " AND c.tsv @@ q ORDER BY kw_score DESC LIMIT %(lim)s",
        _params(user, q=ts_query, lim=limit),
    ).fetchall()


def vector_search(conn, user: CurrentUser, qvec: list[float], limit: int) -> list[dict]:
    v = vec_literal(qvec)
    if config.VECTOR_INDEX == "hnsw":
        # approximate nearest neighbours on the half-precision HNSW index; iterative scanning keeps going
        # through the index until enough rows survive the permission filter (pgvector >= 0.8)
        conn.execute("SELECT set_config('hnsw.ef_search', '100', true), "
                     "set_config('hnsw.iterative_scan', 'relaxed_order', true)")
        dist = f"(c.embedding::halfvec({config.EMBED_DIM})) <=> %(v)s::halfvec({config.EMBED_DIM})"
    else:
        dist = "c.embedding <=> %(v)s::vector"
    rows = conn.execute(
        _SELECT.replace("SELECT ", f"SELECT 1 - ({dist}) AS similarity, ", 1)
        + "WHERE " + _SCOPE_SQL + " AND c.embedding IS NOT NULL "
        f"ORDER BY {dist} LIMIT %(lim)s",
        _params(user, v=v, lim=limit),
    ).fetchall()
    return [r for r in rows if r["similarity"] >= config.MIN_VECTOR_SIM]


def _rrf(result_lists: list[tuple[str, list[dict], float]]) -> list[dict]:
    merged: dict[int, dict] = {}
    for name, rows, weight in result_lists:
        for rank, row in enumerate(rows, start=1):
            item = merged.setdefault(row["chunk_id"], {**row, "score": 0.0, "matched_by": []})
            item["score"] += weight / (RRF_K + rank)
            item["matched_by"].append(name)
            if "similarity" in row:
                item["similarity"] = row["similarity"]
    return sorted(merged.values(), key=lambda r: r["score"], reverse=True)


def search(user: CurrentUser, query: str, mode: str = "hybrid", k: int | None = None) -> list[dict]:
    k = k or config.TOP_K
    pool = max(20, k * 3)
    qvec = _EMBEDDER.submit(embed_one, query) if mode in ("hybrid", "vector") else None   # runs in parallel
    with user_conn(user.user_id) as conn:
        lists = []
        if mode in ("hybrid", "keyword"):
            lists.append(("exact", exact_search(conn, user, query, pool), 2.0))
            lists.append(("keyword", keyword_search(conn, user, query, pool), 1.0))
        if qvec is not None:
            lists.append(("vector", vector_search(conn, user, qvec.result(), pool), 1.0))
    results = _rrf(lists)[:k]
    for r in results:
        r["score"] = round(r["score"], 4)
        if "similarity" in r:
            r["similarity"] = round(float(r["similarity"]), 3)
        r.pop("kw_score", None)
    return results
