"""Query understanding: language, intent, filters and follow-up context.

Every question is routed to one of three paths:
  list   "sabhi cases dikhao", "Ujjain ke fake KYC call ki details bhejo"   -> exact SQL over case_records
  count  "Katni mein kitne cases", "how many fraud cases by district"        -> exact SQL counts + breakdowns
  qa     "FIR 145/2025 mein aaropi kaun hai?", "cyber fraud SOP kya hai?"   -> hybrid document search + LLM

Filters are read from English, Hinglish or Hindi:
  district, offence, status, year, month, a time period ("last 2 mahine", "is saal", "since July 2025"),
  FIR number and vehicle number.
Short follow-ups ("bata do kaun kaun se complaints aaye", "inme se pending kitne?", "aur Indore mein?")
inherit the filters of the previous question, so the officer does not have to repeat them.

Everything here is plain rules (regular expressions), so the routing is fast, predictable and testable.
See tests/test_query_router.py for examples.
"""
import re
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

# ---------------------------------------------------------------- language
_HINGLISH_MARKERS = set("""hai hain kya kyu kyun kyon kaun kon kaunsa kaunse konse kab kahan kahaan kaise kitne kitni
kitna mein mai ka ki ke ko se aur nahi nahin batao bataiye batana bata dikhao dikhaiye dikhana dikha karo kariye chahiye
wala wali wale waale tha thi raha rahi rahe hua hui hue huwe huye gaya gayi gaye uska uski uske unka unki unke iska iski
iske yeh ye woh wo saare sabhi koi kuch abhi pehle baad liye hum mujhe aap apne kripya jaankari jankari chori chor gaadi
gadi aaropi mulzim thana thane zila jila shikayat giraftar giraftaar dhokha thagi hadsa lapata gayab mahina mahine din
hafte saal kab tak mere meri mera bhejna bhejo bhej jo aaye aaya aayi inme unme isme usme pichhle pichle dena dedo
vivaran byora""".split())


def detect_language(text: str) -> str:
    """'hi' (Devanagari), 'hinglish' (Roman Hindi) or 'en'."""
    if re.search(r"[ऀ-ॿ]", text):
        return "hi"
    words = re.findall(r"[a-zA-Z]+", text.lower())
    hits = sum(1 for w in words if w in _HINGLISH_MARKERS)
    if hits >= 2 or (hits == 1 and len(words) <= 4):
        return "hinglish"
    return "en"


# ---------------------------------------------------------------- Hinglish -> English search terms (document search)
_EXPAND = {
    "chori": "theft stolen burglary", "chor": "thief theft", "churaya": "stolen", "gaadi": "vehicle car",
    "gadi": "vehicle car", "bike": "motorcycle two-wheeler", "dhokha": "fraud cheating", "dhokhadhadi": "fraud",
    "thagi": "fraud cheating", "marpeet": "assault", "maarpeet": "assault", "hadsa": "accident",
    "durghatna": "accident", "lapata": "missing", "gayab": "missing", "gum": "missing", "zila": "district",
    "jila": "district", "thana": "police station", "thane": "police station", "aaropi": "accused",
    "mulzim": "accused", "shikayat": "complaint", "giraftar": "arrested", "giraftaar": "arrested",
    "pakda": "arrested", "paisa": "amount money", "rupaye": "amount rupees", "mahina": "month", "saal": "year",
    "mahila": "woman", "ladki": "woman girl", "aadmi": "man", "naam": "name", "pita": "father", "baap": "father",
    "janam": "birth date of birth", "pata": "address", "sthiti": "status", "jaanch": "investigation",
    "gawah": "witness", "saboot": "evidence", "zevar": "jewellery", "gehne": "jewellery", "nakli": "fake",
    "farzi": "fake", "kyc": "kyc fraud call", "upi": "upi payment fraud", "naukri": "job offer",
    "chain": "chain snatching",
}


