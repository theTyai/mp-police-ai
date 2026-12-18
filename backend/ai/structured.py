"""Answers for list and count questions, written from exact SQL results (no LLM, no guessing).

The text is generated in the officer's language (English, Hinglish or Hindi). Every number comes from
backend.retrieval.records.search(); the [R] badge opens the full result with a CSV download.
"""
from datetime import date

from backend.retrieval.query_router import Filters

MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December"]

T = {
    "en": {
        "person": "person", "station": "police station", "amount": "amount", "not": "not {x}",
        "over": "at least {a}", "under": "at most {b}", "between": "{a} to {b}",
        "sum": "Total recorded amount: **{s}** (from {k} of {n} cases that have an amount).",
        "avg": "Average recorded amount: **{s}** per case (from {k} of {n} cases that have an amount).",
        "no_money": "None of these records has an amount.",
        "ignored": "**Please check:** I did not use these words of your question: {x}. The result above does not "
                   "take them into account.",
        "same_name": "*Different people can share a name. Check father's name and FIR before treating them as one person.*",
        "try_docs": "To search inside documents instead, ask: \"Tell me about {x}\".",
        "district": "district", "offence": "offence", "status": "status", "year": "year", "month": "month",
        "time": "period", "fir": "FIR", "vehicle": "vehicle",
        "found": "I found **{n} {noun}** in your permitted records{f} [R].",
        "found_one": "I found **1 case** in your permitted records{f} [R].",
        "none": "No case records in your permitted scope match{f} [R].",
        "none_period": "No case records in your permitted scope match{f}.",
        "instead": "Without the time limit there {verb} **{n} such {noun}** [R]; the newest are shown below.",
        "instead_count": "Without the time limit there {verb} **{n} such {noun}** [R].",
        "relaxed": "Without the time limit there are **{n:,}** such cases; the newest is from {latest}.",
        "fewer": "Try fewer filters, for example without the status or the period.",
        "case": "case", "cases": "cases", "by": "By {x}", "count_col": "Cases",
        "showing": "Showing the {k} most recent of {n:,}. Add a district, offence, status or period to narrow this "
                   "down, or open **[R]** to download the full list as CSV.",
        "all_shown": "All {n} matching records are shown above.",
        "cols": ["FIR / ID", "Date", "Police station", "District", "Offence", "Person", "Amount", "Status", "Source"],
        "db": "Case database", "filters": " ({x})", "row": "row",
        "units": {"day": ("day", "days"), "week": ("week", "weeks"), "month": ("month", "months"),
                  "year": ("year", "years")},
        "last": "last {n} {u}", "prev": {"day": "yesterday", "week": "last week", "month": "last month",
                                          "year": "last year"},
        "this": "this {u}", "today": "today", "since": "since {d}", "range": "{a} to {b}",
        "anchor": "*Periods are counted back from the newest record date, {d}.*",
        "inherited": "*Filters carried over from your previous question: {x}.*",
    },
    "hinglish": {
        "person": "vyakti", "station": "thana", "amount": "rashi", "not": "{x} ke alawa",
        "over": "{a} ya zyada", "under": "{b} ya kam", "between": "{a} se {b}",
        "sum": "Kul darj rashi: **{s}** ({n} mein se {k} cases mein rashi darj hai).",
        "avg": "Ausat darj rashi: **{s}** prati case ({n} mein se {k} cases mein rashi darj hai).",
        "no_money": "In records mein rashi darj nahi hai.",
        "ignored": "**Dhyan dein:** aapke sawal ke ye shabd istemal nahi hue: {x}. Upar ka result inke bina hai.",
        "same_name": "*Ek hi naam ke alag log ho sakte hain. Pita ka naam aur FIR zaroor milayein.*",
        "try_docs": "Documents mein dhoondhne ke liye poochhein: \"{x} ke baare mein batao\".",
        "district": "zila", "offence": "apradh", "status": "sthiti", "year": "saal", "month": "mahina",
        "time": "samay", "fir": "FIR", "vehicle": "vehicle",
        "found": "Aapke permitted records mein{f} **{n} {noun}** mile [R].",
        "found_one": "Aapke permitted records mein{f} **1 case** mila [R].",
        "none": "Aapke scope mein{f} koi case record nahi mila [R].",
        "none_period": "Aapke scope mein{f} koi case record nahi mila.",
        "instead": "Samay ki seema hatane par aise **{n} {noun}** {verb} [R]; sabse naye neeche dikhaye gaye hain.",
        "instead_count": "Samay ki seema hatane par aise **{n} {noun}** {verb} [R].",
        "relaxed": "Samay ki seema hatane par aise **{n:,}** cases hain; sabse naya {latest} ka hai.",
        "fewer": "Kam filter ke saath try karein, jaise sthiti ya samay hata kar.",
        "case": "case", "cases": "cases", "by": "{x} ke hisaab se", "count_col": "Cases",
        "showing": "Sabse naye {k} records dikha raha hoon (kul {n:,}). Zila, apradh, sthiti ya samay batakar list "
                   "chhoti karein, ya **[R]** kholkar poori list CSV mein download karein.",
        "all_shown": "Saare {n} matching records upar dikhaye gaye hain.",
        "cols": ["FIR / ID", "Date", "Thana", "Zila", "Apradh", "Vyakti", "Rashi", "Sthiti", "Source"],
        "db": "Case database", "filters": " ({x})", "row": "row",
        "units": {"day": ("din", "din"), "week": ("hafta", "hafte"), "month": ("mahina", "mahine"),
                  "year": ("saal", "saal")},
        "last": "pichhle {n} {u}", "prev": {"day": "kal", "week": "pichhle hafte", "month": "pichhle mahine",
                                             "year": "pichhle saal"},
        "this": "is {u}", "today": "aaj", "since": "{d} se", "range": "{a} se {b}",
        "anchor": "*Samay sabse naye record ki tareekh ({d}) se peeche gina gaya hai.*",
        "inherited": "*Pichhle sawal ke filter lagaye gaye: {x}.*",
    },
    "hi": {
        "person": "व्यक्ति", "station": "थाना", "amount": "राशि", "not": "{x} के अलावा",
        "over": "{a} या अधिक", "under": "{b} या कम", "between": "{a} से {b}",
        "sum": "कुल दर्ज राशि: **{s}** ({n} में से {k} मामलों में राशि दर्ज है)।",
        "avg": "औसत दर्ज राशि: **{s}** प्रति मामला ({n} में से {k} मामलों में राशि दर्ज है)।",
        "no_money": "इन रिकॉर्ड में राशि दर्ज नहीं है।",
        "ignored": "**ध्यान दें:** आपके सवाल के ये शब्द इस्तेमाल नहीं हुए: {x}। ऊपर का परिणाम इनके बिना है।",
        "same_name": "*एक ही नाम के अलग-अलग लोग हो सकते हैं। पिता का नाम और एफआईआर ज़रूर मिलाएँ।*",
        "try_docs": "दस्तावेज़ों में खोजने के लिए पूछें: \"{x} के बारे में बताओ\"।",
        "district": "जिला", "offence": "अपराध", "status": "स्थिति", "year": "वर्ष", "month": "माह",
        "time": "अवधि", "fir": "एफआईआर", "vehicle": "वाहन",
        "found": "आपके अनुमत रिकॉर्ड में{f} **{n} {noun}** मिले [R]।",
        "found_one": "आपके अनुमत रिकॉर्ड में{f} **1 मामला** मिला [R]।",
        "none": "आपके दायरे में{f} कोई केस रिकॉर्ड नहीं मिला [R]।",
        "none_period": "आपके दायरे में{f} कोई केस रिकॉर्ड नहीं मिला।",
        "instead": "अवधि की सीमा हटाने पर ऐसे **{n} {noun}** {verb} [R]; सबसे नए नीचे दिखाए गए हैं।",
        "instead_count": "अवधि की सीमा हटाने पर ऐसे **{n} {noun}** {verb} [R]।",
        "relaxed": "अवधि की सीमा हटाने पर ऐसे **{n:,}** मामले हैं; सबसे नया {latest} का है।",
        "fewer": "कम फ़िल्टर के साथ फिर से खोजें, जैसे स्थिति या अवधि हटाकर।",
        "case": "मामला", "cases": "मामले", "by": "{x} के अनुसार", "count_col": "मामले",
        "showing": "सबसे नए {k} रिकॉर्ड दिखाए गए हैं (कुल {n:,})। जिला, अपराध, स्थिति या अवधि बताकर सूची छोटी करें, "
                   "या **[R]** खोलकर पूरी सूची CSV में डाउनलोड करें।",
        "all_shown": "सभी {n} मिलते रिकॉर्ड ऊपर दिखाए गए हैं।",
        "cols": ["एफआईआर / आईडी", "तारीख", "थाना", "जिला", "अपराध", "व्यक्ति", "राशि", "स्थिति", "स्रोत"],
        "db": "केस डेटाबेस", "filters": " ({x})", "row": "पंक्ति",
        "units": {"day": ("दिन", "दिन"), "week": ("सप्ताह", "सप्ताह"), "month": ("महीना", "महीने"),
                  "year": ("साल", "साल")},
        "last": "पिछले {n} {u}", "prev": {"day": "कल", "week": "पिछले सप्ताह", "month": "पिछले महीने",
                                          "year": "पिछले साल"},
        "this": "इस {u}", "today": "आज", "since": "{d} से", "range": "{a} से {b}",
        "anchor": "*अवधि सबसे नए रिकॉर्ड की तारीख ({d}) से पीछे गिनी गई है।*",
        "inherited": "*पिछले सवाल के फ़िल्टर लगाए गए: {x}।*",
    },
}


