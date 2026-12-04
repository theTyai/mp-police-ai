"""Generate a large SYNTHETIC corpus (default about 1 GB) for load and ingestion testing.

  python -m preprocessing.generators.bulk_data                 # ~1 GB into data/bulk_docs
  python -m preprocessing.generators.bulk_data --target-gb 0.2 # smaller test run

Everything is fictitious and watermarked "SYNTHETIC". Person images are drawn silhouettes, not real faces.
Names, identifiers, phone numbers and events are generated; any resemblance to real people is coincidental.

Output: data/bulk_docs/<files> + data/bulk_docs/manifest.csv (department, visibility, owner for each file).
"""
import argparse
import csv
import io
import random
import sys
import textwrap
import time
from datetime import date, timedelta
from pathlib import Path

from common import config  # noqa: E402

import numpy as np  # noqa: E402  (installed with pandas)
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

OUT = config.DATA_DIR / "bulk_docs"
WATERMARK = "SYNTHETIC TEST DATA - NOT A REAL RECORD"

# ---------------------------------------------------------------- vocabulary
FIRST = ["Rahul", "Amit", "Sunil", "Rakesh", "Deepak", "Manoj", "Vikas", "Sanjay", "Arjun", "Rohit", "Pankaj",
         "Ajay", "Vivek", "Nitin", "Ankit", "Saurabh", "Gaurav", "Ravi", "Mukesh", "Dinesh", "Priya", "Neha",
         "Pooja", "Kavita", "Sunita", "Rekha", "Anjali", "Seema", "Meena", "Ritu", "Shweta", "Nisha", "Asha",
         "Imran", "Salman", "Farhan", "Ayesha", "Sana", "Harpreet", "Gurpreet", "Joseph", "Mary"]
LAST = ["Sharma", "Verma", "Yadav", "Patel", "Tiwari", "Mishra", "Gupta", "Singh", "Chouhan", "Rajput", "Kushwaha",
        "Dubey", "Pandey", "Jain", "Agrawal", "Thakur", "Saxena", "Shrivastava", "Malviya", "Patidar", "Khan",
        "Qureshi", "Ahirwar", "Lodhi", "Meena", "Bhadoria", "Tomar", "Parmar"]
DEPTS = {
    "D01": ("Crime Branch", ["Bhopal", "Sehore", "Raisen", "Vidisha"],
            ["House burglary", "Robbery", "Chain snatching", "Motorcycle theft", "Cheating", "Assault"]),
    "D02": ("Cyber Cell", ["Indore", "Ujjain", "Dewas", "Dhar"],
            ["UPI fraud", "Fake KYC call", "Fake job offer", "Sextortion", "Online shopping fraud", "SIM swap"]),
    "D03": ("Traffic Police", ["Jabalpur", "Katni", "Narsinghpur", "Seoni"],
            ["Road accident", "Hit and run", "Vehicle missing", "Drunk driving", "Overloading", "Rash driving"]),
}
STATIONS = ["City Kotwali", "Civil Lines", "Kolar", "Habibganj", "TT Nagar", "Vijay Nagar", "Palasia", "Madan Mahal",
            "Gorakhpur", "Ranjhi", "Kotwali", "Industrial Area", "Railway Station", "Bus Stand"]
VEHICLES = ["motorcycle", "scooter", "car", "pickup van", "delivery van", "truck", "auto-rickshaw", "tractor"]
COLOURS = ["black", "white", "red", "grey", "blue", "silver", "maroon"]
STATUSES = ["Under investigation", "Charge-sheeted", "Closed", "Pending in court", "Accused arrested"]
DIST_CODE = {"Bhopal": "04", "Sehore": "37", "Raisen": "38", "Vidisha": "40", "Indore": "09", "Ujjain": "13",
             "Dewas": "41", "Dhar": "11", "Jabalpur": "20", "Katni": "21", "Narsinghpur": "49", "Seoni": "22"}
