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
Filters live in filters.py, time periods in periods.py. See tests/test_query_router.py for examples.
"""
import re
from datetime import date

from .filters import COUNT_RE, FIR_RE, VEHICLE_RE, Filters, extract_filters
from .periods import _UNITS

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


# ---------------------------------------------------------------- intent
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