def _dmy(iso: str | None) -> str:
    """DD-MM-YYYY with non-breaking hyphens, so a date never splits across two lines."""
    return date.fromisoformat(iso).strftime("%d\u2011%m\u2011%Y") if iso else ""


def _cap(text: str, lang: str) -> str:
    return text[:1].upper() + text[1:] if lang != "hi" else text


def describe_period(f: Filters, lang: str) -> str:
    t = T[lang]
    p = f.period
    if p:
        unit = p.get("unit", "day")
        if p["kind"] == "last":
            one, many = t["units"][unit]
            words = t["last"].format(n=p["n"], u=one if p["n"] == 1 else many)
        elif p["kind"] == "prev":
            words = t["prev"][unit]
        elif p["kind"] == "this":
            words = t["this"].format(u=t["units"][unit][0])
        else:
            words = t["today"]
        if f.date_from and f.date_to and f.date_from != f.date_to:
            return f"{words}, {t['range'].format(a=_dmy(f.date_from), b=_dmy(f.date_to))}"
        return f"{words}, {_dmy(f.date_from)}" if f.date_from else words
    if f.date_from and f.date_to:
        return t["range"].format(a=_dmy(f.date_from), b=_dmy(f.date_to))
    if f.date_from:
        return t["since"].format(d=_dmy(f.date_from))
    return ""


