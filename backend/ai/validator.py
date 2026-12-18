"""Response validation.

1. Every citation must point to evidence that was actually supplied.
2. Every number, date, FIR number and full name in a cited sentence must occur in the passages it cites.
   This cannot prove that a sentence is right, but it catches invented facts behind a real-looking [1].
"""
import re

from .prompts import NOT_FOUND

_TAG = re.compile(r"\[(\d{1,2}(?:\s*,\s*\d{1,2})*|R)\]")


def is_refusal(text: str) -> bool:
    low = text.lower()
    return any(v.lower()[:30] in low for v in NOT_FOUND.values())


def evidence_list(hits: list[dict]) -> list[dict]:
    return [{"n": i, "doc_id": h["doc_id"], "filename": h["filename"], "location": h["location"],
             "department_id": h["department_id"], "matched_by": h.get("matched_by"), "score": h.get("score"),
             "snippet": h["content"][:600]}
            for i, h in enumerate(hits, start=1)]


_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_UNITS = {"lakh": 100_000, "lac": 100_000, "लाख": 100_000, "crore": 10_000_000, "करोड़": 10_000_000,
          "thousand": 1000, "hazar": 1000, "हजार": 1000, "हज़ार": 1000}
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_NAME = re.compile(r"\b[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){1,3}\b")
_GENERIC = set("""the this that officer police station crime branch cyber cell traffic case cases accused complainant victim
witness evidence report investigation madhya pradesh key details next steps summary missing information status date place
under pending court recovery recovered amount subject draft letter reference bank branch manager respected sir madam
investigating department first second fir not found source sources current vehicle name father address note january february
march april may june july august september october november december monday tuesday wednesday thursday friday saturday
sunday yours faithfully sincerely dear total main important what who when where how""".split())


def _numbers(text: str) -> set[str]:
    out = set()
    for raw in _NUM.findall(text.translate(_DIGITS)):
        whole = raw.replace(",", "").split(".")[0].lstrip("0") or "0"
        out.add(whole)
        out.add(raw.replace(",", "").rstrip("."))
    return out


def unsupported_facts(answer: str, hits: list[dict], question: str = "") -> list[str]:
    """Numbers and full names in cited sentences that the cited passages do not contain."""
    missing: list[str] = []
    asked = question.lower()
    for sentence in re.split(r"(?<=[.!?।])\s+(?=[^\[\s])|\n", answer.translate(_DIGITS)):
        tags = {int(x) for m in _TAG.finditer(sentence) if m.group(1) != "R" for x in re.findall(r"\d+", m.group(1))}
        cited = [hits[n - 1] for n in tags if 1 <= n <= len(hits)]
        if not cited:
            continue
        source = " ".join(f"{h['content']} {h['filename']} {h.get('title') or ''}" for h in cited)
        have, low = _numbers(source), source.lower()
        plain = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", _TAG.sub(" ", sentence)).replace("*", "")
        for m in _NUM.finditer(plain):
            raw = m.group(0).rstrip(",")
            value = raw.replace(",", "")
            whole = value.split(".")[0].lstrip("0") or "0"
            if len(whole) < 2 or whole in have or value in have or raw in question:
                continue
            unit = re.match(r"\s*([a-z]+|[ऀ-ॿ]+)", plain[m.end():].lower())
            mult = _UNITS.get(re.sub(r"s$", "", unit.group(1))) if unit else None
            if mult and str(int(round(float(value) * mult))) in have:
                continue
            missing.append(raw)
        # names can only be compared in the same script
        if sum(c.isascii() for c in source) > 0.7 * len(source):
            for m in _NAME.finditer(re.sub(r"^[^:]{0,40}:", " ", plain)):
                words = [w for w in m.group(0).lower().split() if w not in _GENERIC]
                if len(words) >= 2 and not any(w in low or w in asked for w in words):
                    missing.append(m.group(0))
    return list(dict.fromkeys(missing))[:6]


def validate(answer: str, hits: list[dict], records: dict | None = None,
             question: str = "") -> tuple[str, list[dict], list[str]]:
    """Keep only valid citations. [n] -> supplied evidence n; [R] -> the structured case-records result."""
    used, invalid = [], []

    def fix(m: re.Match) -> str:
        if m.group(1) == "R":
            if records:
                if "R" not in used:
                    used.append("R")
                return "[R]"
            invalid.append("R")
            return ""
        good = []
        for t in (x.strip() for x in m.group(1).split(",")):
            if t.isdigit() and 1 <= int(t) <= len(hits):
                good.append(t)
                if t not in used:
                    used.append(t)
            else:
                invalid.append(t)
        return "".join(f"[{t}]" for t in good)

    cleaned = _TAG.sub(fix, answer).strip()
    warnings = []
    if invalid:
        warnings.append(f"Removed {len(invalid)} citation(s) that did not match the supplied sources.")
    if not used and not is_refusal(cleaned):
        warnings.append("This answer has no valid citations - treat it as unverified.")
    unsupported = unsupported_facts(cleaned, hits, question) if hits else []
    if unsupported:
        warnings.append("Check before use - not found in the cited source: " + ", ".join(unsupported) + ".")
    citations = []
    for t in used:
        if t == "R":
            citations.append({"n": "R", "doc_id": None, "filename": "Case records search",
                              "location": f"{records['total']:,} matching rows", "department_id": "scope", "snippet": ""})
        else:
            h = hits[int(t) - 1]
            citations.append({"n": int(t), "doc_id": h["doc_id"], "filename": h["filename"],
                              "location": h["location"], "department_id": h["department_id"],
                              "snippet": h["content"][:600]})
    return cleaned, citations, warnings
