
"""Query understanding: language, intent and filters.

Every question is routed to one of three paths:
  list   "sabhi cases dikhao", "show all vehicle missing cases in Katni"  -> exact SQL over case_records
  count  "Katni mein kitne cases", "how many fraud cases by district"      -> exact SQL counts + breakdowns
  qa     "FIR 145/2025 mein aaropi kaun hai?"                               -> hybrid document search + LLM
Filters (district, offence, status, year, month, FIR, vehicle) are read from English, Hinglish or Hindi.
"""
import re
from dataclasses import asdict, dataclass, field

# ---------------------------------------------------------------- language
_HINGLISH_MARKERS = set("""hai hain kya kyu kyun kyon kaun kaunsa kaunse kab kahan kahaan kaise kitne kitni kitna mein mai
ka ki ke ko se aur nahi nahin batao bataiye batana dikhao dikhaiye dikhana karo kariye chahiye wala wali waale tha thi
raha rahi rahe hua hui hue gaya gayi gaye uska uski uske unka unki unke iska iski iske yeh ye woh wo saare sabhi koi
kuch abhi pehle baad liye hum mujhe aap apne kripya jaankari jankari chori chor gaadi gadi aaropi mulzim thana thane
zila jila shikayat giraftar giraftaar dhokha thagi hadsa lapata gayab mahina saal kab tak mere meri mera""".split())


def detect_language(text: str) -> str:
    """'hi' (Devanagari), 'hinglish' (Roman Hindi) or 'en'."""
    if re.search(r"[ऀ-ॿ]", text):
        return "hi"
    words = re.findall(r"[a-zA-Z]+", text.lower())
    hits = sum(1 for w in words if w in _HINGLISH_MARKERS)
    if hits >= 2 or (hits == 1 and len(words) <= 4):
        return "hinglish"
    return "en"


# ---------------------------------------------------------------- Hinglish -> English search terms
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
    "kyc": "kyc fraud call", "upi": "upi payment fraud", "naukri": "job offer", "chain": "chain snatching",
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


# ---------------------------------------------------------------- filters
OFFENCE_SYNONYMS = [  # (words in the question, SQL ILIKE patterns on offence, label)
    (r"chori|theft|stolen|churai|churaya|chor\b|चोरी", ["%theft%", "%burglary%", "%snatching%", "%robbery%"], "theft"),
    (r"burglary|sendh|सेंध", ["%burglary%"], "burglary"),
    (r"snatch|chain", ["%snatching%"], "chain snatching"),
    (r"robbery|loot|लूट", ["%robbery%"], "robbery"),
    (r"accident|hadsa|durghatna|collision|दुर्घटना|हादसा", ["%accident%", "%hit and run%", "%collision%"], "accident"),
    (r"hit and run|hit-and-run", ["%hit and run%"], "hit and run"),
    (r"fraud|dhokha|dhokhadhadi|thagi|scam|cheat|धोखाधड़ी|ठगी", ["%fraud%", "%cheating%", "%kyc%", "%fake%", "%sim swap%"], "fraud"),
    (r"\bupi\b", ["%upi%"], "UPI fraud"),
    (r"\bkyc\b", ["%kyc%"], "fake KYC call"),
    (r"\bjob\b|naukri", ["%job%"], "fake job offer"),
    (r"sextortion", ["%sextortion%"], "sextortion"),
    (r"missing|lapata|gayab|\bgum\b|गुम|लापता", ["%missing%"], "missing"),
    (r"drunk|sharab|nashe|नशे|शराब", ["%drunk%"], "drunk driving"),
    (r"assault|marpeet|maarpeet|मारपीट", ["%assault%"], "assault"),
    (r"overload", ["%overload%"], "overloading"),
    (r"rash driving", ["%rash%"], "rash driving"),
]
STATUS_SYNONYMS = [
    (r"pending|lambit|लंबित|under investigation|jaanch chal", ["%pending%", "%under investigation%"], "pending / under investigation"),
    (r"\bclosed\b|band ho|बंद", ["%closed%"], "closed"),
    (r"charge.?sheet|chalan|आरोप पत्र", ["%charge%"], "charge-sheeted"),
    (r"arrest|giraftar|giraftaar|गिरफ्तार", ["%arrest%"], "accused arrested"),
    (r"\bcourt\b|adalat|अदालत", ["%court%"], "pending in court"),
]
HINDI_DISTRICTS = {"भोपाल": "Bhopal", "इंदौर": "Indore", "जबलपुर": "Jabalpur", "कटनी": "Katni", "उज्जैन": "Ujjain",
                   "देवास": "Dewas", "धार": "Dhar", "सीहोर": "Sehore", "रायसेन": "Raisen", "विदिशा": "Vidisha",
                   "नरसिंहपुर": "Narsinghpur", "सिवनी": "Seoni", "ग्वालियर": "Gwalior", "सागर": "Sagar"}
