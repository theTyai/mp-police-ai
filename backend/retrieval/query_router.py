"""Query understanding: language, intent, filters and follow-up context.

Every question is routed to one of these paths:
  chat   "hello", "thank you", "aap kya kar sakte ho?"                        -> fixed friendly reply
  list   "sabhi cases dikhao", "Ujjain ke fake KYC call ki details bhejo"   -> exact SQL over case_records
  count  "Katni mein kitne cases", "how many fraud cases by district"        -> exact SQL counts + breakdowns
  qa     "FIR 145/2025 mein aaropi kaun hai?", "cyber fraud SOP kya hai?"   -> hybrid document search + LLM

Filters are read from English, Hinglish or Hindi:
  district, offence, status, year, month, a time period ("last 2 mahine", "is saal", "since July 2025"),
  FIR number, vehicle number, person name, police station and amount ("5 lakh se zyada").
"not closed", "Bhopal ke alawa" and "band nahi hue" exclude instead of include.
Words that no filter used are kept in Filters.ignored and shown to the officer with the answer.
Short follow-ups ("bata do kaun kaun se complaints aaye", "inme se pending kitne?", "aur Indore mein?")
inherit the filters of the previous question, so the officer does not have to repeat them.

Everything here is plain rules (regular expressions), so the routing is fast, predictable and testable.
See tests/test_query_router.py for examples.
"""
import re
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from .language import DEVA, FILLER, NOT_A_NAME, WORD_RE, is_negated, match_name_word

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


# words that point back at the case or person of an earlier turn
_REFERS_RE = re.compile(
    r"\b(uska|uski|uske|usne|usko|use|iska|iski|iske|isne|isko|unka|unki|unke|unhone|unhe|inka|inki|inke|inhone|isme|ismein|"
    r"usme|usmein|inme|inmein|unme|unmein|he|she|his|her|him|hers|it|its|they|them|their|these|those|same|"
    r"(?:this|that|the same|is|iss|us|usi|isi) (?:case|fir|person|accused|complaint|report|incident|mamle|maamle|"
    r"vehicle|gaadi|gadi|aadmi|vyakti|aaropi))\b|^\s*(?:aur|and|what about|how about|phir)\b|"
    r"(?:^|\s)(?:उसका|उसकी|उसके|उसने|उसे|इसका|इसकी|इसके|इसने|इसे|उनका|उनकी|उनके|इनका|इनकी|इनके|इसमें|उसमें|"
    r"इस मामले|इस केस|उस मामले|और)(?=\s|$)", re.I)
# short questions that only name a detail ("father ka naam?", "vehicle number kya hai?")
_DETAIL_RE = re.compile(r"\b(father|pita|address|pata|age|umar|phone|mobile|vehicle number|gaadi number|status|sthiti|recover(?:y|ed)?|"
                        r"witness(?:es)?|gawah|accused|aaropi|amount|rashi|next date|io|investigating officer)\b|"
                        r"पिता|पता|उम्र|गवाह|आरोपी|बरामद|स्थिति", re.I)


# "explain more", "in short", "ab Hindi mein batao": about the previous answer
_CONTINUE_RE = re.compile(r"^\W*(?:please |ab |now |thoda |aur )?(?:explain|elaborate|continue|shorter|translate|summari[sz]e|samjhao|"
                          r"detail (?:mein|me)|(?:in )?(?:more |full )?details?|(?:in )?(?:short|hindi|english)|"
                          r"why|kyon|kyun|hindi (?:mein|me)|english (?:mein|me)|विस्तार|हिंदी में|अंग्रेजी में)\b.{0,25}$", re.I)


def refers_back(question: str) -> bool:
    """Does this question need the earlier conversation to make sense?"""
    if FIR_RE.search(question) or VEHICLE_RE.search(question):
        return False
    if _REFERS_RE.search(question):
        return True
    if _CONTINUE_RE.search(question):
        return True
    return len(question.split()) <= 5 and bool(_DETAIL_RE.search(question))


