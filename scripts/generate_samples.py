#!/usr/bin/env python3
"""
Generate the synthetic, clearly-watermarked sample dossiers in public/samples/.

Every value is drawn from backend/tests/fixtures.py (single source of truth),
so the images, the unit tests and the expected preset scores never drift.
All people, numbers, boards and banks are fictitious.

    python3 scripts/generate_samples.py
"""

from __future__ import annotations

import io
import json
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
from tests.fixtures import FIXTURES  # noqa: E402

OUT = os.path.join(ROOT, "public", "samples")
FD = "/usr/share/fonts/truetype"
SANS = f"{FD}/dejavu/DejaVuSans.ttf"
SANS_B = f"{FD}/dejavu/DejaVuSans-Bold.ttf"
SERIF_B = f"{FD}/dejavu/DejaVuSerif-Bold.ttf"
SERIF = f"{FD}/dejavu/DejaVuSerif.ttf"
MONO_B = f"{FD}/dejavu/DejaVuSansMono-Bold.ttf"
NSP_LIMIT = 200 * 1024


def F(path, size):
    return ImageFont.truetype(path, size)


def watermark(img: Image.Image, text="SYNTHETIC SPECIMEN — NOT A VALID DOCUMENT"):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = F(SANS_B, max(22, img.width // 34))
    w = d.textlength(text, font=f)
    tile = Image.new("RGBA", (int(w) + 80, f.size + 40), (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((40, 20), text, font=f, fill=(200, 30, 30, 34))
    tile = tile.rotate(24, expand=True)
    for y in range(-tile.height // 2, img.height, int(tile.height * 0.9)):
        for x in range(-tile.width // 3, img.width, int(tile.width * 0.9)):
            layer.alpha_composite(tile, (x, y))
    out = img.convert("RGBA")
    out.alpha_composite(layer)
    return out.convert("RGB")


def paper(w, h, tint=(252, 251, 247)):
    img = Image.new("RGB", (w, h), tint)
    return img


def save_jpeg(img: Image.Image, path: str, max_bytes: int | None = NSP_LIMIT - 12 * 1024,
              target: int | None = None) -> int:
    """Save under max_bytes (default ~188 KB). If target given, add paper grain until the file reaches it."""
    if target:
        rnd = random.Random(7)
        noisy = img.copy()
        px = noisy.load()
        for _ in range(int(img.width * img.height * 0.55)):
            x, y = rnd.randrange(img.width), rnd.randrange(img.height)
            r, g, b = px[x, y]
            n = rnd.randint(-22, 22)
            px[x, y] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))
        for q in range(70, 98):
            buf = io.BytesIO()
            noisy.save(buf, "JPEG", quality=q, subsampling=0)
            if buf.tell() >= target:
                break
        data = buf.getvalue()
    else:
        for q in range(92, 40, -3):
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
            if buf.tell() <= max_bytes:
                break
        data = buf.getvalue()
    with open(path, "wb") as fh:
        fh.write(data)
    return len(data)


# --------------------------------------------------------------------------- #
def draw_aadhaar(b: dict, meta: dict):
    W, H = 1500, 940
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    # soft background gradient
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(255 - 6 * t), int(250 - 4 * t), int(240 + 8 * t)))
    d.rounded_rectangle([10, 10, W - 10, H - 10], 34, outline=(190, 190, 200), width=3)
    # header bands (generic, no emblem)
    d.rectangle([10, 40, W - 10, 118], fill=(255, 153, 51))
    d.rectangle([10, 118, W - 10, 132], fill=(255, 255, 255))
    d.rectangle([10, 132, W - 10, 150], fill=(19, 136, 8))
    d.text((W // 2, 79), "GOVERNMENT OF INDIA", font=F(SANS_B, 46), fill=(20, 20, 60), anchor="mm")
    d.text((W // 2, 182), "Unique Identity Card  ·  SPECIMEN", font=F(SANS, 28), fill=(80, 80, 90), anchor="mm")
    # photo placeholder
    px0, py0 = 80, 230
    d.rounded_rectangle([px0, py0, px0 + 290, py0 + 360], 14, fill=(226, 230, 238), outline=(160, 165, 180), width=2)
    d.ellipse([px0 + 85, py0 + 50, px0 + 205, py0 + 170], fill=(170, 176, 192))
    d.rounded_rectangle([px0 + 45, py0 + 185, px0 + 245, py0 + 340], 60, fill=(170, 176, 192))
    x0, y = 430, 250
    lab, val = F(SANS, 30), F(SANS_B, 42)
    rel = "D/O" if b["gender"] == "FEMALE" else "S/O"
    rows = [("Name", b["full_name"]), (rel, b["father_name"]),
            ("DOB", b["dob"]), ("Gender", b["gender"])]
    for k, v in rows:
        d.text((x0, y), k, font=lab, fill=(90, 90, 100))
        d.text((x0 + 170, y - 8), v, font=val, fill=(15, 15, 25))
        y += 82
    d.text((x0, y + 4), "Address", font=lab, fill=(90, 90, 100))
    d.text((x0 + 170, y + 4), meta["address"], font=F(SANS, 28), fill=(40, 40, 50))
    # Aadhaar number
    num_font = F(MONO_B, 78)
    num = meta["aadhaar_digits"]
    cy = 760
    tw = d.textlength(num, font=num_font)
    nx = (W - tw) / 2
    d.text((nx, cy), num, font=num_font, fill=(10, 10, 10), anchor="lm")
    first8 = d.textlength(num[:9], font=num_font)
    box = d.textbbox((nx, cy), num, font=num_font, anchor="lm")
    pad = 16
    redact = {"x": (nx - pad) / W, "y": (box[1] - pad) / H, "w": (first8 + pad * 1.2) / W,
              "h": (box[3] - box[1] + pad * 2) / H}
    d.line([(60, 850), (W - 60, 850)], fill=(220, 50, 50), width=4)
    d.text((W // 2, 885), "SYNTHETIC DEMO CARD — FICTITIOUS PERSON — FOR PRAMAAN TESTING ONLY",
           font=F(SANS_B, 26), fill=(200, 40, 40), anchor="mm")
    return watermark(img), redact


def draw_marksheet(b: dict, meta: dict):
    W, H = 1240, 1650
    img = paper(W, H, (253, 252, 246))
    d = ImageDraw.Draw(img)
    d.rectangle([30, 30, W - 30, H - 30], outline=(40, 70, 120), width=6)
    d.rectangle([44, 44, W - 44, H - 44], outline=(120, 140, 180), width=2)
    d.text((W // 2, 120), b["board"], font=F(SERIF_B, 31), fill=(30, 50, 100), anchor="mm")
    d.text((W // 2, 175), "SECONDARY SCHOOL LEAVING CERTIFICATE EXAMINATION — MARCH 2023",
           font=F(SERIF, 25), fill=(40, 40, 60), anchor="mm")
    d.text((W // 2, 235), "STATEMENT OF MARKS", font=F(SERIF_B, 44), fill=(120, 20, 20), anchor="mm")
    y = 320
    f_l, f_v = F(SANS, 28), F(SANS_B, 32)
    for k, v in [("Name of Candidate", b["student_name"]), ("Father's Name", b["father_name"]),
                 ("Date of Birth", b["dob"]), ("Roll Number", b["roll_no"]),
                 ("School", "GOVT. HR. SEC. SCHOOL (SPECIMEN)")]:
        d.text((90, y), k, font=f_l, fill=(70, 70, 80))
        d.text((430, y - 3), ":  " + v, font=f_v, fill=(10, 10, 20))
        y += 66
    y += 30
    cols = [90, 640, 820, 1000, W - 90]
    d.rectangle([cols[0], y, cols[-1], y + 60], fill=(230, 236, 246))
    for i, h in enumerate(["SUBJECT", "MAX", "OBTAINED", "RESULT"]):
        d.text((cols[i] + 18, y + 16), h, font=F(SANS_B, 24), fill=(30, 40, 70))
    subjects = [("TAMIL / HINDI (LANGUAGE I)", 92), ("ENGLISH", 88), ("MATHEMATICS", 95),
                ("SCIENCE", 91), ("SOCIAL SCIENCE", 89)]
    y += 60
    for s, m in subjects:
        d.line([(cols[0], y), (cols[-1], y)], fill=(180, 186, 200), width=1)
        d.text((cols[0] + 18, y + 16), s, font=F(SANS, 25), fill=(20, 20, 30))
        for i, v in enumerate(["100", str(m), "PASS"]):
            d.text((cols[i + 1] + 18, y + 16), v, font=F(SANS, 25), fill=(20, 20, 30))
        y += 62
    d.rectangle([cols[0], y, cols[-1], y + 62], fill=(244, 246, 250))
    d.text((cols[0] + 18, y + 16), "TOTAL", font=F(SANS_B, 26), fill=(20, 20, 30))
    d.text((cols[2] + 18, y + 16), str(sum(m for _, m in subjects)) + " / 500", font=F(SANS_B, 26), fill=(20, 20, 30))
    for x in cols:
        d.line([(x, y - 62 * len(subjects) - 60), (x, y + 62)], fill=(180, 186, 200), width=1)
    d.rectangle([cols[0], y - 62 * len(subjects) - 60, cols[-1], y + 62], outline=(120, 130, 160), width=2)
    y += 140
    d.text((90, y), "Medium of Instruction: ENGLISH        Result: PASSED IN FIRST CLASS", font=F(SANS, 26),
           fill=(30, 30, 40))
    d.ellipse([170, H - 330, 370, H - 130], outline=(60, 80, 160), width=5)
    d.text((270, H - 230), "SEAL", font=F(SANS_B, 30), fill=(60, 80, 160), anchor="mm")
    d.line([(W - 460, H - 190), (W - 110, H - 190)], fill=(30, 30, 40), width=2)
    d.text((W - 285, H - 160), "CONTROLLER OF EXAMINATIONS", font=F(SANS_B, 24), fill=(30, 30, 40), anchor="mm")
    d.text((W // 2, H - 70), "SYNTHETIC SPECIMEN — FICTITIOUS CANDIDATE", font=F(SANS_B, 22),
           fill=(200, 40, 40), anchor="mm")
    return watermark(img)


def _wrap(d, text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        nxt = (cur + " " + w).strip()
        if d.textlength(nxt, font=font) <= width:
            cur = nxt
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def draw_income(b: dict, meta: dict):
    W, H = 1240, 1650
    img = paper(W, H, (250, 252, 248))
    d = ImageDraw.Draw(img)
    d.rectangle([30, 30, W - 30, H - 30], outline=(20, 100, 60), width=5)
    d.text((W // 2, 110), "GOVERNMENT OF THE STATE (SPECIMEN)", font=F(SERIF_B, 36), fill=(20, 80, 50), anchor="mm")
    d.text((W // 2, 162), "REVENUE DEPARTMENT — e-DISTRICT SERVICES", font=F(SERIF, 27), fill=(40, 60, 50),
           anchor="mm")
    d.text((W // 2, 245), "INCOME CERTIFICATE", font=F(SERIF_B, 52), fill=(120, 20, 20), anchor="mm")
    y = 330
    for k, v in [("Certificate No.", b["certificate_no"]), ("Date of Issue", b["issue_date"]),
                 ("Applicant Name", b["applicant_name"]), ("Father's Name", b["father_name"]),
                 ("Annual Family Income", "Rs. " + b["annual_income_inr"] + "/-"),
                 ("Financial Year", b["financial_year"])]:
        d.text((90, y), k, font=F(SANS, 28), fill=(70, 70, 80))
        d.text((440, y - 3), ":  " + v, font=F(SANS_B, 32), fill=(10, 10, 20))
        y += 62
    y += 40
    rel = "daughter" if meta.get("gender") == "FEMALE" else "son"
    body = (f"This is to certify that {b['applicant_name']}, {rel} of {b['father_name']}, residing at "
            f"{meta['address']}, has an annual family income from all sources of Rs. {b['annual_income_inr']}/- "
            f"(as declared and verified) for the financial year {b['financial_year']}.")
    f = F(SERIF, 31)
    for line in _wrap(d, body, f, W - 200):
        d.text((100, y), line, font=f, fill=(15, 15, 25))
        y += 50
    y += 30
    for line in _wrap(d, "This certificate is issued on the basis of the enquiry report of the Revenue Inspector "
                         "and is valid for the purpose of educational scholarship.", F(SERIF, 27), W - 200):
        d.text((100, y), line, font=F(SERIF, 27), fill=(50, 50, 60))
        y += 44
    # seal + signature
    cx, cy = 300, H - 330
    d.ellipse([cx - 120, cy - 120, cx + 120, cy + 120], outline=(110, 40, 140), width=6)
    d.ellipse([cx - 95, cy - 95, cx + 95, cy + 95], outline=(110, 40, 140), width=2)
    d.text((cx, cy - 18), "OFFICE OF THE", font=F(SANS_B, 22), fill=(110, 40, 140), anchor="mm")
    d.text((cx, cy + 16), "TAHSILDAR", font=F(SANS_B, 28), fill=(110, 40, 140), anchor="mm")
    sx = W - 470
    pts = [(sx + i * 9, H - 360 + int(18 * __import__("math").sin(i / 3.0))) for i in range(36)]
    d.line(pts, fill=(20, 40, 140), width=4)
    d.line([(sx - 20, H - 300), (W - 110, H - 300)], fill=(30, 30, 40), width=2)
    d.text((sx + 160, H - 265), b["issuing_authority"], font=F(SANS_B, 26), fill=(30, 30, 40), anchor="mm")
    d.text((sx + 160, H - 228), "(Digitally Signed)", font=F(SANS, 22), fill=(60, 60, 70), anchor="mm")
    d.text((W // 2, H - 70), "SYNTHETIC SPECIMEN — FICTITIOUS APPLICANT", font=F(SANS_B, 22),
           fill=(200, 40, 40), anchor="mm")
    return watermark(img)


def draw_passbook(b: dict, meta: dict):
    W, H = 1500, 1060
    img = paper(W, H, (247, 250, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 130], fill=(18, 60, 120))
    d.text((60, 65), b["bank_name"], font=F(SANS_B, 52), fill=(255, 255, 255), anchor="lm")
    d.text((W - 60, 65), "SAVINGS PASSBOOK", font=F(SANS, 30), fill=(220, 230, 250), anchor="rm")
    y = 175
    acct = b["account_number"]
    rows = [("Account Holder", b["account_holder_name"]),
            ("Guardian (U/G)", b["guardian_name"] or "—"),
            ("Account Type", b["account_type_printed"]),
            ("Account No.", acct[:4] + " " + acct[4:8] + " " + acct[8:]),
            ("IFSC", b["ifsc"]), ("Branch", "MAIN BRANCH (SPECIMEN)"),
            ("KYC", b["aadhaar_kyc_text"]), ("DBT Status", b["npci_mapper_text"])]
    for k, v in rows:
        d.text((70, y), k, font=F(SANS, 28), fill=(80, 90, 110))
        color = (180, 20, 20) if "NOT SEEDED" in v else (10, 20, 40)
        d.text((390, y - 3), ":  " + v, font=F(SANS_B, 32), fill=color)
        y += 58
    y += 20
    cols = [70, 300, 820, 1040, W - 70]
    d.rectangle([cols[0], y, cols[-1], y + 52], fill=(225, 233, 246))
    for i, h in enumerate(["DATE", "PARTICULARS", "AMOUNT (Rs.)", "BALANCE (Rs.)"]):
        d.text((cols[i] + 14, y + 13), h, font=F(SANS_B, 23), fill=(20, 40, 80))
    y += 52
    from datetime import date as _d
    dd, mm, yy = (int(x) for x in b["last_txn_date"].split("/"))
    last = _d(yy, mm, dd)
    txns = [((last.replace(day=1) if last.day > 1 else last), "OPENING / B/F", "", "1,250.00"),
            (last, "CASH DEPOSIT", "500.00", "1,750.00")]
    for dt, p, a, bal in txns:
        d.line([(cols[0], y), (cols[-1], y)], fill=(190, 200, 220))
        d.text((cols[0] + 14, y + 13), dt.strftime("%d/%m/%Y"), font=F(MONO_B, 24), fill=(20, 20, 30))
        d.text((cols[1] + 14, y + 13), p, font=F(SANS, 24), fill=(20, 20, 30))
        d.text((cols[2] + 14, y + 13), a, font=F(SANS, 24), fill=(20, 20, 30))
        d.text((cols[3] + 14, y + 13), bal, font=F(SANS, 24), fill=(20, 20, 30))
        y += 52
    d.rectangle([cols[0], y - 52 * 3, cols[-1], y], outline=(140, 155, 185), width=2)
    d.text((W // 2, H - 40), "SYNTHETIC SPECIMEN — FICTITIOUS ACCOUNT", font=F(SANS_B, 22),
           fill=(200, 40, 40), anchor="mm")
    return watermark(img)


LABELS = {
    "bundle_1_fail": ("Failing Dossier A", "Karthik Raj · PM-USP CSSS · name drift + minor/unseeded account"),
    "bundle_2_warn": ("Caution Dossier B", "Meena Kumari · Post-Matric · FY 2025-26 cert + 340 KB passbook"),
    "bundle_3_pass": ("Verified Clean Dossier C", "Anjali Verma · AICTE Pragati · all 6 rules pass"),
    "bundle_4_turning18": ("Turning-18 Dossier D", "Fathima Beevi · PM-USP CSSS · just turned 18 + dormant account"),
}


def main():
    manifest = {"generated_by": "scripts/generate_samples.py", "bundles": []}
    for bid, b in FIXTURES.items():
        meta = {**b["_meta"], "gender": b["aadhaar"]["gender"]}
        out_dir = os.path.join(OUT, bid)
        os.makedirs(out_dir, exist_ok=True)
        aad_img, redact = draw_aadhaar(b["aadhaar"], meta)
        imgs = {"aadhaar": aad_img, "marksheet_10th": draw_marksheet(b["marksheet_10th"], meta),
                "income_caste_cert": draw_income(b["income_caste_cert"], meta),
                "bank_passbook": draw_passbook(b["bank_passbook"], meta)}
        files, sizes = {}, {}
        for doc, im in imgs.items():
            path = os.path.join(out_dir, f"{doc}.jpg")
            target = meta.get("inflate_passbook_kb") * 1024 if (doc == "bank_passbook" and
                                                                meta.get("inflate_passbook_kb")) else None
            sizes[doc] = save_jpeg(im, path, target=target)
            files[doc] = f"samples/{bid}/{doc}.jpg"
        label, desc = LABELS[bid]
        manifest["bundles"].append({
            "id": bid, "label": label, "description": desc, "scheme_id": meta["scheme_id"],
            "expected_score": meta["expected_score"], "files": files, "bytes": sizes,
            "aadhaar_redaction": {k: round(v, 4) for k, v in redact.items()},
            "student": b["aadhaar"]["full_name"],
        })
        print(bid, {k: f"{v / 1024:.0f}KB" for k, v in sizes.items()})
    with open(os.path.join(OUT, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=2)


if __name__ == "__main__":
    main()
