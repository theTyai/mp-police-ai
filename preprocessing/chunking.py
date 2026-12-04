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
            current = current[-overlap:] + " " + u if overlap else u
        else:
            current = f"{current}\n{u}" if current else u
    if current.strip():
        chunks.append(current.strip())
    return chunks


def chunk_sections(sections: list[Section]) -> list[dict]:
    out = []
    for s in sections:
        for piece in split_text(s.text):
            out.append({"content": piece, "location": s.location, "page_no": s.page_no})
    for i, c in enumerate(out):
        c["chunk_index"] = i
    return out
