"""Response validation: every citation must point to evidence that was actually supplied."""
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


def validate(answer: str, hits: list[dict], records: dict | None = None) -> tuple[str, list[dict], list[str]]:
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