def expand_terms(text: str) -> str:
    extra = [_EXPAND[w] for w in re.findall(r"[a-zA-Z]+", text.lower()) if w in _EXPAND]
    return " ".join(dict.fromkeys(extra))


def retrieval_query(question: str, history: list[dict]) -> str:
    """Standalone search text: short follow-ups borrow the previous question; Hinglish gets English terms."""
    q = question.strip()
    prev_user = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
    if prev_user and len(q.split()) <= 12:
        q = f"{prev_user} {q}"
    return f"{q} {expand_terms(q)}".strip()


# ---------------------------------------------------------------- vocabularies
# Every district of Madhya Pradesh is recognised, even when it is outside the officer's scope: asking about
# another department's district then correctly returns "no records in your scope" instead of being ignored.
MP_DISTRICTS = """Agar Malwa, Alirajpur, Anuppur, Ashoknagar, Balaghat, Barwani, Betul, Bhind, Bhopal, Burhanpur,
Chhatarpur, Chhindwara, Damoh, Datia, Dewas, Dhar, Dindori, Guna, Gwalior, Harda, Indore, Jabalpur, Jhabua, Katni,
Khandwa, Khargone, Maihar, Mandla, Mandsaur, Mauganj, Morena, Narmadapuram, Narsinghpur, Neemuch, Niwari, Pandhurna,
Panna, Raisen, Rajgarh, Ratlam, Rewa, Sagar, Satna, Sehore, Seoni, Shahdol, Shajapur, Sheopur, Shivpuri, Sidhi,
Singrauli, Tikamgarh, Ujjain, Umaria, Vidisha""".replace("\n", " ").split(", ")
DISTRICT_ALIASES = {"indor": "Indore", "ujjan": "Ujjain", "hoshangabad": "Narmadapuram", "jabalpore": "Jabalpur",
                    "narsingpur": "Narsinghpur", "sihore": "Sehore", "vidisa": "Vidisha", "gwaliar": "Gwalior"}
HINDI_DISTRICTS = {"भोपाल": "Bhopal", "इंदौर": "Indore", "जबलपुर": "Jabalpur", "कटनी": "Katni", "उज्जैन": "Ujjain",
                   "देवास": "Dewas", "धार": "Dhar", "सीहोर": "Sehore", "रायसेन": "Raisen", "विदिशा": "Vidisha",
                   "नरसिंहपुर": "Narsinghpur", "सिवनी": "Seoni", "ग्वालियर": "Gwalior", "सागर": "Sagar",
                   "रीवा": "Rewa", "सतना": "Satna", "रतलाम": "Ratlam", "छिंदवाड़ा": "Chhindwara"}