def retrieval_query(question: str, history: list[dict]) -> str:
    """Standalone search text. Only a question that refers back ("uska father kaun hai?") borrows the last
    question that stood on its own, even several turns back; a new topic is searched by itself."""
    q = question.strip()
    if history and refers_back(q):
        users = [m["content"] for m in history if m["role"] == "user"]
        if users:
            topic = next((u for u in reversed(users) if not refers_back(u)), users[-1])
            q = f"{topic} {q}"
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
    (r"\bclosed\b|\bband\b|बंद|khatam", ["%closed%"], "closed"),
    (r"charge.?sheet|chalan|challan|आरोप पत्र", ["%charge%"], "charge-sheeted"),
    (r"arrest\w*|giraftar\w*|giraftaar\w*|pakde|गिरफ्तार", ["%arrest%"], "accused arrested"),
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


# ---------------------------------------------------------------- amounts
_SCALE = [(r"crores?|cr|karod|करोड़", 10_000_000), (r"lakhs?|lacs?|लाख", 100_000),
          (r"hazaa?r|thousand|हजार|हज़ार|k", 1000)]
_AMT = r"(?:rs\.?|inr|₹|रु\.?)?\s*(\d[\d,]*(?:\.\d+)?)\s*(" + "|".join(x for x, _ in _SCALE) + r")?(?![a-zऀ-ॿ\d/])"
_RUP = r"(?:\s*(?:rs|rupees?|rupaye|rupay|रुपये|रुपए|/-))?"
_MORE = r"(?:above|over|more than|greater than|exceeding|at least|minimum|>=?)"
_LESS = r"(?:below|under|less than|up ?to|at most|maximum|<=?)"
_MORE_AFTER = r"(?:se|ke|से|के)\s+(?:zyada|jyada|jada|adhik|upar|oopar|ज्यादा|ज़्यादा|अधिक|ऊपर)"
_LESS_AFTER = r"(?:se|ke|से|के)\s+(?:kam|neeche|niche|कम|नीचे)"


def _money(num: str, unit: str | None, fallback_unit: str | None = None) -> float:
    value = float(num.replace(",", ""))
    for pat, mult in _SCALE:
        if re.fullmatch(pat, unit or fallback_unit or "", re.I):
            return value * mult
    return value


