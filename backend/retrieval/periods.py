"""Time periods in a question: "last 2 mahine", "is saal", "since July 2025", "1-3-2025 se 31-3-2025 tak".

Plain rules, no database. Used by filters.extract_filters; tested in tests/test_query_router.py.
"""
import re
from datetime import date, timedelta

MONTHS = {m: i for i, names in enumerate([
    ["january", "jan", "janvari", "जनवरी"], ["february", "feb", "farvari", "फरवरी"], ["march", "mar", "मार्च"],
    ["april", "apr", "अप्रैल"], ["may", "मई"], ["june", "jun", "जून"], ["july", "jul", "जुलाई"],
    ["august", "aug", "agast", "अगस्त"], ["september", "sep", "sept", "सितंबर"], ["october", "oct", "अक्टूबर"],
    ["november", "nov", "नवंबर"], ["december", "dec", "दिसंबर"]], start=1) for m in names}

# ---------------------------------------------------------------- time periods
_NUM_WORDS = {"ek": 1, "one": 1, "do": 2, "two": 2, "teen": 3, "three": 3, "char": 4, "chaar": 4,
              "four": 4, "paanch": 5, "panch": 5, "five": 5, "chhe": 6, "six": 6, "saat": 7, "seven": 7,
              "aath": 8, "eight": 8, "nau": 9, "nine": 9, "das": 10, "ten": 10, "barah": 12, "twelve": 12,
              "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9,
              "दस": 10, "बारह": 12}
_NUM = r"(\d{1,3}|" + "|".join(sorted(_NUM_WORDS, key=len, reverse=True)) + r")"
_UNITS = {"day": r"days?|din|dino|dinon|दिन|दिनों", "week": r"weeks?|hafte|hafton|hafta|saptah|सप्ताह|हफ्ते|हफ़्ते",
          "month": r"months?|mahine|mahino|mahinon|mahina|maheene|महीने|महीनों|महीना|माह",
          "year": r"years?|saal|varsh|साल|वर्ष"}
_UNIT = "(" + "|".join(f"(?:{v})" for v in _UNITS.values()) + ")"
_LAST = r"(?:last|past|previous|pichhle|pichle|pichhla|pichla|pichhli|pichli|beete|bite|पिछले|पिछला|पिछली|बीते)"
_THIS = r"(?:this|current|is|iss|chalu|इस|चालू)"
_END = r"(?![a-zA-Zऀ-ॿ])"
_LAST_N_RE = re.compile(rf"{_LAST}\s+{_NUM}\s+{_UNIT}{_END}", re.I)
_N_AGO_RE = re.compile(rf"(?<![\w/]){_NUM}\s+{_UNIT}\s+(?:pehle|pahle|ago|पहले)", re.I)
_PREV_RE = re.compile(rf"{_LAST}\s+{_UNIT}{_END}", re.I)
_THIS_RE = re.compile(rf"(?<![a-zA-Z]){_THIS}\s+{_UNIT}{_END}", re.I)
_SINCE_RE = re.compile(r"(?:since|from|after)\s+(?:([a-z]+|[ऀ-ॿ]+)\s+)?((?:19|20)\d{2})|"
                       r"(?:([a-z]+|[ऀ-ॿ]+)\s+)?((?:19|20)\d{2})\s+(?:se|के बाद|से)(?![a-z])", re.I)


_MON = r"([a-z]{3,}|[ऀ-ॿ]+)"
_MONTH_RANGE_RE = re.compile(rf"(?:(?:between|from)\s+)?(?<![a-zऀ-ॿ]){_MON}(?:\s+((?:19|20)\d{{2}}))?\s+"
                             rf"(?:and|to|till|se|-|से|और)\s+{_MON}\s+((?:19|20)\d{{2}})(?:\s+(?:tak|तक))?", re.I)
_DATE = r"(\d{1,2})[-/.](\d{1,2})[-/.]((?:19|20)\d{2})"
_DATE_RANGE_RE = re.compile(rf"(?:(?:between|from)\s+)?{_DATE}\s+(?:and|to|till|se|-|से|और)\s+{_DATE}(?:\s+(?:tak|तक))?", re.I)