# (words in the question, SQL ILIKE patterns on the offence column, label). First match wins, so specific
# phrases come before broad ones.
OFFENCE_SYNONYMS = [
    (r"(gaadi|gadi|vehicle|vahan|bike|motorcycle|scooty|scooter|\bcar\b|गाड़ी|वाहन).{0,25}"
     r"(chori|stolen|theft|missing|gum|lapata|gayab|चोरी|गुम)|(chori|stolen|theft|missing).{0,15}"
     r"(gaadi|gadi|vehicle|vahan|bike|motorcycle|scooty|\bcar\b)",
     ["%vehicle missing%", "%motorcycle theft%", "%vehicle theft%"], "vehicle theft / missing"),
    (r"\bkyc\b|केवाईसी|\botp\b|fake call|fraud call|farzi call|bank (se )?call",
     ["%kyc%"], "fake KYC call"),
    (r"\bupi\b|यूपीआई|phonepe|paytm|gpay|google pay", ["%upi%"], "UPI fraud"),
    (r"\bjob\b|naukri|नौकरी", ["%job%"], "fake job offer"),
    (r"sextortion|blackmail|video call", ["%sextortion%"], "sextortion"),
    (r"\bsim\b|sim swap", ["%sim swap%"], "SIM swap"),
    (r"shopping|online order|e-?commerce", ["%shopping%"], "online shopping fraud"),
    (r"burglary|sendh|ghar (mein|me|m) chori|सेंध|घर में चोरी", ["%burglary%"], "burglary"),
    (r"snatch|\bchain\b|चेन", ["%snatching%"], "chain snatching"),
    (r"robbery|\bloot\b|लूट", ["%robbery%"], "robbery"),
    (r"hit and run|hit-and-run|हिट एंड रन", ["%hit and run%"], "hit and run"),
    (r"accident|hadsa|haadsa|durghatna|collision|दुर्घटना|हादसा", ["%accident%", "%hit and run%", "%collision%"],
     "accident"),
    (r"chori|theft|stolen|churai|churaya|\bchor\b|चोरी", ["%theft%", "%burglary%", "%snatching%", "%robbery%"],
     "theft"),
    (r"fraud|dhokha|dhokhadhadi|thagi|scam|cheat|cyber|धोखाधड़ी|ठगी|साइबर",
     ["%fraud%", "%cheating%", "%kyc%", "%fake%", "%sim swap%", "%sextortion%"], "fraud"),
    (r"missing|lapata|gayab|\bgum\b|गुम|लापता", ["%missing%"], "missing"),
    (r"drunk|sharab|nashe|daaru|नशे|शराब", ["%drunk%"], "drunk driving"),
    (r"assault|marpeet|maarpeet|मारपीट", ["%assault%"], "assault"),
    (r"overload", ["%overload%"], "overloading"),
    (r"rash driving|tez raftar|lapravahi", ["%rash%"], "rash driving"),
]
STATUS_SYNONYMS = [
    (r"pending in court|court (mein|me|m) pending|\bcourt\b|adalat|अदालत", ["%court%"], "pending in court"),
    (r"pending|lambit|लंबित|under investigation|jaanch chal|open cases|khule", ["%pending%", "%under investigation%"],
     "pending / under investigation"),
    (r"\bclosed\b|band ho|बंद|khatam", ["%closed%"], "closed"),
    (r"charge.?sheet|chalan|challan|आरोप पत्र", ["%charge%"], "charge-sheeted"),
    (r"arrest|giraftar|giraftaar|pakde|गिरफ्तार", ["%arrest%"], "accused arrested"),
]
MONTHS = {m: i for i, names in enumerate([
    ["january", "jan", "janvari", "जनवरी"], ["february", "feb", "farvari", "फरवरी"], ["march", "mar", "मार्च"],
    ["april", "apr", "अप्रैल"], ["may", "मई"], ["june", "jun", "जून"], ["july", "jul", "जुलाई"],
    ["august", "aug", "agast", "अगस्त"], ["september", "sep", "sept", "सितंबर"], ["october", "oct", "अक्टूबर"],
    ["november", "nov", "नवंबर"], ["december", "dec", "दिसंबर"]], start=1) for m in names}
FIR_RE = re.compile(r"\b\d{1,5}/(?:19|20)\d{2}\b")
VEHICLE_RE = re.compile(r"\b[A-Z]{2}\s?\d{1,2}\s?[A-Z]{1,3}\s?\d{3,4}\b", re.I)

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