def extract_amount(low: str) -> tuple[float | None, float | None, str]:
    """(minimum, maximum, rest-of-text) from "above 5 lakh", "2 lakh se kam", "between 1 and 5 lakh"."""
    m = re.search(rf"(?:between|from)\s+{_AMT}{_RUP}\s+(?:and|to)\s+{_AMT}{_RUP}", low)
    if m and (m.group(2) or m.group(4)):
        a, b = _money(m.group(1), m.group(2), m.group(4)), _money(m.group(3), m.group(4))
        return min(a, b), max(a, b), low.replace(m.group(0), " ")
    for pat, is_min in ((rf"{_MORE}\s+{_AMT}{_RUP}", True), (rf"{_AMT}{_RUP}\s+{_MORE_AFTER}", True),
                        (rf"{_LESS}\s+{_AMT}{_RUP}", False), (rf"{_AMT}{_RUP}\s+{_LESS_AFTER}", False)):
        m = re.search(pat, low)
        if m:
            value = _money(m.group(1), m.group(2))
            # "more than 5 cases" is not money: a bare number needs a unit, a rupee sign or at least 4 digits
            if m.group(2) or value >= 1000 and not 1900 <= value <= 2099 or re.search(r"rs|₹|रु|rup", m.group(0)):
                rest = low.replace(m.group(0), " ")
                return (value, None, rest) if is_min else (None, value, rest)
    return None, None, low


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
    person: list = field(default_factory=list)      # name words that must all appear in the record's person column
    station: str = ""                     # police station
    amount_min: float | None = None
    amount_max: float | None = None
    not_districts: bool = False           # True: every district EXCEPT the named ones (same for the two below)
    not_offence: bool = False
    not_status: bool = False
    measure: str = ""                     # "sum" or "avg" when the officer asks for money, not for cases
    ignored: list = field(default_factory=list)     # words of the question that no filter used
    inherited: list = field(default_factory=list)   # filter groups taken over from the previous question

    def has_time(self) -> bool:
        return bool(self.year or self.month or self.date_from or self.date_to)

    def record_filters(self) -> bool:
        """Filters that narrow a list of cases (not a single identifier)."""
        return bool(self.districts or self.offence_patterns or self.status_patterns or self.has_time()
                    or self.person or self.station or self.has_amount())

    def has_amount(self) -> bool:
        return self.amount_min is not None or self.amount_max is not None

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
        f.person = [str(x)[:40] for x in (d.get("person") or [])][:5]
        f.station = str(d.get("station") or "")[:60]
        for key in ("amount_min", "amount_max"):
            try:
                v = float(d[key]) if d.get(key) is not None else None
                setattr(f, key, v if v is not None and 0 <= v < 1e13 else None)
            except (TypeError, ValueError):
                setattr(f, key, None)
        f.not_districts, f.not_offence, f.not_status = (d.get(k) is True for k in
                                                        ("not_districts", "not_offence", "not_status"))
        f.measure = d["measure"] if d.get("measure") in ("sum", "avg") else ""
        f.ignored = [str(x)[:40] for x in (d.get("ignored") or [])][:12]
        f.fir = str(d["fir"])[:20] if d.get("fir") else None
        f.vehicle = str(d["vehicle"])[:20] if d.get("vehicle") else None
        return f


def _find_districts(low: str, vocab: dict) -> list[tuple[str, int, int]]:
    """(district, start, end) for every district named in the question."""
    found: dict[str, tuple[str, int, int]] = {}
    known = {d.lower(): d for d in list(vocab.get("districts", [])) + MP_DISTRICTS if d}
    known.update(DISTRICT_ALIASES)
    for word, name in known.items():
        m = re.search(rf"\b{re.escape(word)}\b", low)
        if m:
            found.setdefault(name.lower(), (name, m.start(), m.end()))
    for hi, en in HINDI_DISTRICTS.items():
        # whole words only: "धार" must not match inside "धारा" (section) or "आधार" (Aadhaar)
        m = re.search(rf"(?<![{DEVA}]){hi}(?![{DEVA}])", low)
        if m:
            found.setdefault(en.lower(), (en, m.start(), m.end()))
    return list(found.values())


_STATION_WORD = r"(?:police station|police thana|thane|thana|p\.?s\.?|थाना|थाने)"
_PLACE = rf"[a-z{DEVA}]+"


def _norm_station(name: str) -> str:
    return re.sub(r"^(ps|police station|thana)\s+", "", name.strip().lower())


def _find_station(low: str, vocab: dict) -> tuple[str, int, int] | None:
    """A police station from the records ("Vijay Nagar"), or the words next to "thana" / "police station"."""
    districts = {d.lower() for d in MP_DISTRICTS}
    names = sorted({_norm_station(x) for x in vocab.get("stations", []) if x}, key=len, reverse=True)
    for n in names:
        if len(n) > 3 and n not in districts:
            m = re.search(rf"\b{re.escape(n)}\b", low)
            if m:
                return n, m.start(), m.end()
    for m in re.finditer(rf"(?<![a-z{DEVA}]){_STATION_WORD}(?![a-z{DEVA}])", low):
        after = re.match(rf"\s+({_PLACE}(?:\s+{_PLACE})?)", low[m.end():])
        before = re.search(rf"({_PLACE}(?:\s+{_PLACE})?)\s+$", low[:m.start()])
        for part, offset, words_from_end in ((before, 0, True), (after, m.end(), False)):
            if not part:
                continue
            words = part.group(1).split()
            while words and (words[0] in FILLER or words[0] in districts if words_from_end else words[-1] in FILLER):
                words.pop(0 if words_from_end else -1)
            if words and not any(w in FILLER for w in words):
                text = " ".join(words)
                at = low.index(text, offset) if not words_from_end else low.rindex(text, 0, m.start())
                return text, at, at + len(text)
    return None


