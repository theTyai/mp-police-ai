"""Structured record creation: turn Excel/CSV case registers into case_records rows.

A sheet is treated as a case register when its header row maps to at least two case fields
(for example "FIR No" + "Date", or "Offence" + "District"). Each data row becomes one record.
Other sheets (notes, info tabs) are ignored here and are still indexed as text chunks.
"""
import re
from datetime import date, datetime
from pathlib import Path

# header text (lower-case, spaces collapsed) -> case field
HEADER_MAP = {
    "fir_no": ["fir no", "fir", "fir number", "fir_no", "case id", "case no", "complaint id", "accident id"],
    "case_date": ["date", "reported_on", "reported on", "date of incident", "fir date", "incident date"],
    "district": ["district", "zila", "jila"],
    "police_station": ["police station", "ps", "thana", "station", "location"],
    "offence": ["offence", "category", "type", "crime", "offence type", "crime head"],
    "person": ["person", "accused", "complainant", "name", "suspect"],
    "father": ["father", "father's name", "fathers name", "father name"],
    "status": ["status", "case status"],
    "vehicle": ["vehicle", "vehicle no", "vehicle number", "registration", "registration no"],
    "amount": ["amount", "amount (rs)", "amount rs", "loss", "loss (rs)", "value (rs)"],
}
_LOOKUP = {h: field for field, names in HEADER_MAP.items() for h in names}
KEY_FIELDS = {"fir_no", "case_date", "district", "offence", "status", "police_station"}


def _norm(h) -> str:
    return re.sub(r"\s+", " ", str(h).strip().lower())


def map_columns(columns) -> dict:
    """Return {column_name: field} for recognised columns (first match wins per field)."""
    out, used = {}, set()
    for col in columns:
        field = _LOOKUP.get(_norm(col))
        if field and field not in used:
            out[col] = field
            used.add(field)
    return out


def is_case_register(mapping: dict) -> bool:
    return len(KEY_FIELDS & set(mapping.values())) >= 2


def parse_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d %H:%M:%S", "%d-%m-%y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_amount(value):
    if value is None or str(value).strip() == "":
        return None
    s = re.sub(r"[^\d.]", "", str(value))
    try:
        return float(s) if s else None
    except ValueError:
        return None


def records_from_frame(df, label: str) -> list[dict]:
    mapping = map_columns(df.columns)
    if not is_case_register(mapping):
        return []
    df = df.dropna(how="all").fillna("")
    records = []
    for i, (_, row) in enumerate(df.iterrows()):
        rec = {"row_ref": f"{label} row {i + 2}", "extra": {}}
        for col in df.columns:
            value = row[col]
            field = mapping.get(col)
            if field == "case_date":
                rec[field] = parse_date(value)
            elif field == "amount":
                rec[field] = parse_amount(value)
            elif field:
                rec[field] = str(value).strip() or None
            elif str(value).strip():
                rec["extra"][str(col)] = str(value).strip()
        if any(rec.get(f) for f in KEY_FIELDS):
            records.append(rec)
    return records


def records_from_file(path: Path) -> list[dict]:
    """Case records found in an Excel or CSV file (empty list for anything else)."""
    import pandas as pd
    ext = path.suffix.lower()
    if ext == ".csv":
        return records_from_frame(pd.read_csv(path, dtype=str), "csv")
    if ext in (".xlsx", ".xls"):
        out = []
        for sheet, df in pd.read_excel(path, sheet_name=None, dtype=str).items():
            out.extend(records_from_frame(df, f"sheet '{sheet}'"))
        return out
    return []


RECORD_COLUMNS = ["source", "doc_id", "row_ref", "department_id", "visibility", "owner_id", "fir_no", "case_date",
                  "district", "police_station", "offence", "person", "father", "status", "vehicle", "amount", "extra"]


def insert_records(conn, records: list[dict], doc_id, department_id, visibility, owner_id) -> int:
    """Insert document-derived records (caller commits)."""
    import json
    if not records:
        return 0
    rows = [("document", doc_id, r.get("row_ref"), department_id, visibility, owner_id, r.get("fir_no"),
             r.get("case_date"), r.get("district"), r.get("police_station"), r.get("offence"), r.get("person"),
             r.get("father"), r.get("status"), r.get("vehicle"), r.get("amount"),
             json.dumps(r.get("extra") or {}, ensure_ascii=False)) for r in records]
    with conn.cursor() as cur:
        cur.executemany(f"INSERT INTO case_records ({', '.join(RECORD_COLUMNS)}) "
                        f"VALUES ({', '.join(['%s'] * len(RECORD_COLUMNS))})", rows)
    return len(rows)