# ---------------------------------------------------------------- filters
@dataclass
class Filters:
    districts: list = field(default_factory=list)
    offence_patterns: list = field(default_factory=list)
    offence_label: str = ""
    status_patterns: list = field(default_factory=list)
    status_label: str = ""
    year: int | None = None
    month: int | None = None
    date_from: str | None = None          # ISO dates (inclusive), from a period or "since ..."
    date_to: str | None = None
    period: dict | None = None            # how the dates were described, e.g. {"kind": "last", "n": 2, "unit": "month"}
    anchored_on: str | None = None        # the date a relative period was counted back from
    fir: str | None = None
    vehicle: str | None = None
    inherited: list = field(default_factory=list)   # filter groups taken over from the previous question

    def has_time(self) -> bool:
        return bool(self.year or self.month or self.date_from or self.date_to)

    def record_filters(self) -> bool:
        """Filters that narrow a list of cases (not a single identifier)."""
        return bool(self.districts or self.offence_patterns or self.status_patterns or self.has_time())

    def any(self) -> bool:
        return self.record_filters() or bool(self.fir or self.vehicle)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "Filters":
        """Rebuild filters sent back by the browser (CSV export). Every value is length-limited and validated:
        filters can only narrow a query; the scope always comes from the server session."""
        d = d or {}
        f = cls()
        f.districts = [str(x)[:60] for x in (d.get("districts") or [])][:10]
        f.offence_patterns = [str(x)[:60] for x in (d.get("offence_patterns") or [])][:10]
        f.status_patterns = [str(x)[:60] for x in (d.get("status_patterns") or [])][:10]
        f.offence_label = str(d.get("offence_label") or "")[:80]
        f.status_label = str(d.get("status_label") or "")[:80]
        f.year = int(d["year"]) if str(d.get("year") or "").isdigit() else None
        f.month = int(d["month"]) if str(d.get("month") or "").isdigit() and 1 <= int(d["month"]) <= 12 else None
        for key in ("date_from", "date_to", "anchored_on"):
            try:
                setattr(f, key, date.fromisoformat(str(d[key])[:10]).isoformat() if d.get(key) else None)
            except ValueError:
                setattr(f, key, None)
        p = d.get("period")
        if isinstance(p, dict) and p.get("kind") in ("last", "prev", "this", "today"):
            f.period = {"kind": p["kind"], "n": int(p["n"]) if str(p.get("n") or "").isdigit() else 1,
                        "unit": p.get("unit") if p.get("unit") in _UNITS else "day"}
        f.fir = str(d["fir"])[:20] if d.get("fir") else None
        f.vehicle = str(d["vehicle"])[:20] if d.get("vehicle") else None
        return f


def _find_districts(q: str, low: str, vocab: dict) -> list[str]:
    found: list[str] = []
    for d in list(vocab.get("districts", [])) + MP_DISTRICTS:
        if d and d.lower() not in (x.lower() for x in found) and re.search(rf"\b{re.escape(d.lower())}\b", low):
            found.append(d)
    for alias, en in DISTRICT_ALIASES.items():
        if re.search(rf"\b{alias}\b", low) and en not in found:
            found.append(en)
    for hi, en in HINDI_DISTRICTS.items():
        if hi in q and en not in found:
            found.append(en)
    return found


def extract_filters(question: str, vocab: dict, anchor: date | None = None) -> Filters:
    """vocab = {'districts': [...], 'offences': [...]} present in the user's scope.
    anchor = the date relative periods count back from (today, or the newest record in the prototype)."""
    f = Filters()
    q = question
    low = q.lower()
    m = FIR_RE.search(q)
    if m:
        f.fir = m.group(0)
        low = low.replace(m.group(0), " ")
    m = VEHICLE_RE.search(q)
    if m:
        f.vehicle = re.sub(r"\s+", "", m.group(0)).upper()
        low = low.replace(m.group(0).lower(), " ")
    f.districts = _find_districts(q, low, vocab)

    # exact offence names present in the data first (e.g. "fake kyc call", "vehicle missing"), then synonyms
    exact = [o for o in vocab.get("offences", []) if o and len(o) > 3 and o.lower() in low]
    if exact:
        f.offence_patterns = [o.lower() for o in exact]
        f.offence_label = ", ".join(exact)
    else:
        for pat, likes, label in OFFENCE_SYNONYMS:
            if re.search(pat, low):
                f.offence_patterns, f.offence_label = likes, label
                break
    for pat, likes, label in STATUS_SYNONYMS:
        if re.search(pat, low):
            f.status_patterns, f.status_label = likes, label
            break

    period, since, low = extract_period(low)
    anchor = anchor or date.today()
    if period:
        start, end = resolve_period(period, anchor)
        f.period, f.date_from, f.date_to, f.anchored_on = period, start.isoformat(), end.isoformat(), anchor.isoformat()
    elif since:
        f.date_from = date(since[0], since[1], 1).isoformat()
    else:
        m = re.search(r"\b(19|20)\d{2}\b", low)
        if m:
            f.year = int(m.group(0))
        for word in re.findall(r"[a-zA-Z]+|[ऀ-ॿ]+", low):
            if word in MONTHS:
                if word == "may" and not re.search(r"\b(in|of|during)\s+may\b|\bmay\s+(19|20)\d{2}", low):
                    continue  # "may" is usually the English verb
                if word in ("mar", "jun", "jul", "sep", "dec") and not f.year:
                    continue  # short forms count only next to a year ("jul 2025")
                f.month = MONTHS[word]
                break
    return f


