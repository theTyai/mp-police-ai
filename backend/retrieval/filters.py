"""Filters read from a question: district, offence, status, time, FIR, vehicle, person, police station, amount.

    extract_filters("Bhopal mein pichhle 2 mahine ke pending chori cases", vocab)
        -> Filters(districts=["Bhopal"], offence_label="theft", status_label="pending", date_from=..., ...)

Each filter that matches is blanked out of the question; the words left over go to Filters.ignored and are
shown to the officer, so a count never silently ignores part of the question.
"""
import re
from dataclasses import asdict, dataclass, field
from datetime import date

from .language import DEVA, FILLER, NOT_A_NAME, WORD_RE, is_negated, match_name_word
from .periods import _UNITS, MONTHS, extract_period, extract_range, resolve_period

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
FIR_RE = re.compile(r"\b\d{1,5}/(?:19|20)\d{2}\b")
VEHICLE_RE = re.compile(r"\b[A-Z]{2}\s?\d{1,2}\s?[A-Z]{1,3}\s?\d{3,4}\b", re.I)
# money words ("total amount lost") and count words ("kitne"); query_router also uses COUNT_RE
_MONEY_RE = re.compile(r"\b(amount|money|loss(?:es)?|lost|rashi|raqam|rupees|rupaye|paisa|paise|nuksan|value)\b|राशि|रकम|नुकसान", re.I)
COUNT_RE = re.compile(r"\b(how many|count|number of|total|statistics|stats|kitne|kitni|kitna|ginti|sankhya)\b|"
                      r"कितने|कितनी|संख्या|कुल", re.I)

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



# ---------------------------------------------------------------- the Filters object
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