def person_name(f: Filters) -> str:
    return " ".join(w.title() for w in f.person)


def describe_filters(f: Filters, lang: str) -> str:
    t = T[lang]
    parts = []
    neg = lambda on, text: t["not"].format(x=text) if on else text
    if f.person:
        parts.append(f"{t['person']}: {person_name(f)}")
    if f.districts:
        parts.append(f"{t['district']}: {neg(f.not_districts, ', '.join(f.districts))}")
    if f.station:
        parts.append(f"{t['station']}: {f.station.title()}")
    if f.offence_label:
        parts.append(f"{t['offence']}: {neg(f.not_offence, f.offence_label)}")
    if f.status_label:
        parts.append(f"{t['status']}: {neg(f.not_status, f.status_label)}")
    if f.has_amount():
        a, b = _amount(f.amount_min), _amount(f.amount_max)
        key = "between" if f.amount_min is not None and f.amount_max is not None else \
            "over" if f.amount_min is not None else "under"
        parts.append(f"{t['amount']}: {t[key].format(a=a, b=b)}")
    period = describe_period(f, lang)
    if period:
        parts.append(f"{t['time']}: {period}")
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
    return str(v if v not in (None, "") else "-").replace("|", "/").replace("\n", " ")


def _nb(value) -> str:
    """Non-breaking hyphens so 26-10-2025 never wraps inside a table cell."""
    return str(value).replace("-", "‑") if value else "-"


def _inr(value: float) -> str:
    """Indian digit grouping: 834000 -> 8,34,000."""
    digits = str(int(round(abs(value))))
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ("-" if value < 0 else "") + ",".join(groups + [tail])


def _amount(v) -> str:
    if v in (None, ""):
        return "-"
    try:
        return f"Rs {_inr(float(v))}"
    except (TypeError, ValueError):
        return str(v)


def _source(r: dict, t: dict) -> str:
    if r.get("source") == "database":
        return t["db"]
    row = (r.get("row_ref") or "").split(" row ")[-1]
    # zero-width spaces after "_" let long file names wrap inside the table cell
    name = (r.get("filename") or "document").replace("_", "_\u200b")
    return f"{name}, {t['row']} {row}" if row else name