# ---------------------------------------------------------------- intent
COUNT_RE = re.compile(r"\b(how many|count|number of|total|statistics|stats|kitne|kitni|kitna|ginti|sankhya)\b|"
                      r"कितने|कितनी|संख्या|कुल", re.I)
LIST_RE = re.compile(r"\b(list|show (me )?(all|every|the list)|all (the )?(cases|firs|records|complaints|accidents|calls)|"
                     r"every case|sabhi|saare|sare|sab|tamam|poori|puri|which (cases|complaints|firs|calls|ones)|"
                     r"kaun ?kaun ?se|kon ?kon ?se|kaun ?se|kon ?se|kaunse|konse|kaun si|kon si|suchi|soochi)\b|"
                     r"सभी|सारे|सूची|कौन से|कौन-कौन|कौन कौन", re.I)
CASE_NOUN_RE = re.compile(r"\b(cases?|firs?|records?|complaints?|mamle|maamle|mamla|mamlon|shikayat(en|ein|on)?|"
                          r"accidents?|incidents?|register|calls?|frauds?|thefts?|ghatna(yen|en|on)?|vardaat|"
                          r"vaardat|reports?|entries|entry)\b|मामल|केस|शिकायत|दुर्घटना|घटना|वारदात|प्रकरण", re.I)
SHOW_RE = re.compile(r"\b(show|display|give|find|send|share|get|fetch|tell|provide|details?|dikhao|dikha|"
                     r"dikhaiye|batao|bata|bataiye|batayein|bhejo|bhejna|bhej|bhejiye|nikalo|chahiye|dedo|dena|"
                     r"vivaran|byora|byaura|jaankari|jankari)\b|दिखा|बता|भेज|चाहिए|विवरण|ब्योरा|जानकारी", re.I)
QA_HINT_RE = re.compile(r"\b(how to|how do|how should|procedure|process|sop|guidelines?|rules?|niyam|kya karna|"
                        r"kaise|steps?|why|kyon|kyun|kyu|explain|samjha\w*|meaning|matlab|modus operandi|tarika|"
                        r"summary of|summari[sz]e|saransh|kya likha|what does|policy|circular|aadesh|section|dhara)\b|"
                        r"कैसे|क्यों|प्रक्रिया|नियम|सारांश|धारा", re.I)
LIMIT_RE = re.compile(r"\b(?:top|latest|recent|newest|first|pehle|naye|last)\s+(\d{1,3})\b"
                      rf"(?!\s*(?:{'|'.join(_UNITS.values())}))", re.I)


def row_limit(question: str, default: int = 25) -> int:
    m = LIMIT_RE.search(question)
    return max(1, min(int(m.group(1)), 100)) if m else default


