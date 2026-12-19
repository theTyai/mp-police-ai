"""Exact search over structured case records (case_records table).

Answers list / filter / count questions over ALL matching rows, not just the top few text chunks.
Permission enforcement is the same as for documents: Row-Level Security + an explicit scope clause.
"""
import csv
import io
import re
import time
from datetime import date

from common import config

from common.db import user_conn

from backend.security import CurrentUser

from .filters import Filters

_SCOPE = ("((r.visibility = 'department' AND r.department_id = ANY(%(depts)s)) "
          " OR (r.visibility = 'private' AND r.owner_id = %(uid)s))")
_VOCAB: dict = {}
VOCAB_TTL = 300
COLUMNS = ["fir_no", "case_date", "district", "police_station", "offence", "person", "status", "vehicle",
           "amount", "department_id", "source", "filename", "row_ref"]


def vocab(user: CurrentUser) -> dict:
    """District, offence, police station and person-name words present in this user's scope, plus the newest case date (cached 5 minutes)."""
    key = (user.user_id, tuple(user.departments), user.include_private)
    hit = _VOCAB.get(key)
    if hit and time.time() - hit[0] < VOCAB_TTL:
        return hit[1]
    with user_conn(user.user_id) as conn:
        districts = [r["d"] for r in conn.execute(
            "SELECT DISTINCT district AS d FROM case_records r WHERE district IS NOT NULL AND " + _SCOPE,
            {"depts": user.departments, "uid": user.private_owner}).fetchall()]
        offences = [r["o"] for r in conn.execute(
            "SELECT DISTINCT offence AS o FROM case_records r WHERE offence IS NOT NULL AND " + _SCOPE,
            {"depts": user.departments, "uid": user.private_owner}).fetchall()]
        stations = [r["s"] for r in conn.execute(
            "SELECT DISTINCT police_station AS s FROM case_records r WHERE police_station IS NOT NULL AND " + _SCOPE
            + " LIMIT 5000", {"depts": user.departments, "uid": user.private_owner}).fetchall()]
        # single words of the person column ("rahul", "sharma"), to recognise names typed in any letter case
        names = {r["w"] for r in conn.execute(
            "SELECT DISTINCT w FROM case_records r, regexp_split_to_table(lower(r.person), '[^[:alpha:]]+') AS w "
            "WHERE r.person IS NOT NULL AND length(w) >= 3 AND " + _SCOPE + " LIMIT 50000",
            {"depts": user.departments, "uid": user.private_owner}).fetchall()}
        latest = conn.execute("SELECT max(case_date) AS d FROM case_records r WHERE case_date <= current_date AND "
                              + _SCOPE, {"depts": user.departments, "uid": user.private_owner}).fetchone()["d"]
    data = {"districts": sorted(districts, key=len, reverse=True), "offences": sorted(offences, key=len, reverse=True),
            "stations": stations, "name_words": names, "latest": latest}
    _VOCAB[key] = (time.time(), data)
    return data


def anchor_date(user: CurrentUser) -> date:
    """The date relative periods ("last 2 months") count back from.

    RELATIVE_DATES_FROM=today          -> today's date (use this with live data)
    RELATIVE_DATES_FROM=latest_record  -> the newest case date in the officer's scope (prototype default),
                                          because the synthetic data ends in 2025; the answer says so.
    """
    today = date.today()
    if config.RELATIVE_DATES_FROM == "today":
        return today
    latest = vocab(user).get("latest")
    return min(latest, today) if latest else today


def _where(user: CurrentUser, f: Filters) -> tuple[str, dict]:
    sql = [_SCOPE]
    p = {"depts": user.departments, "uid": user.private_owner}
    if f.districts:
        sql.append("lower(r.district) <> ALL(%(districts)s)" if f.not_districts
                   else "lower(r.district) = ANY(%(districts)s)")
        p["districts"] = [d.lower() for d in f.districts]
    if f.offence_patterns:
        likes = [x if "%" in x else f"%{x}%" for x in f.offence_patterns]
        sql.append("coalesce(r.offence, '') NOT ILIKE ALL(%(offences)s)" if f.not_offence
                   else "r.offence ILIKE ANY(%(offences)s)")
        p["offences"] = likes
    if f.status_patterns:
        sql.append("coalesce(r.status, '') NOT ILIKE ALL(%(statuses)s)" if f.not_status
                   else "r.status ILIKE ANY(%(statuses)s)")
        p["statuses"] = f.status_patterns
    if f.year:
        sql.append("EXTRACT(YEAR FROM r.case_date) = %(year)s")
        p["year"] = f.year
    if f.month:
        sql.append("EXTRACT(MONTH FROM r.case_date) = %(month)s")
        p["month"] = f.month
    if f.date_from:
        sql.append("r.case_date >= %(date_from)s")
        p["date_from"] = date.fromisoformat(f.date_from)
    if f.date_to:
        sql.append("r.case_date <= %(date_to)s")
        p["date_to"] = date.fromisoformat(f.date_to)
    for i, word in enumerate(f.person):
        word = re.sub(r"\W", "", word)         # letters only: the word goes into a regular expression
        if word:
            sql.append(f"r.person ~* %(person{i})s")      # whole words: "ram" does not match "Ramesh"
            p[f"person{i}"] = rf"\m{word}\M"
    if f.station:
        sql.append("r.police_station ILIKE %(station)s")
        p["station"] = "%" + re.sub(r"([%_\\])", r"\\\1", f.station) + "%"
    if f.amount_min is not None:
        sql.append("r.amount >= %(amount_min)s")
        p["amount_min"] = f.amount_min
    if f.amount_max is not None:
        sql.append("r.amount <= %(amount_max)s")
        p["amount_max"] = f.amount_max
    if f.fir:
        sql.append("r.fir_no = %(fir)s")
        p["fir"] = f.fir
    if f.vehicle:
        sql.append("upper(regexp_replace(coalesce(r.vehicle, ''), '\\s', '', 'g')) = %(vehicle)s")
        p["vehicle"] = f.vehicle
    return " AND ".join(sql), p


