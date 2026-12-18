"""Small language helpers for the question router: filler words, negation, names, Hindi -> Latin spelling.

Plain rules only (no model, no database), so everything here is fast and unit-tested.
"""
import difflib
import re

DEVA = "ऀ-ॿ"
WORD_RE = re.compile(rf"[A-Za-z]+(?:'[a-z]+)?|[{DEVA}]+")

# Words that carry no filter. Anything outside this list that no filter used is reported to the officer
# ("I did not use these words"), so a count can never silently ignore part of the question.
FILLER = set("""
a an the of in on at to for from by with and or is are was were be been being do does did has have had having i me my
mine we us our you your he she it its they them their this that these those there here which what who whom whose when
where why how many much any all every each some no not yes please kindly ok okay okey umm um hmm hey hi hello sir madam ji
about into within during between since till until upto up as per than then so also only just still now yet ever can could
would should will shall may might must let lets if but very more most less least highest lowest max maximum min minimum
show list give tell find get fetch send share display provide search see view want need know look check count number total
sum average avg mean overall statistics stats breakdown wise detail details info information summary report reports data
record records register registers entry entries case cases fir firs complaint complaints incident incidents file files
matter matters crime crimes offence offences offense offenses type types category kind district districts station stations
police thana thane ps department dept departments scope area city state status amount amounts money rupees rs inr value
loss lost recorded registered reported filed pending latest recent newest new old oldest first last top year years month
months week weeks day days date dates today yesterday time period compare comparison versus vs difference same different
person people persons name named accused victim complainant involved related relating regarding against happened happen
came come done made under over above below one two three four five six seven eight nine ten
hai hain h he ho hoga hogi honge tha thi the kya kyu kyun kyon kaun kon kaunsa kaunsi kaunse konsa konse konsi kis kisne
kiska kiski kiske kab kahan kahaan kaise kitne kitni kitna mein mei main me m mai ka ki ke ko k se s par pe ne aur ya bhi
hi to toh tho na nahi nahin nai batao bataiye batana bata batayein do dedo de dena dijiye dikhao dikhaiye dikhana dikha
karo kariye karna kar karke chahiye wala wali wale waale gaya gayi gaye raha rahi rahe hua hui hue huwa huwe huye hue
hona uska uski uske unka unki unke iska iski iske inka inke inki yeh ye y woh wo voh jo jis jin saare sare sabhi sab
tamam poora poori pure poore puri koi kuch abhi ab tak baad pehle pahle liye hum hume humein hamare hamara mujhe mujhko
aap aapke apne apna apni kripya jaankari jankari mere meri mera bhejna bhejo bhej bhejiye nikalo aaye aaya aayi inme
inmein unme unmein isme ismein usme usmein vivaran byora ek teen char paanch das zyada jyada jada adhik kam sabse upar
neeche darj mamle maamle mamla maamla mamlon shikayat shikayatein shikayaten shikayate apradh zila zile jila jile vibhag
naam vyakti log logon sankhya ginti kul suchi soochi haal tareekh tarikh saal mahina mahine hafte hafta din aaj kal
khilaf sambandhit mile mila mili milega list kijiye karein kare karen dekhna dekho dikhayein dikhaye sakte sakta sakti
hisaab hisab baare involve involves involving anusar tulna aapka lakh lac lakhs crore hazar hazaar thousand rupaye rupay rupee rashi raqam nuksan jaise
का की के को से में मे पर ने और या भी ही तो है हैं हो था थी थे यह ये वह वे वो इस उस इन उन इसका इसकी इसके उसका उसकी उसके
इनमें उनमें इसमें उसमें क्या क्यों कौन कौनसा कौनसे कौन-सा सा सी किस किसने कब कहाँ कहां कैसे कितने कितनी कितना कितनों बताओ
बताइए बताइये बताएं बताएँ बता दिखाओ दिखाइए दिखाइये दिखाएं दिखाएँ दिखा दो दें दीजिए दीजिये भेजो भेजें भेज चाहिए चाहिये
मुझे मुझको हमें हमारे मेरे मेरी मेरा आप आपके अपने सभी सारे सब सारी कुल पूरी पूरे सूची विवरण ब्योरा जानकारी संख्या
मामला मामले मामलों केस केसों शिकायत शिकायतें शिकायतों रिकॉर्ड एफआईआर प्राथमिकी दर्ज अपराध अपराधों घटना घटनाएं घटनाओं
जिला जिले ज़िला ज़िले थाना थाने विभाग स्थिति राशि रकम रुपये रुपए नाम व्यक्ति लोग लोगों बारे संबंधित सम्बंधित जुड़े जुड़ी
गया गई गए गयी हुआ हुई हुए रहा रही रहे आए आया आई आये करो करें करना कर किया किए की गई साल वर्ष महीने महीना महीनों माह
दिन दिनों सप्ताह हफ्ते आज कल अब तक अभी पहले बाद लिए साथ ज्यादा ज़्यादा अधिक कम सबसे ऊपर नीचे कोई कुछ नहीं नही न मत एक
दो तीन नए नये नया पुराने अवधि तारीख तारीख़ लाख करोड़ हजार हज़ार अलावा वाले वाली वाला हाल ताजा ताज़ा जो जिन जिस
""".split())