MONTHS = {m: i for i, names in enumerate([
    ["january", "jan", "janvari", "जनवरी"], ["february", "feb", "farvari", "फरवरी"], ["march", "mar", "मार्च"],
    ["april", "apr", "अप्रैल"], ["may", "मई"], ["june", "jun", "जून"], ["july", "jul", "जुलाई"],
    ["august", "aug", "agast", "अगस्त"], ["september", "sep", "sept", "सितंबर"], ["october", "oct", "अक्टूबर"],
    ["november", "nov", "नवंबर"], ["december", "dec", "दिसंबर"]], start=1) for m in names}
FIR_RE = re.compile(r"\b\d{1,5}/(?:19|20)\d{2}\b")
VEHICLE_RE = re.compile(r"\b[A-Z]{2}\s?\d{1,2}\s?[A-Z]{1,3}\s?\d{3,4}\b", re.I)


@dataclass
class Filters:
    districts: list = field(default_factory=list)
    offence_patterns: list = field(default_factory=list)
    offence_label: str = ""
    status_patterns: list = field(default_factory=list)
    status_label: str = ""
    year: int | None = None
    month: int | None = None
    fir: str | None = None
    vehicle: str | None = None

    def any(self) -> bool:
        return bool(self.districts or self.offence_patterns or self.status_patterns or self.year or self.month
                    or self.fir or self.vehicle)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "Filters":
        d = d or {}
        f = cls()
        f.districts = [str(x)[:60] for x in (d.get("districts") or [])][:10]
        f.offence_patterns = [str(x)[:60] for x in (d.get("offence_patterns") or [])][:10]
        f.status_patterns = [str(x)[:60] for x in (d.get("status_patterns") or [])][:10]
        f.offence_label = str(d.get("offence_label") or "")[:80]
        f.status_label = str(d.get("status_label") or "")[:80]
        f.year = int(d["year"]) if str(d.get("year") or "").isdigit() else None
        f.month = int(d["month"]) if str(d.get("month") or "").isdigit() and 1 <= int(d["month"]) <= 12 else None
        f.fir = str(d["fir"])[:20] if d.get("fir") else None
        f.vehicle = str(d["vehicle"])[:20] if d.get("vehicle") else None
        return f


def extract_filters(question: str, vocab: dict) -> Filters:
    """vocab = {'districts': [...], 'offences': [...]} of values present in the user's scope."""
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
    for d in vocab.get("districts", []):
        if d and re.search(rf"\b{re.escape(d.lower())}\b", low):
            f.districts.append(d)
    for hi, en in HINDI_DISTRICTS.items():
        if hi in q and en not in f.districts:
            f.districts.append(en)
    # exact offence names first (e.g. "vehicle missing", "drunk driving"), then synonyms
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
    m = re.search(r"\b(19|20)\d{2}\b", low)
    if m:
        f.year = int(m.group(0))
    for word in re.findall(r"[a-zA-Z]+|[ऀ-ॿ]+", low):
        if word in MONTHS:
            if word == "may" and not re.search(r"\b(in|of|during)\s+may\b|\bmay\s+(19|20)\d{2}", low):
                continue  # "may" is usually the English verb
            f.month = MONTHS[word]
            break
    return f


# ---------------------------------------------------------------- intent
COUNT_RE = re.compile(r"\b(how many|count|number of|total|statistics|stats|kitne|kitni|kitna|ginti|sankhya)\b|"
                      r"कितने|कितनी|संख्या|कुल", re.I)
LIST_RE = re.compile(r"\b(list|show (me )?(all|every|the list)|all (the )?(cases|firs|records|complaints|accidents)|"
                     r"every case|sabhi|saare|sare|sab|tamam|poori|puri|which cases|kaun ?se cases|konse cases)\b|"
                     r"सभी|सारे|सूची|कौन से", re.I)
CASE_NOUN_RE = re.compile(r"\b(cases?|firs?|records?|complaints?|mamle|maamle|mamla|shikayat(en)?|accidents?|"
                          r"incidents?|register)\b|मामल|केस|शिकायत|दुर्घटना", re.I)
SHOW_RE = re.compile(r"\b(show|display|give|find|dikhao|dikhaiye|batao|bataiye|bhejo|nikalo|chahiye)\b|दिखा|बता", re.I)


def detect_intent(question: str, filters: Filters) -> str:
    q = question
    if filters.fir and not COUNT_RE.search(q) and not LIST_RE.search(q):
        return "qa"                      # one specific FIR: read the documents
    if COUNT_RE.search(q) and (CASE_NOUN_RE.search(q) or filters.any()):
        return "count"
    if LIST_RE.search(q) and CASE_NOUN_RE.search(q):
        return "list"
    if CASE_NOUN_RE.search(q) and SHOW_RE.search(q) and filters.any():
        return "list"
    return "qa"
