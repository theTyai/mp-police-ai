"""Approved analytics functions: exact SQL over case_records (database rows + Excel/CSV registers).

The LLM never calculates; it can only explain numbers computed here. RLS limits every query to the user's scope.
"""
import json

from common import llm
from common.db import user_conn

from .security import CurrentUser

QUERIES = {
    "cases_by_district": ("Cases by district",
                          "SELECT coalesce(district, 'Not recorded') AS district, count(*) AS cases FROM case_records "
                          "GROUP BY 1 ORDER BY cases DESC, 1"),
    "cases_by_category": ("Cases by offence",
                          "SELECT coalesce(offence, 'Not recorded') AS offence, count(*) AS cases FROM case_records "
                          "GROUP BY 1 ORDER BY cases DESC, 1 LIMIT 30"),
    "cases_by_month": ("Cases by month",
                       "SELECT to_char(case_date, 'YYYY-MM') AS month, count(*) AS cases FROM case_records "
                       "WHERE case_date IS NOT NULL GROUP BY 1 ORDER BY 1"),
    "cases_by_status": ("Cases by status",
                        "SELECT coalesce(status, 'Not recorded') AS status, count(*) AS cases FROM case_records "
                        "GROUP BY 1 ORDER BY cases DESC, 1 LIMIT 30"),
    "cases_by_department": ("Cases by department",
                            "SELECT department_id, count(*) AS cases FROM case_records GROUP BY 1 ORDER BY 1"),
}


def run(user: CurrentUser, name: str) -> dict:
    title, sql = QUERIES[name]
    with user_conn(user.user_id) as conn:
        rows = conn.execute(sql).fetchall()
        total = conn.execute("SELECT count(*) AS n FROM case_records").fetchone()["n"]
    return {"name": name, "title": title, "rows": rows, "total_cases": total, "scope": user.departments}


def explain(user: CurrentUser, name: str) -> dict:
    data = run(user, name)
    system = ("You explain police statistics. Use ONLY the numbers given. Do not calculate new totals "
              "or percentages that are not given. Keep it to 3-5 sentences.")
    prompt = (f"Table: {data['title']} (total cases in scope: {data['total_cases']})\n"
              f"{json.dumps(data['rows'], ensure_ascii=False, default=str)}\n\nExplain the main pattern.")
    out = llm.chat(system, prompt)
    return {**data, "explanation": out["text"], "llm": out["stats"]}