_PLACE_WORD = re.compile(r"\b(colony|nagar|road|market|chowk|bazaa?r|temple|mandir|hospital|school|bank|bus|stand|railway|"
                         r"station|area|ward|gali|village|gaon)\b", re.I)


def _find_person(question: str, low: str, vocab: dict) -> tuple[list[str], list[str]]:
    """(name words as spelled in the records, words of the question they came from).
    A name is recognised when the records in scope contain it, or when two capitalised words that mean nothing
    else stand together ("Rakesh Mehra"): an unknown person must give 0 cases, never every case."""
    known = vocab.get("name_words") or set()
    words = [m.group(0) for m in WORD_RE.finditer(low)]
    best: list[tuple[str, str]] = []
    run: list[tuple[str, str]] = []
    for w in words + [""]:
        hit = match_name_word(w, known) if w else None
        if hit:
            run.append((w, hit))
            continue
        if len(run) > len(best):
            best = run
        run = []
    still_there = set(words)
    caps = [m.group(0).split() for m in re.finditer(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b", question)]
    for group in caps:
        phrase = re.escape(" ".join(group).lower())
        if _PLACE_WORD.search(" ".join(group)) or re.search(rf"\b(?:in|at|near)\s+{phrase}|{phrase}\s+(?:mein|me|m|par|area)\b",
                                                            question.lower()):
            continue        # "Arera Colony mein": a place, reported as unused instead of searched as a name
        unknown = [w.lower() for w in group if w.lower() in still_there and w.lower() not in NOT_A_NAME]
        if len(unknown) >= 2 and len(unknown) > len(best):
            best = [(w, w) for w in unknown]
    return [h for _, h in best], [w for w, _ in best]


def _cut(low: str, start: int, end: int) -> str:
    """Blank out a part already used by a filter, keeping every other position unchanged."""
    return low[:start] + " " * (end - start) + low[end:]


# extra words that belong to an offence, a status or a request, so they are not reported as unused
_KNOWN_WORDS = re.compile(
    r"^(?:fake|fraud\w*|theft\w*|stolen|stole|steal\w*|missing|calls?|online|jobs?|offers?|accidents?|chori|chor\w*|investigat\w*|courts?|closed?|open|solved|unsolved|"
    r"arrest\w*|giraft\w*|charge\w*|sheets?|driving|drunk|rash|house|ghar|chain|cyber|payments?|department\w*|"
    r"jaanch|chal\w*|band|khule|khatam|lambit|aaropi\w*|mulzim|ghatna\w*|vardaat|vaardat|road|sadak|swap|"
    r"except|excluding|other|without|alawa|alava|chhod\w*|isn't|aren't|wasn't|weren't|hasn't|haven't|never|non|"
    r"वाहन|गाड़ी|चोरी|सड़क|दुर्घटना|लंबित|बंद|अदालत|गिरफ्तार|जांच|जाँच|छोड़कर|धोखाधड़ी|ठगी|साइबर|फर्जी|कॉल|ऑनलाइन)$", re.I)


_VEHICLE_WORDS = re.compile(r"^(?:vehicles?|vahan|gaadi\w*|gadi\w*|cars?|bikes?|motorcycles?|scoot\w*)$", re.I)


def extract_filters(question: str, vocab: dict, anchor: date | None = None) -> Filters:
    """vocab = {'districts', 'offences', 'stations', 'name_words'} present in the user's scope.
    anchor = the date relative periods count back from (today, or the newest record in the prototype)."""
    f = Filters()
    low = question.lower()
    m = FIR_RE.search(question)
    if m:
        f.fir = m.group(0)
        low = _cut(low, m.start(), m.end())
    m = VEHICLE_RE.search(question)
    if m and not re.match(r"(?:rs|in|to)\b", m.group(0), re.I):
        f.vehicle = re.sub(r"\s+", "", m.group(0)).upper()
        low = _cut(low, m.start(), m.end())

    station = _find_station(low, vocab)
    if station:
        f.station = station[0]
        low = _cut(low, station[1], station[2])

    known_names = vocab.get("name_words") or set()
    for name, start, end in _find_districts(low, vocab):
        nxt = re.match(rf"\s+({_PLACE})", low[end:])
        # "Sagar Verma ke cases": Sagar is a first name here, not the district
        if (name.lower() in known_names or name == "Sagar") and nxt and match_name_word(nxt.group(1), known_names):
            continue
        f.districts.append(name)
        f.not_districts = f.not_districts or is_negated(low, start, end)
        low = _cut(low, start, end)

    f.amount_min, f.amount_max, low = extract_amount(low)

    # exact offence names present in the data first (e.g. "fake kyc call", "vehicle missing"), then synonyms
    spans = [(o, low.index(o.lower())) for o in vocab.get("offences", []) if o and len(o) > 3 and o.lower() in low]
    if spans:
        f.offence_patterns = [o.lower() for o, _ in spans]
        f.offence_label = ", ".join(o for o, _ in spans)
        f.not_offence = any(is_negated(low, at, at + len(o)) for o, at in spans)
        for o, at in spans:
            low = _cut(low, at, at + len(o))
    else:
        for pat, likes, label in OFFENCE_SYNONYMS:
            m = re.search(pat, low)
            if m:
                f.offence_patterns, f.offence_label = likes, label
                f.not_offence = is_negated(low, m.start(), m.end())
                low = _cut(low, m.start(), m.end())
                break
    for pat, likes, label in STATUS_SYNONYMS:
        m = re.search(pat, low)
        if m:
            f.status_patterns, f.status_label = likes, label
            f.not_status = is_negated(low, m.start(), m.end())
            low = _cut(low, m.start(), m.end())
            break

    if re.search(r"\b(average|avg|mean|ausat|ausatan)\b|औसत", low) and _MONEY_RE.search(low):
        f.measure = "avg"
    elif _MONEY_RE.search(low) and (COUNT_RE.search(low) or re.search(r"\bsum\b", low)):
        f.measure = "sum"

    span = extract_range(low)
    period = since = None
    if span:
        f.date_from, f.date_to, low = span
    else:
        period, since, low = extract_period(low)
    anchor = anchor or date.today()
    if period:
        start, end = resolve_period(period, anchor)
        f.period, f.date_from, f.date_to, f.anchored_on = period, start.isoformat(), end.isoformat(), anchor.isoformat()
    elif since:
        f.date_from = date(since[0], since[1], 1).isoformat()
    elif not span:
        m = re.search(r"\b(19|20)\d{2}\b", low)
        if m:
            f.year = int(m.group(0))
        for word in re.findall(rf"[a-zA-Z]+|[{DEVA}]+", low):
            if word in MONTHS:
                if word == "may" and not re.search(r"\b(in|of|during)\s+may\b|\bmay\s+(19|20)\d{2}", low):
                    continue  # "may" is usually the English verb
                if word in ("mar", "jun", "jul", "sep", "dec") and not f.year:
                    continue  # short forms count only next to a year ("jul 2025")
                f.month = MONTHS[word]
                low = re.sub(rf"(?<![a-z{DEVA}]){word}(?![a-z{DEVA}])", " ", low, count=1)
                break

    f.person, used = _find_person(question, low, vocab)
    left = [w for w in (m.group(0) for m in WORD_RE.finditer(low))
            if len(w) > 1 and w not in FILLER and w not in used and not _KNOWN_WORDS.match(w)
            and not (f.offence_patterns and _VEHICLE_WORDS.match(w))]
    f.ignored = list(dict.fromkeys(left))[:12]
    return f


# ---------------------------------------------------------------- intent
_MONEY_RE = re.compile(r"\b(amount|money|loss(?:es)?|lost|rashi|raqam|rupees|rupaye|paisa|paise|nuksan|value)\b|राशि|रकम|नुकसान", re.I)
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
                        r"summary of|summari[sz]e|saransh|kya likha|what does|policy|circular|aadesh|section|dhara|"
                        r"punish\w*|saza|penalty|fine|law|kanoon|define|definition|advice|suggest\w*|should|recommend\w*)\b|"
                        r"कैसे|क्यों|प्रक्रिया|नियम|सारांश|धारा|सज़ा|सजा|कानून|क़ानून", re.I)
LIMIT_RE = re.compile(r"\b(?:top|latest|recent|newest|first|pehle|naye|last)\s+(\d{1,3})\b"
                      rf"(?!\s*(?:{'|'.join(_UNITS.values())}))", re.I)


def row_limit(question: str, default: int = 25) -> int:
    m = LIMIT_RE.search(question)
    return max(1, min(int(m.group(1)), 100)) if m else default


# greetings and questions about the assistant itself: answered at once, no search
GREETING_RE = re.compile(
    r"^\W*(?:(?:hi+|hello+|hey+|namaste|namaskar|pranam|good (?:morning|afternoon|evening)|jai hind|ram ram|kaise ho|"
    r"kaise hain|kya haal|how are you|sir|ji|aap|bhai|नमस्ते|नमस्कार|जय हिंद|जय हिन्द|कैसे हो|कैसे हैं|आप)\W*)+$", re.I)
THANKS_RE = re.compile(r"^\W*(?:(?:thanks?|thank you|thank u|thnx|thx|dhanyavaad|dhanyawad|shukriya|bahut|very much|so much|"
                       r"a lot|ok|okay|okey|theek hai|thik hai|accha|acha|achha|great|good|nice|bye|got it|samajh gaya|"
                       r"sir|ji|धन्यवाद|शुक्रिया|ठीक है|बहुत|अच्छा)\W*)+$", re.I)
ABOUT_RE = re.compile(r"\b(who are you|what can you do|what do you do|how can you help|how do i use|what is this (app|system)|"
                      r"(aap|tum) kaun ho|(aap|tum) kaun hain|(aap|tum) kya kar sakt\w+|kya kya kar sakt\w+|kaise use kar\w+)\b|"
                      r"आप कौन|आप क्या कर सकते|क्या क्या कर सकते", re.I)
DRAFT_RE = re.compile(r"^\W*(?:please |kindly |mujhe |ek )?(?:draft|write|prepare|compose|likho|likh do)\b|"
                      r"\b(draft|write|prepare|compose|likho|likh do|likh kar|bana do|banao|taiyar karo)\b.{0,60}"
                      r"\b(letter|notice|application|email|mail|memo|note|summary|report|patra|prarthana)\b|"
                      r"\b(letter|notice|application|email|memo|patra)\b.{0,60}\b(draft|write|likho|likh do|banao|bana do|taiyar)\b|"
                      r"(पत्र|नोटिस|आवेदन|ईमेल).{0,60}(लिखो|लिखें|लिखिए|बनाओ|बनाएं|तैयार)", re.I)
# a question about who / when / where / why: needs reading, not a table
ASK_RE = re.compile(r"\b(who|whom|whose|when|where|why|what|kisne|kiska|kiski|kiske|kab|kahan|kahaan|kyon|kyun|kyu|"
                    r"kaun (hai|hain|tha|the|thi)|kya (hua|hai|tha|mila|kiya))\b|"
                    r"किसने|किसका|किसकी|कब|कहाँ|कहां|कौन (है|हैं|था|थे)|क्या (हुआ|है|था|मिला)", re.I)
COMPARE_RE = re.compile(r"\b(compare|comparison|versus|vs|tulna|which (district|year|month|offence|crime|station)|"
                        r"(kis|kaun ?se|kaun ?sa|konse|kon ?sa) (district|zile?|jile?|saal|apradh|offence)|"
                        r"sabse (zyada|jyada|adhik|kam)|most|highest|lowest|trend)\b|तुलना|किस जिले|किस ज़िले|सबसे (ज्यादा|ज़्यादा|अधिक|कम)",
                        re.I)


def chat_kind(question: str) -> str | None:
    """'greeting', 'thanks' or 'about' for small talk, else None."""
    if GREETING_RE.match(question):
        return "greeting"
    if THANKS_RE.match(question):
        return "thanks"
    if ABOUT_RE.search(question):
        return "about"
    return None


def detect_intent(question: str, filters: Filters, followup: bool = False) -> str:
    q = question
    has_count, has_list = bool(COUNT_RE.search(q)), bool(LIST_RE.search(q))
    noun, show, qa_hint = bool(CASE_NOUN_RE.search(q)), bool(SHOW_RE.search(q)), bool(QA_HINT_RE.search(q))
    narrow = filters.record_filters()
    if chat_kind(q):
        return "chat"
    if DRAFT_RE.search(q):
        return "draft"                          # "Draft a letter to the bank about FIR 318/2025"
    if filters.fir or filters.vehicle:          # one specific case: read the documents
        if has_count and noun and not filters.fir:
            return "count"
        return "list" if has_list and not filters.fir else "qa"
    if filters.measure:
        return "count"                          # "total amount lost in UPI fraud"
    if COMPARE_RE.search(q) and (noun or narrow) and not qa_hint:
        return "count"                          # "which district has more fraud, Indore or Bhopal?"
    if has_count and (noun or narrow or followup) and not (qa_hint and not noun):
        return "count"
    if qa_hint and not has_list:
        return "qa"                             # "cyber fraud complaint ka SOP kya hai?"
    if has_list and (noun or narrow or followup):
        return "list"
    if show and noun and (narrow or followup) and not re.search(r"\b(who|whom|why|kisne|kyon|kyun)\b", q, re.I):
        return "list"                           # "Ujjain ke fake KYC call ki details bhejo"
    if ASK_RE.search(q):
        return "qa"                             # "Who stole the jewellery in the Arera Colony burglary?"
    if filters.offence_patterns or filters.status_patterns or filters.date_from or filters.has_amount():
        return "list"                           # "Indore UPI fraud last 2 months"
    if (filters.districts or filters.person or filters.station or filters.has_time()) and noun:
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
    if chat_kind(question) or DRAFT_RE.search(question):
        return False
    short = len(question.split()) <= 9
    asks_cases = bool(CASE_NOUN_RE.search(question) or LIST_RE.search(question) or COUNT_RE.search(question)
                      or SHOW_RE.search(question))
    return short and asks_cases and not own.record_filters()


def merge_followup(current: Filters, previous: Filters) -> Filters:
    """Fill the filter groups the new question did not mention from the previous question's filters."""
    if not current.districts and previous.districts:
        current.districts, current.not_districts = list(previous.districts), previous.not_districts
        current.inherited.append("district")
    if not current.offence_patterns and previous.offence_patterns:
        current.offence_patterns, current.offence_label = list(previous.offence_patterns), previous.offence_label
        current.not_offence = previous.not_offence
        current.inherited.append("offence")
    if not current.status_patterns and previous.status_patterns:
        current.status_patterns, current.status_label = list(previous.status_patterns), previous.status_label
        current.not_status = previous.not_status
        current.inherited.append("status")
    if not current.person and previous.person:
        current.person = list(previous.person)
        current.inherited.append("person")
    if not current.station and previous.station:
        current.station = previous.station
        current.inherited.append("station")
    if not current.has_amount() and previous.has_amount():
        current.amount_min, current.amount_max = previous.amount_min, previous.amount_max
        current.inherited.append("amount")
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