def extract_range(low: str) -> tuple[str, str, str] | None:
    """(from, to, rest-of-text) for "January to March 2025", "between 01-02-2025 and 15-03-2025", "2023 vs 2025"."""
    m = _DATE_RANGE_RE.search(low)
    if m:
        try:
            a = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            b = date(int(m.group(6)), int(m.group(5)), int(m.group(4)))
            return min(a, b).isoformat(), max(a, b).isoformat(), low.replace(m.group(0), " ")
        except ValueError:
            pass
    for m in _MONTH_RANGE_RE.finditer(low):
        m1, m2 = MONTHS.get(m.group(1)), MONTHS.get(m.group(3))
        if m1 and m2:
            y2 = int(m.group(4))
            y1 = int(m.group(2)) if m.group(2) else (y2 if m1 <= m2 else y2 - 1)
            end = date(y2 + m2 // 12, m2 % 12 + 1, 1) - timedelta(days=1)
            return date(y1, m1, 1).isoformat(), end.isoformat(), low.replace(m.group(0), " ")
    years = sorted({int(y) for y in re.findall(r"(?<![\d/-])((?:19|20)\d{2})(?![\d/-])", low)})
    if len(years) >= 2:
        return f"{years[0]}-01-01", f"{years[-1]}-12-31", re.sub(r"(?<![\d/-])(?:19|20)\d{2}(?![\d/-])", " ", low)
    return None



def _unit_of(word: str) -> str:
    for unit, pat in _UNITS.items():
        if re.fullmatch(pat, word, re.I):
            return unit
    return "day"


def _num(word: str) -> int:
    return int(word) if word.isdigit() else _NUM_WORDS.get(word.lower(), 1)


def _minus_months(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + (d.month - 1) - n, 12)
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m + 1, day)
        except ValueError:
            continue
    return date(y, m + 1, 28)


def resolve_period(period: dict, anchor: date) -> tuple[date, date]:
    """Turn {'kind': 'last'|'prev'|'this'|'today', 'n': 2, 'unit': 'month'} into (from, to) dates."""
    kind, n, unit = period["kind"], int(period.get("n") or 1), period.get("unit") or "day"
    if kind == "today":
        return anchor, anchor
    if kind == "last":
        if unit == "day":
            return anchor - timedelta(days=n), anchor
        if unit == "week":
            return anchor - timedelta(days=7 * n), anchor
        if unit == "month":
            return _minus_months(anchor, n), anchor
        return _minus_months(anchor, 12 * n), anchor
    if kind == "prev":            # the previous calendar unit ("pichhle mahine" = last month)
        if unit == "day":
            return anchor - timedelta(days=1), anchor - timedelta(days=1)
        if unit == "week":
            return anchor - timedelta(days=7), anchor
        if unit == "month":
            prev_last = anchor.replace(day=1) - timedelta(days=1)
            return prev_last.replace(day=1), prev_last
        return date(anchor.year - 1, 1, 1), date(anchor.year - 1, 12, 31)
    # this week / month / year, up to the anchor date
    if unit == "week":
        return anchor - timedelta(days=anchor.weekday()), anchor
    if unit == "month":
        return anchor.replace(day=1), anchor
    if unit == "year":
        return date(anchor.year, 1, 1), anchor
    return anchor, anchor


def extract_period(low: str) -> tuple[dict | None, tuple[int, int] | None, str]:
    """Find a relative period or a 'since <month> <year>' start in the question.
    Returns (period, since(year, month), text-with-the-match-removed)."""
    for rx in (_LAST_N_RE, _N_AGO_RE):
        m = rx.search(low)
        if m:
            return {"kind": "last", "n": _num(m.group(1)), "unit": _unit_of(m.group(2))}, None, low.replace(m.group(0), " ")
    m = _PREV_RE.search(low)
    if m:
        return {"kind": "prev", "n": 1, "unit": _unit_of(m.group(1))}, None, low.replace(m.group(0), " ")
    m = _THIS_RE.search(low)
    if m:
        return {"kind": "this", "n": 1, "unit": _unit_of(m.group(1))}, None, low.replace(m.group(0), " ")
    if re.search(r"\b(today|aaj)\b|आज", low):
        return {"kind": "today", "n": 1, "unit": "day"}, None, low
    if re.search(r"\byesterday\b", low):
        return {"kind": "prev", "n": 1, "unit": "day"}, None, low
    m = _SINCE_RE.search(low)
    if m:
        mon_word, year = (m.group(1), m.group(2)) if m.group(2) else (m.group(3), m.group(4))
        month = MONTHS.get((mon_word or "").lower(), 1)
        return None, (int(year), month), low.replace(m.group(0), " ")
    return None, None, low