# Never a person, even when a register happens to contain the word in its name column.
NOT_A_NAME = FILLER | set("unknown unidentified nil none na victim suspect".split())

# ---------------------------------------------------------------- negation
_NEG_BEFORE = re.compile(r"(?:\b(?:not|isn't|aren't|wasn't|weren't|hasn't|haven't|never|except|excluding|without|non)\b|"
                         r"\bother than\b)\s*(?:yet|been|be|the|any|in|are|is|were|being|from|already|-)*\s*$", re.I)
_NEG_AFTER = re.compile(rf"^\s*(?:(?:ke|hua|hue|hui|ho|gaya|gaye|ki|cases?|के|हुए|हुआ|हुई)\s+){{0,2}}"
                        rf"(?:nahi|nahin|nai|alawa|alava|chhodkar|chhod\s+kar|नहीं|नही|अलावा|छोड़कर)(?![a-z{DEVA}])", re.I)
_OR_NOT = re.compile(r"\b(?:ya|or)\s*$|या\s*$", re.I)


def is_negated(text: str, start: int, end: int) -> bool:
    """True for "not closed", "except Bhopal", "band nahi hue", "Bhopal ke alawa" around text[start:end]."""
    if _NEG_BEFORE.search(text[max(0, start - 40):start]):
        return True
    after = text[end:end + 40]
    m = _NEG_AFTER.match(after)
    return bool(m) and not _OR_NOT.search(after[:m.start()])


# ---------------------------------------------------------------- Hindi names -> Latin spelling
_CONS = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh",
              "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d",
              "ध": "dh", "न": "n", "प": "p", "फ": "f", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r",
              "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h", "ड़": "r", "ढ़": "rh"}
_SIGNS = {"ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
          "ॉ": "o"}
_VOWELS = {"अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o",
           "औ": "au", "ऑ": "o"}


def to_latin(word: str) -> str:
    """Approximate Roman spelling of a Hindi name: राहुल -> rahul, शर्मा -> sharma, मोहन -> mohan."""
    out, i = [], 0
    while i < len(word):
        ch = word[i]
        if ch in _CONS:
            out.append(_CONS[ch])
            nxt = word[i + 1] if i + 1 < len(word) else ""
            if nxt == "़":
                i += 1
                nxt = word[i + 1] if i + 1 < len(word) else ""
            if nxt == "्":
                i += 1
            elif nxt not in _SIGNS and nxt:        # inherent "a", silent at the end of a word
                out.append("a")
        elif ch in _SIGNS:
            out.append(_SIGNS[ch])
        elif ch in _VOWELS:
            out.append(_VOWELS[ch])
        elif ch in "ंँ":
            out.append("n")
        i += 1
    return "".join(out)


def match_name_word(word: str, known: set) -> str | None:
    """The spelling used in the records for one word of the question, or None if no record has such a name."""
    low = word.lower()
    if low in NOT_A_NAME or len(low) < 3:
        return None
    if low in known:
        return low
    if re.match(rf"[{DEVA}]", word):
        near = difflib.get_close_matches(to_latin(word), known, n=1, cutoff=0.82)
        return near[0] if near else None
    return None