def _table(headers: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    out += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _summary_line(t: dict, lang: str, key: str, rows: list[dict]) -> str:
    return _cap(t["by"].format(x=t[key]), lang) + ": " + ", ".join(f"{r['label']} {r['cases']:,}" for r in rows[:5])


def _ignored(t: dict, f: Filters) -> list[str]:
    return [t["ignored"].format(x=", ".join(f'"{w}"' for w in f.ignored))] if f.ignored else []


def _notes(t: dict, f: Filters) -> list[str]:
    notes = []
    if f.person:
        notes.append(t["same_name"])
    if f.inherited:
        notes.append(t["inherited"].format(x=", ".join(t[g] for g in f.inherited)))
    if f.period and f.anchored_on and f.anchored_on != date.today().isoformat():
        notes.append(t["anchor"].format(d=_dmy(f.anchored_on)))
    return notes


_VERB = {"en": ("is", "are"), "hinglish": ("hai", "hain"), "hi": ("है", "हैं")}


def build(lang: str, intent: str, result: dict, f: Filters, asked: Filters | None = None) -> str:
    """asked = the officer's original filters when nothing matched the requested period and the result shown
    is the same search without the time limit."""
    t = T[lang]
    n = result["total"]
    fdesc = describe_filters(f, lang)
    if not n:
        parts = [t["none"].format(f=fdesc)]
        rel = result.get("relaxed")
        parts.append(t["relaxed"].format(n=rel["total"], latest=rel["latest"] or "-") if rel else t["fewer"])
        if f.person:
            parts.append(t["try_docs"].format(x=person_name(f)))
        return "\n\n".join(parts + _ignored(t, f) + _notes(t, f))

    noun = t["case"] if n == 1 else t["cases"]
    if asked is not None:
        verb = _VERB[lang][0 if n == 1 else 1]
        parts = [t["none_period"].format(f=describe_filters(asked, lang)),
                 t["instead" if intent == "list" else "instead_count"].format(n=f"{n:,}", noun=noun, verb=verb)]
    elif n == 1:
        parts = [t["found_one"].format(f=fdesc)]
    else:
        parts = [t["found"].format(n=f"{n:,}", noun=noun, f=fdesc)]
    original = asked if asked is not None else f
    parts += _ignored(t, original)
    money = result.get("money") or {}
    if f.measure:
        k = money.get("cases") or 0
        value = (money["sum"] / k if f.measure == "avg" else money["sum"]) if k else 0
        parts.append(t[f.measure].format(s=_amount(value), k=f"{k:,}", n=f"{n:,}") if k else t["no_money"])
    bd = result["breakdown"]
    if intent == "count":
        # breakdowns by the dimensions the officer did not already fix, most useful first
        dims = [d for d in ("district", "offence", "status", "year")
                if not (d == "district" and len(f.districts) == 1 and not f.not_districts)
                and not (d == "offence" and f.offence_patterns and not f.not_offence)
                and not (d == "status" and f.status_patterns and not f.not_status)
                and not (d == "year" and (f.year or f.date_from and (f.date_from[:4] == (f.date_to or "")[:4])))]
        if f.date_from and "year" in dims:      # "2024 vs 2025": the years are what is being compared
            dims.insert(0 if not f.districts else 1, dims.pop(dims.index("year")))
        dims = [d for d in dims if len(bd.get(d) or []) > 1]
        for d in dims[:2]:
            rows = bd.get(d) or []
            if len(rows) > 1:
                head = _cap(t[d], lang)
                parts.append(f"**{_cap(t['by'].format(x=t[d]), lang)}**\n\n"
                             + _table([head, t["count_col"]], [[r["label"], f"{r['cases']:,}"] for r in rows[:10]]))
    else:
        rows = result["rows"]
        # leave out columns that only repeat what the question already fixed (one district, one offence,
        # one status) and an empty amount column, so the table stays readable
        same = lambda key: len(rows) > 1 and len({(r.get(key) or "").lower() for r in rows}) == 1
        keep = [True, True, True,
                not (len(f.districts) == 1 and same("district")),
                not (f.offence_patterns and same("offence")),
                True,
                any(r.get("amount") not in (None, "") for r in rows),
                not (f.status_patterns and same("status")),
                True]
        cols = [c for c, k in zip(t["cols"], keep) if k]
        table_rows = []
        for r in rows:
            row = [r["fir_no"], _nb(r["case_date"]), r.get("police_station"), r["district"], r["offence"],
                   r["person"], _amount(r.get("amount")), r["status"], _source(r, t)]
            table_rows.append([c for c, k in zip(row, keep) if k])
        if n > 1 and not f.districts and len(bd.get("district") or []) > 1:
            parts.append(_summary_line(t, lang, "district", bd["district"]))
        if n > 1 and not f.status_patterns and len(bd.get("status") or []) > 1:
            parts.append(_summary_line(t, lang, "status", bd["status"]))
        parts.append(_table(cols, table_rows))
        parts.append(t["showing"].format(k=len(rows), n=n) if n > len(rows) else t["all_shown"].format(n=n))
    return "\n\n".join(parts + _notes(t, original))
