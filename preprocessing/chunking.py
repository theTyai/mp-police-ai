"""Split extracted sections into overlapping chunks, keeping the source location."""
import re

from common import config

from .extractors import Section

_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+")


def _normalise(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_text(text: str, size: int | None = None, overlap: int | None = None) -> list[str]:
    size = size or config.CHUNK_CHARS
    overlap = config.CHUNK_OVERLAP if overlap is None else overlap
    text = _normalise(text)
    if len(text) <= size:
        return [text] if text else []
    pieces = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    # break very long paragraphs into sentences
    units: list[str] = []
    for p in pieces:
        units.extend(_SENTENCE_END.split(p) if len(p) > size else [p])
    chunks, current = [], ""
    for u in units:
        while len(u) > size:  # a single unit longer than size: hard split
            chunks.append(u[:size])
            u = u[size - overlap:]
        if len(current) + len(u) + 1 > size and current:
            chunks.append(current.strip())
            tail = current[-overlap:] if overlap else ""
            tail = tail[tail.find(" ") + 1:] if " " in tail else tail      # start the overlap at a whole word
            current = f"{tail} {u}" if tail else u
        else:
            current = f"{current}\n{u}" if current else u
    if current.strip():
        chunks.append(current.strip())
    return chunks


_FIR = re.compile(r"\b\d{1,5}/(?:19|20)\d{2}\b")
MAX_WHOLE = 4000


def header(title: str, text: str) -> str:
    """One line put on top of every passage, so page 5 of a report still says which report and which FIR it is.
    The FIR number is added only when the document is clearly about one case."""
    firs = list(dict.fromkeys(_FIR.findall(text)))
    title = re.sub(r"\s+", " ", (title or "").strip())[:150]
    fir = f" | FIR {firs[0]}" if len(firs) == 1 and firs[0] not in title else ""
    return f"[Document: {title}{fir}]\n" if title else ""


def chunk_sections(sections: list[Section], title: str = "") -> list[dict]:
    head = header(title, "\n".join(s.text for s in sections))
    out = []
    for s in sections:
        pieces = [_normalise(s.text)] if s.whole and len(s.text) <= MAX_WHOLE else split_text(s.text)
        for piece in pieces:
            out.append({"content": head + piece, "location": s.location, "page_no": s.page_no})
    for i, c in enumerate(out):
        c["chunk_index"] = i
    return out