HINDI_OFFENCE = {"Motorcycle theft": "मोटरसाइकिल चोरी", "House burglary": "घर में चोरी", "UPI fraud": "यूपीआई धोखाधड़ी",
                 "Road accident": "सड़क दुर्घटना", "Chain snatching": "चेन स्नैचिंग", "Vehicle missing": "वाहन गुम",
                 "Fake KYC call": "फर्जी केवाईसी कॉल", "Hit and run": "हिट एंड रन"}

rnd = random.Random(20261204)
manifest: list[dict] = []


# ---------------------------------------------------------------- helpers
def font(size):
    for name in ("arial.ttf", "Arial.ttf", "DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                 "C:/Windows/Fonts/arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def person():
    first, last = rnd.choice(FIRST), rnd.choice(LAST)
    dob = date(1965, 1, 1) + timedelta(days=rnd.randint(0, 365 * 40))
    return {"name": f"{first} {last}", "father": f"{rnd.choice(FIRST[:20])} {last}", "dob": dob.strftime("%d-%m-%Y"),
            "sid": f"SID-{rnd.randint(100000, 999999)}", "phone": f"SYN-PH-{rnd.randint(1000, 9999)}",
            "gender": "Female" if first in FIRST[20:33] or first in ("Ayesha", "Sana", "Mary") else "Male"}


def case(dept=None):
    dept = dept or rnd.choice(list(DEPTS))
    dname, districts, offences = DEPTS[dept]
    district = rnd.choice(districts)
    d = date(2023, 1, 1) + timedelta(days=rnd.randint(0, 1050))
    return {"dept": dept, "dept_name": dname, "district": district, "station": rnd.choice(STATIONS),
            "fir": f"{rnd.randint(100, 2999)}/{d.year}", "date": d.strftime("%d-%m-%Y"), "offence": rnd.choice(offences),
            "status": rnd.choice(STATUSES),
            "vehicle": f"MP{DIST_CODE[district]}{rnd.choice('ABCDEFGHKLMNPRS')}{rnd.choice('ABCDEFGHKLMNPRS')}"
                       f"{rnd.randint(1000, 9999)}",
            "vtype": rnd.choice(VEHICLES), "colour": rnd.choice(COLOURS), "amount": rnd.randint(5, 900) * 1000,
            "io": f"SI {rnd.choice(FIRST[:20])} {rnd.choice(LAST)}"}


def visibility(dept):
    """Most files are department-wide; a few are private to an officer or to the principal."""
    r = rnd.random()
    if r < 0.04:
        return "HQ", "private", "principal"
    if r < 0.07:
        return dept, "private", {"D01": "dept1", "D02": "dept2", "D03": "dept3"}[dept]
    return dept, "department", ""


def register(path: Path, dept: str, title: str):
    d, vis, owner = visibility(dept)
    manifest.append({"filename": path.name, "department_id": d, "visibility": vis, "owner": owner, "title": title})


def narrative(c, p, n_paras):
    lines = [
        f"On {c['date']} a complaint was received at Police Station {c['station']}, {c['district']}, and FIR No. "
        f"{c['fir']} was registered under the head '{c['offence']}'.",
        f"The person named in the complaint is {p['name']}, son/daughter of {p['father']}, date of birth {p['dob']}, "
        f"synthetic identity number {p['sid']}.",
        f"A {c['colour']} {c['vtype']} bearing registration number {c['vehicle']} is connected with the incident.",
        f"The estimated loss or value involved is Rs {c['amount']:,}.",
        f"The investigating officer {c['io']} visited the spot, recorded statements of two witnesses and requested "
        f"CCTV footage from nearby shops.",
        f"Mobile tower data and call records were requested from the service provider for the period around "
        f"{c['date']}.",
        f"The current status of the case is: {c['status']}. The next review is scheduled within thirty days.",
        f"Note: officers must verify identity using father's name, date of birth and identity number before linking "
        f"this record with any other person named {p['name']}.",
    ]
    extra = [
        "Neighbours reported seeing two unknown persons in the area late at night.",
        "The complainant stated that the item was last seen in the evening before the incident.",
        "A notice was issued to the pawn brokers and second-hand dealers of the district.",
        "The seized items were sealed and deposited in the police station malkhana.",
        "Fingerprint experts examined the spot; chance prints were lifted for comparison.",
        "The bank was requested to freeze the beneficiary account and share KYC details.",
        "Check posts on the district border were alerted with the vehicle description.",
        "The medical examination report of the injured person was obtained from the district hospital.",
    ]
    paras = lines[:]
    while len(paras) < n_paras:
        paras.append(rnd.choice(extra))
    rnd.shuffle(paras[3:])
    return paras[:max(n_paras, 4)]


def avatar(size=600):
    """A drawn silhouette, clearly not a photograph of a real person."""
    bg = tuple(rnd.randint(150, 230) for _ in range(3))
    img = Image.new("RGB", (size, size), bg)
    d = ImageDraw.Draw(img)
    skin = rnd.choice([(224, 172, 105), (198, 134, 66), (141, 85, 36), (255, 205, 148), (170, 110, 60)])
    shirt = tuple(rnd.randint(20, 160) for _ in range(3))
    d.ellipse([size * .10, size * .62, size * .90, size * 1.25], fill=shirt)               # shoulders
    d.rectangle([size * .42, size * .50, size * .58, size * .66], fill=skin)               # neck
    d.ellipse([size * .30, size * .14, size * .70, size * .58], fill=skin)                 # head
    hair = rnd.choice([(20, 20, 20), (60, 40, 20), (90, 90, 90)])
    d.chord([size * .28, size * .10, size * .72, size * .42], 180, 360, fill=hair)         # hair
    d.text((size * .05, size * .03), "SYNTHETIC", fill=(120, 0, 0), font=font(int(size * .07)))
    return img


def scene_photo(w, h, caption_lines):
    """Noisy synthetic 'evidence photo' with a readable caption strip (noise keeps JPEGs realistically large)."""
    top = np.array([rnd.randint(60, 200) for _ in range(3)], dtype=np.float32)
    bottom = np.array([rnd.randint(20, 120) for _ in range(3)], dtype=np.float32)
    t = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    arr = (top * (1 - t) + bottom * t) * np.ones((1, w, 1), dtype=np.float32)
    img = Image.fromarray(arr.clip(0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    for _ in range(rnd.randint(6, 14)):  # shapes standing in for objects / vehicles / buildings
        x0, y0 = rnd.randint(0, w - 200), rnd.randint(0, int(h * .75))
        x1, y1 = x0 + rnd.randint(150, w // 3), y0 + rnd.randint(100, h // 3)
        colour = tuple(rnd.randint(0, 255) for _ in range(3))
        (d.rectangle if rnd.random() < .5 else d.ellipse)([x0, y0, x1, y1], fill=colour)
    img = img.filter(ImageFilter.GaussianBlur(2))
    noise = np.random.default_rng(rnd.randint(0, 10**9)).normal(0, 18, (h, w, 3))
    arr = (np.asarray(img, dtype=np.float32) + noise).clip(0, 255).astype(np.uint8)
    img = Image.fromarray(arr)
    d = ImageDraw.Draw(img)
    strip = int(h * 0.16)
    d.rectangle([0, h - strip, w, h], fill=(255, 255, 255))
    f = font(max(28, strip // (len(caption_lines) + 1)))
    y = h - strip + 12
    for line in caption_lines:
        d.text((30, y), line, fill=(0, 0, 0), font=f)
        y += int(f.size * 1.25) if hasattr(f, "size") else 40
    return img


def jpeg_bytes(img, quality=88):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


# ---------------------------------------------------------------- generators
def gen_profile(i):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    c, p = case(), person()
    path = OUT / f"{c['dept']}_person_profile_{i:05d}.pdf"
    cv = canvas.Canvas(str(path), pagesize=A4)
    W, H = A4
    cv.setFont("Helvetica-Bold", 14)
    cv.drawString(50, H - 60, f"{c['dept_name']} - Person Record (SYNTHETIC)")
    cv.drawImage(ImageReader(io.BytesIO(jpeg_bytes(avatar(), 90))), 50, H - 290, 200, 200)
    rows = [("Name", p["name"]), ("Father's name", p["father"]), ("Gender", p["gender"]), ("Date of birth", p["dob"]),
            ("Synthetic ID", p["sid"]), ("Phone", p["phone"]), ("District", c["district"]),
            ("Linked FIR", c["fir"]), ("Offence", c["offence"]), ("Police station", c["station"]),
            ("Vehicle", f"{c['colour']} {c['vtype']} {c['vehicle']}"), ("Case status", c["status"])]
    cv.setFont("Helvetica", 11)
    y = H - 110
    for k, v in rows:
        cv.drawString(270, y, f"{k}: {v}")
        y -= 18
    y = H - 330
    for para in narrative(c, p, 5):
        for line in textwrap.wrap(para, 95):
            cv.drawString(50, y, line)
            y -= 14
        y -= 6
    cv.setFont("Helvetica-Oblique", 9)
    cv.drawString(50, 40, WATERMARK)
    cv.save()
    register(path, c["dept"], f"Person record {p['name']} ({c['fir']})")


def gen_report(i):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    c, p = case(), person()
    path = OUT / f"{c['dept']}_investigation_report_{i:05d}.pdf"
    cv = canvas.Canvas(str(path), pagesize=A4)
    W, H = A4
    pages = rnd.randint(4, 12)
    photo_pages = set(rnd.sample(range(1, pages + 1), k=min(2, pages)))
    for pno in range(1, pages + 1):
        cv.setFont("Helvetica-Bold", 12)
        cv.drawString(50, H - 50, f"{c['dept_name']} {c['district']} - Investigation Report FIR {c['fir']}")
        cv.setFont("Helvetica", 8)
        cv.drawRightString(W - 50, H - 50, f"Page {pno} of {pages}")
        y = H - 80
        if pno in photo_pages:
            img = scene_photo(1600, 1200, [f"Scene photo FIR {c['fir']}", f"{c['station']}, {c['district']}"])
            cv.drawImage(ImageReader(io.BytesIO(jpeg_bytes(img, 85))), 50, H - 420, 400, 300)
            y = H - 440
        cv.setFont("Helvetica", 10)
        for para in narrative(c, p, rnd.randint(4, 7)):
            for line in textwrap.wrap(para, 100):
                if y < 60:
                    break
                cv.drawString(50, y, line)
                y -= 13
            y -= 6
        cv.setFont("Helvetica-Oblique", 8)
        cv.drawString(50, 30, WATERMARK)
        cv.showPage()
    cv.save()
    register(path, c["dept"], f"Investigation report FIR {c['fir']} ({c['offence']})")


def gen_scanned(i):
    c, p = case(), person()
    path = OUT / f"{c['dept']}_scanned_case_file_{i:05d}.pdf"
    pages = []
    for pno in range(rnd.randint(2, 5)):
        w, h = 1240, 1754  # A4 at 150 dpi
        img = Image.new("L", (w, h), 245)
        d = ImageDraw.Draw(img)
        f = font(26)
        y = 90
        header = [f"{c['dept_name'].upper()} - CASE FILE (SCANNED COPY)", f"FIR No. {c['fir']}  Date {c['date']}",
                  f"Police Station {c['station']}, District {c['district']}", f"Page {pno + 1}", WATERMARK]
        for line in header + narrative(c, p, 5):
            for part in textwrap.wrap(line, 72):
                d.text((80, y), part, fill=25, font=f)
                y += 36
            y += 10
        arr = np.asarray(img, dtype=np.float32) + np.random.default_rng(rnd.randint(0, 10**9)).normal(0, 12, (h, w))
        img = Image.fromarray(arr.clip(0, 255).astype(np.uint8)).rotate(rnd.uniform(-1.2, 1.2), fillcolor=245)
        pages.append(img.filter(ImageFilter.GaussianBlur(0.5)).convert("RGB"))
    pages[0].save(path, "PDF", resolution=150.0, save_all=True, append_images=pages[1:], quality=80)
    register(path, c["dept"], f"Scanned case file FIR {c['fir']}")


def gen_photo(i):
    c = case()
    path = OUT / f"{c['dept']}_evidence_photo_{i:05d}.jpg"
    img = scene_photo(3264, 2448, [
        f"EVIDENCE PHOTO EV-{rnd.randint(10000, 99999)}   FIR {c['fir']}   {c['date']}",
        f"PS {c['station']}, {c['district']} - {c['offence']}",
        f"Seized: {c['colour']} {c['vtype']} {c['vehicle']}",
        WATERMARK,
    ])
    img.save(path, "JPEG", quality=92)
    register(path, c["dept"], f"Evidence photo FIR {c['fir']}")


def gen_docx(i):
    import docx
    from docx.shared import Inches
    c, p = case(), person()
    path = OUT / f"{c['dept']}_case_note_{i:05d}.docx"
    d = docx.Document()
    d.add_heading(f"Case Note - FIR {c['fir']} ({c['offence']})", level=1)
    d.add_paragraph(WATERMARK)
    for para in narrative(c, p, rnd.randint(5, 9)):
        d.add_paragraph(para)
    for _ in range(rnd.randint(1, 3)):
        img = scene_photo(1600, 1200, [f"Attachment FIR {c['fir']}", c["district"]])
        d.add_picture(io.BytesIO(jpeg_bytes(img, 85)), width=Inches(5))
    t = d.add_table(rows=1, cols=2)
    t.style = "Table Grid"
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Field", "Value"
    for k in ("fir", "district", "station", "status", "vehicle"):
        r = t.add_row().cells
        r[0].text, r[1].text = k, str(c[k])
    d.save(str(path))
    register(path, c["dept"], f"Case note FIR {c['fir']}")


def gen_xlsx(i):
    import pandas as pd
    dept = rnd.choice(list(DEPTS))
    path = OUT / f"{dept}_case_register_{i:05d}.xlsx"
    rows = []
    for _ in range(rnd.randint(150, 500)):
        c, p = case(dept), person()
        rows.append([c["fir"], c["date"], c["district"], c["station"], c["offence"], p["name"], p["father"], p["sid"],
                     c["vehicle"], c["amount"], c["status"]])
    df = pd.DataFrame(rows, columns=["FIR No", "Date", "District", "Police Station", "Offence", "Person", "Father",
                                     "Synthetic ID", "Vehicle", "Amount (Rs)", "Status"])
    with pd.ExcelWriter(path) as xw:
        df.to_excel(xw, sheet_name="Register", index=False)
        pd.DataFrame([["Note", WATERMARK]], columns=["Field", "Value"]).to_excel(xw, sheet_name="Info", index=False)
    register(path, dept, f"{DEPTS[dept][0]} case register #{i}")


def gen_csv(i):
    dept = rnd.choice(list(DEPTS))
    path = OUT / f"{dept}_complaints_export_{i:05d}.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Complaint ID", "Date", "District", "Type", "Complainant", "Amount (Rs)", "Remarks"])
        for _ in range(rnd.randint(100, 400)):
            c, p = case(dept), person()
            w.writerow([f"CMP-{rnd.randint(100000, 999999)}", c["date"], c["district"], c["offence"], p["name"],
                        c["amount"], rnd.choice(["Under verification", "Forwarded to PS", "Closed", "FIR registered"])])
    register(path, dept, f"{DEPTS[dept][0]} complaints export #{i}")


def gen_pptx(i):
    from pptx import Presentation
    from pptx.util import Inches
    dept = rnd.choice(list(DEPTS))
    path = OUT / f"{dept}_monthly_briefing_{i:05d}.pptx"
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = f"{DEPTS[dept][0]} - Monthly Briefing #{i}"
    s.placeholders[1].text = WATERMARK
    for _ in range(rnd.randint(4, 7)):
        c = case(dept)
        s = prs.slides.add_slide(prs.slide_layouts[5])
        s.shapes.title.text = f"{c['offence']} - {c['district']} (FIR {c['fir']})"
        img = scene_photo(1600, 1200, [f"FIR {c['fir']}", f"{c['station']}, {c['district']}"])
        s.shapes.add_picture(io.BytesIO(jpeg_bytes(img, 85)), Inches(1), Inches(1.6), width=Inches(5.5))
        s.notes_slide.notes_text_frame.text = (f"Status {c['status']}. Vehicle {c['vehicle']}. "
                                               f"Investigating officer {c['io']}.")
    prs.save(path)
    register(path, dept, f"{DEPTS[dept][0]} monthly briefing #{i}")


def gen_hindi(i):
    import docx
    c, p = case(), person()
    path = OUT / f"{c['dept']}_hindi_notice_{i:05d}.docx"
    off = HINDI_OFFENCE.get(c["offence"], "अपराध")
    d = docx.Document()
    d.add_heading(f"{off} - सूचना", level=1)
    d.add_paragraph("कृत्रिम परीक्षण डेटा - वास्तविक रिकॉर्ड नहीं (SYNTHETIC)")
    d.add_paragraph(f"थाना {c['station']}, जिला {c['district']} में दिनांक {c['date']} को एफआईआर क्रमांक {c['fir']} "
                    f"दर्ज की गई। मामला: {off}।")
    d.add_paragraph(f"संबंधित वाहन: {c['vehicle']} ({c['colour']} {c['vtype']})। अनुमानित हानि: {c['amount']:,} रुपये।")
    d.add_paragraph(f"जांच अधिकारी: {c['io']}। मामले की वर्तमान स्थिति: {c['status']}।")
    d.add_paragraph("नागरिकों से अनुरोध है कि किसी भी संदिग्ध गतिविधि की सूचना तुरंत नज़दीकी थाने को दें।")
    d.save(str(path))
    register(path, c["dept"], f"Hindi notice FIR {c['fir']}")


GENERATORS = [(gen_photo, 18), (gen_profile, 25), (gen_report, 15), (gen_scanned, 10), (gen_docx, 12),
              (gen_xlsx, 5), (gen_pptx, 5), (gen_csv, 5), (gen_hindi, 5)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target-gb", type=float, default=1.0)
    args = ap.parse_args()
    target = int(args.target_gb * 1024**3)
    OUT.mkdir(parents=True, exist_ok=True)
    existing = list(OUT.glob("*"))
    if any(p.name != "manifest.csv" for p in existing):
        sys.exit(f"{OUT} already has files. Delete or rename that folder to generate a fresh corpus.")
    funcs = [g for g, _ in GENERATORS]
    weights = [w for _, w in GENERATORS]
    total, i, t0 = 0, 0, time.perf_counter()
    counts: dict[str, int] = {}
    print(f"Generating about {args.target_gb} GB of synthetic files into {OUT} ...")
    while total < target:
        i += 1
        g = rnd.choices(funcs, weights)[0]
        g(i)
        path = OUT / manifest[-1]["filename"]
        total += path.stat().st_size
        counts[g.__name__] = counts.get(g.__name__, 0) + 1
        if i % 25 == 0:
            print(f"  {i} files, {total / 1024**2:,.0f} MB ({time.perf_counter() - t0:.0f} s)", flush=True)
    with open(OUT / "manifest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["filename", "department_id", "visibility", "owner", "title"])
        w.writeheader()
        w.writerows(manifest)
    print(f"\nCreated {i} files, {total / 1024**2:,.0f} MB in {time.perf_counter() - t0:.0f} s")
    for name, n in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {name.replace('gen_', ''):<10} {n}")
    vis = {}
    for m in manifest:
        key = f"{m['department_id']} {m['visibility']}"
        vis[key] = vis.get(key, 0) + 1
    print("Access split: " + ", ".join(f"{k}: {v}" for k, v in sorted(vis.items())))
    print(f"Manifest: {OUT / 'manifest.csv'}\nNext: scripts\\4b_ingest_bulk.bat")


if __name__ == "__main__":
    main()
