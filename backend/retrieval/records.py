"""Exact search over structured case records (case_records table).

Answers list / filter / count questions over ALL matching rows, not just the top few text chunks.
Permission enforcement is the same as for documents: Row-Level Security + an explicit scope clause.
"""
import csv
import io
import time

from common.db import user_conn

from backend.security import CurrentUser

from .query_router import Filters

_SCOPE = ("((r.visibility = 'department' AND r.department_id = ANY(%(depts)s)) "
          " OR (r.visibility = 'private' AND r.owner_id = %(uid)s))")
_VOCAB: dict = {}
VOCAB_TTL = 300
COLUMNS = ["fir_no", "case_date", "district", "police_station", "offence", "person", "status", "vehicle",
           "amount", "department_id", "source", "filename", "row_ref"]


def vocab(user: CurrentUser) -> dict:
    """District and offence names present in this user's scope (cached for 5 minutes)."""
    key = (user.user_id, tuple(user.departments))
    hit = _VOCAB.get(key)
    if hit and time.time() - hit[0] < VOCAB_TTL:
        return hit[1]
    with user_conn(user.user_id) as conn:
        districts = [r["d"] for r in conn.execute(
            "SELECT DISTINCT district AS d FROM case_records r WHERE district IS NOT NULL AND " + _SCOPE,
            {"depts": user.departments, "uid": user.user_id}).fetchall()]
        offences = [r["o"] for r in conn.execute(
            "SELECT DISTINCT offence AS o FROM case_records r WHERE offence IS NOT NULL AND " + _SCOPE,
            {"depts": user.departments, "uid": user.user_id}).fetchall()]
    data = {"districts": sorted(districts, key=len, reverse=True), "offences": sorted(offences, key=len, reverse=True)}
    _VOCAB[key] = (time.time(), data)
    return data


def _where(user: CurrentUser, f: Filters) -> tuple[str, dict]:
    sql = [_SCOPE]
    p = {"depts": user.departments, "uid": user.user_id}
    if f.districts:
        sql.append("lower(r.district) = ANY(%(districts)s)")
        p["districts"] = [d.lower() for d in f.districts]
    if f.offence_patterns:
        likes = [x if "%" in x else f"%{x}%" for x in f.offence_patterns]
        sql.append("r.offence ILIKE ANY(%(offences)s)")
        p["offences"] = likes
    if f.status_patterns:
        sql.append("r.status ILIKE ANY(%(statuses)s)")
        p["statuses"] = f.status_patterns
    if f.year:
        sql.append("EXTRACT(YEAR FROM r.case_date) = %(year)s")
        p["year"] = f.year
    if f.month:
        sql.append("EXTRACT(MONTH FROM r.case_date) = %(month)s")
        p["month"] = f.month
    if f.fir:
        sql.append("r.fir_no = %(fir)s")
        p["fir"] = f.fir
    if f.vehicle:
        sql.append("upper(regexp_replace(coalesce(r.vehicle, ''), '\\s', '', 'g')) = %(vehicle)s")
        p["vehicle"] = f.vehicle
    return " AND ".join(sql), p


def _breakdown(conn, column: str, where: str, p: dict, limit: int = 12) -> list[dict]:
    expr = {"district": "coalesce(r.district, 'Not recorded')", "offence": "coalesce(r.offence, 'Not recorded')",
            "status": "coalesce(r.status, 'Not recorded')", "year": "coalesce(EXTRACT(YEAR FROM r.case_date)::int::text, 'No date')",
            "department": "r.department_id"}[column]
    return conn.execute(f"SELECT {expr} AS label, count(*) AS cases FROM case_records r WHERE {where} "
                        f"GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {int(limit)}", p).fetchall()


def search(user: CurrentUser, f: Filters, limit: int = 25) -> dict:
    """Total, breakdowns and the newest matching rows."""
    where, p = _where(user, f)
    with user_conn(user.user_id) as conn:
        total = conn.execute(f"SELECT count(*) AS n FROM case_records r WHERE {where}", p).fetchone()["n"]
        result = {"total": total, "filters": f.to_dict(), "rows": [], "breakdown": {}}
        if not total:
            return result
        result["breakdown"] = {c: _breakdown(conn, c, where, p) for c in ("district", "offence", "status", "year")}
        result["rows"] = conn.execute(
            "SELECT r.fir_no, to_char(r.case_date, 'DD-MM-YYYY') AS case_date, r.district, r.police_station, "
            "r.offence, r.person, r.status, r.vehicle, r.department_id, r.source, d.filename, r.row_ref, r.doc_id "
            f"FROM case_records r LEFT JOIN documents d ON d.doc_id = r.doc_id WHERE {where} "
            "ORDER BY r.case_date DESC NULLS LAST, r.record_id DESC LIMIT %(lim)s", {**p, "lim": limit}).fetchall()
    return result


def export_csv(user: CurrentUser, f: Filters, max_rows: int = 100_000) -> tuple[int, str]:
    """All matching rows as CSV text (scope-limited)."""
    where, p = _where(user, f)
    with user_conn(user.user_id) as conn:
        rows = conn.execute(
            "SELECT r.fir_no, to_char(r.case_date, 'YYYY-MM-DD') AS case_date, r.district, r.police_station, r.offence, "
            "r.person, r.status, r.vehicle, r.amount, r.department_id, r.source, d.filename, r.row_ref "
            f"FROM case_records r LEFT JOIN documents d ON d.doc_id = r.doc_id WHERE {where} "
            "ORDER BY r.case_date DESC NULLS LAST, r.record_id DESC LIMIT %(lim)s", {**p, "lim": max_rows}).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["FIR / ID", "Date", "District", "Police station", "Offence", "Person", "Status", "Vehicle",
                "Amount (Rs)", "Department", "Source", "File", "Row"])
    for r in rows:
        w.writerow([r["fir_no"], r["case_date"], r["district"], r["police_station"], r["offence"], r["person"],
                    r["status"], r["vehicle"], r["amount"], r["department_id"],
                    "case database" if r["source"] == "database" else "document", r["filename"], r["row_ref"]])
    return len(rows), buf.getvalue()
