"""Text extraction for PDF, scanned PDF, DOCX, PPTX, XLSX/CSV, images and TXT.

Every extractor returns a list of Section(text, location, page_no) so that citations
can point back to a page, slide, sheet/rows or paragraph range.
"""
from dataclasses import dataclass
from pathlib import Path

from common import config

SUPPORTED = {".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".csv", ".txt",
             ".png", ".jpg", ".jpeg", ".tif", ".tiff"}

MIN_TEXT_CHARS_PER_PAGE = 25   # below this a PDF page is treated as scanned and OCR'd
ROWS_PER_SECTION = 20


@dataclass
class Section:
    text: str
    location: str
    page_no: int | None = None
    ocr: bool = False
    whole: bool = False      # table rows already packed to size: never cut again


# ---------- OCR ----------
def _ocr_image(img) -> str:
    if max(img.size) > config.OCR_MAX_SIDE:  # big photos: OCR a scaled copy (text stays readable, far faster)
        img = img.copy()
        img.thumbnail((config.OCR_MAX_SIDE, config.OCR_MAX_SIDE))
    import pytesseract
    import os
    if config.TESSERACT_CMD and Path(config.TESSERACT_CMD).exists():
        pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
    if config.TESSDATA_DIR:
        # Environment variable instead of --tessdata-dir: no quoting problems with Windows paths
        os.environ["TESSDATA_PREFIX"] = config.TESSDATA_DIR
    try:
        return pytesseract.image_to_string(img, lang=config.OCR_LANGS)
    except pytesseract.TesseractError:
        # Hindi data not installed -> fall back to English only
        return pytesseract.image_to_string(img, lang="eng")


# ---------- per-format extractors ----------
def extract_pdf(path: Path) -> list[Section]:
    sections: list[Section] = []
    try:
        import pymupdf as fitz  # PyMuPDF (new import name)
    except ImportError:
        try:
            import fitz  # older PyMuPDF versions
        except ImportError:
            fitz = None

    if fitz is None:  # fallback: text layer only, no OCR
        from pypdf import PdfReader
        for i, page in enumerate(PdfReader(str(path)).pages, start=1):
            sections.append(Section(page.extract_text() or "", f"page {i}", i))
        return sections

    from PIL import Image
    with fitz.open(str(path)) as doc:
        for i, page in enumerate(doc, start=1):
            text = page.get_text("text") or ""
            if len(text.strip()) >= MIN_TEXT_CHARS_PER_PAGE:
                sections.append(Section(text, f"page {i}", i))
                continue
            pix = page.get_pixmap(dpi=config.OCR_DPI)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            sections.append(Section(_ocr_image(img), f"page {i} (OCR)", i, ocr=True))
    return sections


def extract_docx(path: Path) -> list[Section]:
    import docx
    d = docx.Document(str(path))
    paras = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            paras.append(" | ".join(c.text.strip() for c in row.cells))
    # DOCX has no fixed pages, so cite paragraph ranges
    sections, block, start = [], [], 1
    for idx, p in enumerate(paras, start=1):
        block.append(p)
        if sum(len(x) for x in block) > config.CHUNK_CHARS or idx == len(paras):
            sections.append(Section("\n".join(block), f"paragraphs {start}-{idx}"))
            block, start = [], idx + 1
    return sections


def extract_pptx(path: Path) -> list[Section]:
    from pptx import Presentation
    sections = []
    for i, slide in enumerate(Presentation(str(path)).slides, start=1):
        parts = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                parts.append(shape.text_frame.text)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append("Speaker notes: " + notes)
        if parts:
            sections.append(Section("\n".join(parts), f"slide {i}", i))
    return sections


def _table_sections(df, label: str) -> list[Section]:
    """Pack whole rows into passages of about CHUNK_CHARS. A row is never cut, so a person, an amount and a status
    that belong to one case always stay together, and the location names exactly the rows inside."""
    df = df.dropna(how="all").fillna("")
    head = f"Table {label}"
    sections, block, first, last, size = [], [], 0, 0, 0

    def close():
        if block:
            sections.append(Section("\n".join([head, *block]), f"{label} rows {first}-{last}", whole=True))

    for i, (_, row) in enumerate(df.iterrows()):
        line = "; ".join(f"{c}: {row[c]}" for c in df.columns if str(row[c]).strip())
        number = i + 2                        # the header is row 1 of the spreadsheet
        if block and (size + len(line) > config.CHUNK_CHARS or len(block) >= ROWS_PER_SECTION):
            close()
            block, size = [], 0
        if not block:
            first = number
        block.append(line)
        last, size = number, size + len(line) + 1
    close()
    return sections


def extract_spreadsheet(path: Path) -> list[Section]:
    import pandas as pd
    if path.suffix.lower() == ".csv":
        return _table_sections(pd.read_csv(path, dtype=str), "csv")
    sections = []
    for sheet, df in pd.read_excel(path, sheet_name=None, dtype=str).items():
        sections.extend(_table_sections(df, f"sheet '{sheet}'"))
    return sections


def extract_image(path: Path) -> list[Section]:
    from PIL import Image
    with Image.open(path) as img:
        return [Section(_ocr_image(img.convert("RGB")), "image (OCR)", 1, ocr=True)]


def extract_txt(path: Path) -> list[Section]:
    return [Section(path.read_text(encoding="utf-8", errors="replace"), "text file", 1)]


def extract(path: Path) -> list[Section]:
    ext = path.suffix.lower()
    if ext not in SUPPORTED:
        raise ValueError(f"Unsupported file type: {ext}")
    if ext == ".pdf":
        sections = extract_pdf(path)
    elif ext == ".docx":
        sections = extract_docx(path)
    elif ext == ".pptx":
        sections = extract_pptx(path)
    elif ext in (".xlsx", ".xls", ".csv"):
        sections = extract_spreadsheet(path)
    elif ext == ".txt":
        sections = extract_txt(path)
    else:
        sections = extract_image(path)
    return [s for s in sections if s.text and s.text.strip()]
