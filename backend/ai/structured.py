"""Answers for list and count questions, written from exact SQL results (no LLM, no guessing).

The text is generated in the officer's language (English, Hinglish or Hindi). Every number comes from
backend.retrieval.records.search(); the [R] badge opens the full result with a CSV download.
"""
from backend.retrieval.query_router import Filters

MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December"]
T = {
    "en": {"district": "district", "offence": "offence", "status": "status", "year": "year", "month": "month",
           "fir": "FIR", "vehicle": "vehicle", "found": "I found **{n} {noun}** in your permitted records{f} [R].",
           "none": "No case records in your permitted scope match{f} [R]. Try fewer filters, for example without the year.",
           "case": "case", "cases": "cases", "by": "By {x}", "count_col": "Cases", "showing":
           "Showing the {k} most recent of {n:,}. Add a district, offence, status or year to narrow this down, "
           "or open **[R]** to download the full list as CSV.", "all_shown": "All {n} matching records are shown above.",
           "cols": ["FIR / ID", "Date", "District", "Offence", "Person", "Status", "Source"],
           "db": "Case database", "filters": " for {x}"},
    "hinglish": {"district": "zila", "offence": "apradh", "status": "sthiti", "year": "saal", "month": "mahina",
                 "fir": "FIR", "vehicle": "vehicle", "found": "Aapke permitted records mein{f} **{n} {noun}** mile [R].",
                 "none": "Aapke scope mein{f} koi case record nahi mila [R]. Kam filter ke saath try karein, jaise saal hata kar.",
                 "case": "case", "cases": "cases", "by": "{x} ke hisaab se", "count_col": "Cases", "showing":
                 "Sabse naye {k} records dikha raha hoon (kul {n:,}). Zila, apradh, sthiti ya saal batakar list chhoti "
                 "karein, ya **[R]** kholkar poori list CSV mein download karein.",
                 "all_shown": "Saare {n} matching records upar dikhaye gaye hain.",
                 "cols": ["FIR / ID", "Date", "Zila", "Apradh", "Vyakti", "Sthiti", "Source"],
                 "db": "Case database", "filters": " ({x})"},
    "hi": {"district": "जिला", "offence": "अपराध", "status": "स्थिति", "year": "वर्ष", "month": "माह",
           "fir": "एफआईआर", "vehicle": "वाहन", "found": "आपके अनुमत रिकॉर्ड में{f} **{n} {noun}** मिले [R]।",
           "none": "आपके दायरे में{f} कोई केस रिकॉर्ड नहीं मिला [R]। कम फ़िल्टर के साथ फिर से खोजें।",
           "case": "मामला", "cases": "मामले", "by": "{x} के अनुसार", "count_col": "मामले", "showing":
           "सबसे नए {k} रिकॉर्ड दिखाए गए हैं (कुल {n:,})। जिला, अपराध, स्थिति या वर्ष बताकर सूची छोटी करें, "
           "या **[R]** खोलकर पूरी सूची CSV में डाउनलोड करें।", "all_shown": "सभी {n} मिलते रिकॉर्ड ऊपर दिखाए गए हैं।",
           "cols": ["एफआईआर / आईडी", "तारीख", "जिला", "अपराध", "व्यक्ति", "स्थिति", "स्रोत"],
           "db": "केस डेटाबेस", "filters": " ({x})"},
}


def describe_filters(f: Filters, lang: str) -> str:
    t = T[lang]
    parts = []
    if f.districts:
        parts.append(f"{t['district']}: {', '.join(f.districts)}")
    if f.offence_label:
        parts.append(f"{t['offence']}: {f.offence_label}")
    if f.status_label:
        parts.append(f"{t['status']}: {f.status_label}")
    if f.year:
        parts.append(f"{t['year']}: {f.year}")
    if f.month:
        parts.append(f"{t['month']}: {MONTH_NAMES[f.month - 1]}")
    if f.fir:
        parts.append(f"{t['fir']} {f.fir}")
    if f.vehicle:
        parts.append(f"{t['vehicle']} {f.vehicle}")
    return t["filters"].format(x="; ".join(parts)) if parts else ""


def _cell(v) -> str:
    return str(v if v not in (None, "") else "-").replace("|", "/")


def _nb(value) -> str:
    """Dates with non-breaking hyphens so 26-10-2025 never wraps inside a table cell."""
    return str(value).replace("-", "\u2011") if value else "-"


def _source(r: dict) -> str:
    row = (r.get("row_ref") or "").split(" row ")[-1]
    return f"{r.get('filename') or 'document'}, row {row}" if row else (r.get("filename") or "document")


def _table(headers: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    out += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def build(lang: str, intent: str, result: dict, f: Filters) -> str:
    t = T[lang]
    n = result["total"]
    fdesc = describe_filters(f, lang)
    if not n:
        return t["none"].format(f=fdesc)
    parts = [t["found"].format(n=f"{n:,}", noun=t["case"] if n == 1 else t["cases"], f=fdesc)]
    bd = result["breakdown"]
    if intent == "count":
        # dimensions the officer did not already fix, most useful first
        dims = [d for d in ("district", "offence", "status", "year")
                if not (d == "district" and f.districts) and not (d == "offence" and f.offence_patterns)
                and not (d == "status" and f.status_patterns) and not (d == "year" and f.year)]
        for d in dims[:2]:
            rows = bd.get(d) or []
            if len(rows) > 1:
                parts.append(f"**{t['by'].format(x=t[d].capitalize() if lang != 'hi' else t[d])}**\n\n"
                             + _table([t[d].capitalize() if lang != "hi" else t[d], t["count_col"]],
                                      [[r["label"], f"{r['cases']:,}"] for r in rows[:10]]))
    else:
        rows = result["rows"]
        table_rows = [[r["fir_no"], _nb(r["case_date"]), r["district"], r["offence"], r["person"], r["status"],
                       t["db"] if r["source"] == "database" else _source(r)] for r in rows]
        top = bd.get("district") or []
        if len(top) > 1 and not f.districts:
            line = t["by"].format(x=t["district"]) + ": " + ", ".join(f"{r['label']} {r['cases']:,}" for r in top[:5])
            parts.append(line[:1].upper() + line[1:])
        parts.append(_table(t["cols"], table_rows))
        parts.append(t["showing"].format(k=len(rows), n=n) if n > len(rows) else t["all_shown"].format(n=n))
    return "\n\n".join(parts)