_DIMS = ("district", "offence", "status", "year")


def _totals(conn, where: str, p: dict, limit: int = 12) -> tuple[int, dict, dict]:
    """Total, recorded money and the breakdowns by district / offence / status / year in ONE query (GROUPING SETS),
    so a records answer needs two round trips to the database instead of six."""
    rows = conn.execute(
        "SELECT GROUPING(district) AS g_d, GROUPING(offence) AS g_o, GROUPING(status) AS g_s, "
        "GROUPING(year) AS g_y, district, offence, status, year, count(*) AS cases, "
        "sum(amount) AS amount, count(amount) AS with_amount FROM ("
        "  SELECT coalesce(r.district, 'Not recorded') AS district, coalesce(r.offence, 'Not recorded') AS offence,"
        "         coalesce(r.status, 'Not recorded') AS status,"
        "         coalesce(EXTRACT(YEAR FROM r.case_date)::int::text, 'No date') AS year,"
        "         r.amount"
        f"  FROM case_records r WHERE {where}) x "
        "GROUP BY GROUPING SETS ((district), (offence), (status), (year), ())", p).fetchall()
    total, groups, money = 0, {d: [] for d in _DIMS}, {"sum": 0.0, "cases": 0}
    for r in rows:
        flags = (r["g_d"], r["g_o"], r["g_s"], r["g_y"])
        if all(flags):
            total = r["cases"]
            money = {"sum": float(r["amount"] or 0), "cases": r["with_amount"]}
            continue
        for dim, flag in zip(_DIMS, flags):
            if not flag:
                groups[dim].append({"label": r[dim], "cases": r["cases"]})
    for dim in _DIMS:
        groups[dim] = sorted(groups[dim], key=lambda g: (-g["cases"], g["label"]))[:limit]
    return total, groups, money


def without_time(f: Filters) -> Filters:
    g = Filters.from_dict(f.to_dict())
    g.year = g.month = g.date_from = g.date_to = g.period = g.anchored_on = None
    return g


def search(user: CurrentUser, f: Filters, limit: int = 25) -> dict:
    """Total, breakdowns and the newest matching rows.
    When nothing matches a time-limited question, also reports how many match without the time limit."""
    where, p = _where(user, f)
    with user_conn(user.user_id) as conn:
        total, breakdown, money = _totals(conn, where, p)
        result = {"total": total, "filters": f.to_dict(), "rows": [], "breakdown": {}, "relaxed": None, "money": money}
        if not total:
            if f.has_time() and without_time(f).record_filters():
                w2, p2 = _where(user, without_time(f))
                r2 = conn.execute("SELECT count(*) AS n, to_char(max(r.case_date), 'DD-MM-YYYY') AS latest "
                                  f"FROM case_records r WHERE {w2}", p2).fetchone()
                if r2["n"]:
                    result["relaxed"] = {"without": "time", "total": r2["n"], "latest": r2["latest"]}
            return result
        result["breakdown"] = breakdown
        result["rows"] = conn.execute(
            "SELECT r.fir_no, to_char(r.case_date, 'DD-MM-YYYY') AS case_date, r.district, r.police_station, "
            "r.offence, r.person, r.father, r.status, r.vehicle, r.amount, r.department_id, r.source, d.filename, "
            "r.row_ref, r.doc_id "
            f"FROM case_records r LEFT JOIN documents d ON d.doc_id = r.doc_id WHERE {where} "
            "ORDER BY r.case_date DESC NULLS LAST, r.record_id DESC LIMIT %(lim)s",
            {**p, "lim": max(1, min(int(limit), 100))}).fetchall()
    return result


def csv_safe(value):
    """Spreadsheets run cells that start with = + - @ as formulas. Text taken from documents is not trusted, so
    such cells get a leading apostrophe and are shown as plain text."""
    if isinstance(value, str) and value.lstrip()[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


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
        w.writerow([csv_safe(v) for v in (r["fir_no"], r["case_date"], r["district"], r["police_station"], r["offence"], r["person"],
                    r["status"], r["vehicle"], r["amount"], r["department_id"],
                    "case database" if r["source"] == "database" else "document", r["filename"], r["row_ref"])])
    return len(rows), buf.getvalue()