def detect_intent(question: str, filters: Filters, followup: bool = False) -> str:
    q = question
    has_count, has_list = bool(COUNT_RE.search(q)), bool(LIST_RE.search(q))
    noun, show, qa_hint = bool(CASE_NOUN_RE.search(q)), bool(SHOW_RE.search(q)), bool(QA_HINT_RE.search(q))
    narrow = filters.record_filters()
    if filters.fir or filters.vehicle:          # one specific case: read the documents
        if has_count:
            return "count"
        return "list" if has_list and not filters.fir else "qa"
    if has_count and (noun or narrow or followup):
        return "count"
    if qa_hint and not has_list:
        return "qa"                             # "cyber fraud complaint ka SOP kya hai?"
    if has_list and (noun or narrow or followup):
        return "list"
    if show and noun and (narrow or followup):
        return "list"                           # "Ujjain ke fake KYC call ki details bhejo"
    if filters.offence_patterns or filters.status_patterns or filters.date_from:
        return "list"                           # "Indore UPI fraud last 2 months"
    if filters.districts and noun:
        return "list"
    return "qa"


# ---------------------------------------------------------------- follow-up questions
FOLLOW_RE = re.compile(r"\b(inme|inmein|inmen|unme|unmein|unmen|isme|usme|inke|unke|inka|unka|inki|unki|inhe|unhe|"
                       r"these|those|them|they|same|wahi|vahi|usi|isi|baaki|baki|remaining|also|bhi)\b|"
                       r"^\s*(aur|and|or|what about|how about|ab|phir|toh)\b|इनमें|उनमें|इनके|उनके|\bभी\b",
                       re.I)
RESET_RE = re.compile(r"\b(sabhi|saare|sare|all (the )?(cases|records|complaints)|mere (department|vibhag)|"
                      r"poore (department|vibhag)|new question|naya sawal)\b|सभी|सारे", re.I)


def is_followup(question: str, own: Filters, has_history: bool) -> bool:
    if not has_history or own.fir or own.vehicle:
        return False
    if FOLLOW_RE.search(question):
        return True
    if RESET_RE.search(question):
        return False
    short = len(question.split()) <= 9
    asks_cases = bool(CASE_NOUN_RE.search(question) or LIST_RE.search(question) or COUNT_RE.search(question)
                      or SHOW_RE.search(question))
    return short and asks_cases and not own.record_filters()


def merge_followup(current: Filters, previous: Filters) -> Filters:
    """Fill the filter groups the new question did not mention from the previous question's filters."""
    if not current.districts and previous.districts:
        current.districts = list(previous.districts)
        current.inherited.append("district")
    if not current.offence_patterns and previous.offence_patterns:
        current.offence_patterns, current.offence_label = list(previous.offence_patterns), previous.offence_label
        current.inherited.append("offence")
    if not current.status_patterns and previous.status_patterns:
        current.status_patterns, current.status_label = list(previous.status_patterns), previous.status_label
        current.inherited.append("status")
    if not current.has_time() and previous.has_time():
        for key in ("year", "month", "date_from", "date_to", "period", "anchored_on"):
            setattr(current, key, getattr(previous, key))
        current.inherited.append("time")
    return current


def previous_filters(history: list[dict], vocab: dict, anchor: date | None) -> Filters | None:
    """Filters in force for the previous turn. Assistant messages store the filters they actually used
    (including ones inherited earlier), so follow-ups can chain: "aur Indore?" -> "inme pending?" -> ...
    Older messages without stored filters fall back to reading the earlier question's text."""
    for m in reversed(history[-8:]):
        if m.get("role") == "assistant" and isinstance(m.get("filters"), dict):
            f = Filters.from_dict(m["filters"])
            if f.record_filters():
                return f
        elif m.get("role") == "user":
            f = extract_filters(m["content"], vocab, anchor)
            if f.record_filters():
                return f
    return None


def understand(question: str, history: list[dict], vocab: dict, anchor: date | None = None) -> dict:
    """Language, filters (with follow-up context), intent and row limit for one question."""
    own = extract_filters(question, vocab, anchor)
    filters, followup = own, False
    if is_followup(question, own, bool(history)):
        prev = previous_filters(history, vocab, anchor)
        if prev is not None:
            filters, followup = merge_followup(own, prev), True
    return {"language": detect_language(question), "filters": filters, "followup": followup,
            "intent": detect_intent(question, filters, followup), "limit": row_limit(question)}
