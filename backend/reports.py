"""DOCX report for an answer, with classification marking and source list."""
import io
import uuid
from datetime import datetime

from docx import Document
from docx.shared import Pt, RGBColor

from common import config

from .security import CurrentUser

MARKING = "RESTRICTED - PROTOTYPE DEMONSTRATION (SYNTHETIC DATA)"


def answer_report(user: CurrentUser, item: dict) -> tuple[str, bytes]:
    report_id = "RPT-" + uuid.uuid4().hex[:10].upper()
    doc = Document()
    for section in doc.sections:
        section.header.paragraphs[0].text = MARKING
        section.footer.paragraphs[0].text = f"{MARKING}  |  {report_id}"

    doc.add_heading("Evidence-Based Information Summary", level=1)
    meta = doc.add_table(rows=0, cols=2)
    meta.style = "Light Grid Accent 1"
    for label, value in [
        ("Report ID", report_id),
        ("Generated", datetime.now().strftime("%d-%m-%Y %H:%M")),
        ("Requested by", f"{user.full_name} ({user.username})"),
        ("Permitted scope", ", ".join(user.departments) + (" + own private records" if user.role == "principal" else "")),
        ("Model", (item.get("llm") or {}).get("model", "not called") + " (local)"),
        ("Database hosting", config.DB_LOCATION),
        ("Original file storage", config.STORAGE_LOCATION),
        ("Review status", "Not reviewed - requires officer verification"),
    ]:
        cells = meta.add_row().cells
        cells[0].text, cells[1].text = label, str(value)

    doc.add_heading("Question", level=2)
    doc.add_paragraph(item["question"])
    doc.add_heading("Answer", level=2)
    doc.add_paragraph(item["answer"])

    if item.get("warnings"):
        doc.add_heading("Validation notes", level=2)
        for w in item["warnings"]:
            p = doc.add_paragraph(w, style="List Bullet")
            p.runs[0].font.color.rgb = RGBColor(0xB0, 0x30, 0x00)

    doc.add_heading("Sources cited", level=2)
    if item.get("citations"):
        t = doc.add_table(rows=1, cols=4)
        t.style = "Light Grid Accent 1"
        for cell, h in zip(t.rows[0].cells, ["Tag", "Document", "Location", "Department"]):
            cell.text = h
        for c in item["citations"]:
            row = t.add_row().cells
            row[0].text, row[1].text, row[2].text, row[3].text = (
                f'[{c.get("n", c.get("tag", ""))}]', c["filename"], c["location"], c["department_id"])
    else:
        doc.add_paragraph("No sources cited.")

    doc.add_heading("Method", level=2)
    doc.add_paragraph(
        "Permitted documents were retrieved with hybrid search (exact identifiers, full-text and "
        "semantic vectors) under database row-level security. A local language model wrote the "
        "answer from that evidence only. Citations were checked against the supplied evidence.")
    for p in doc.paragraphs:
        for r in p.runs:
            r.font.size = r.font.size or Pt(11)

    buf = io.BytesIO()
    doc.save(buf)
    return report_id, buf.getvalue()
