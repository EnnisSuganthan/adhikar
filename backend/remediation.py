"""
PRAMAAN remediation generator.

Produces real, usable outputs for every defect the rule compiler finds:
  1. One-and-Same Person self-declaration affidavit (PDF, pre-filled)
  2. NPCI Aadhaar DBT mapper seeding consent letter (PDF, pre-filled)
  3. A PII-free corrective voice script, translated (Amazon Translate) into
     Hindi / Tamil and synthesised (Amazon Polly) to MP3.

PDFs are built in memory (fpdf2 -> bytes) and returned base64 in the response;
nothing is written to disk or S3.
"""

from __future__ import annotations

import base64
import os
from datetime import date

from fpdf import FPDF

from rule_engine import FAIL, PASS, WARN, display_name, full_years, parse_iso

INK = (15, 20, 26)
NAVY = (27, 54, 93)
MUTED = (74, 80, 92)


def _latin1(s) -> str:
    s = "" if s is None else str(s)
    s = (s.replace("₹", "Rs. ").replace("—", "-").replace("–", "-").replace("’", "'")
          .replace("‘", "'").replace("“", '"').replace("”", '"').replace("…", "..."))
    return s.encode("latin-1", "replace").decode("latin-1")


class _Doc(FPDF):
    def __init__(self, title: str, ref: str):
        super().__init__(format="A4")
        self._title, self._ref = title, ref
        self.set_auto_page_break(True, margin=22)
        self.set_margins(20, 18, 20)
        self.add_page()

    def header(self):
        self.set_fill_color(232, 119, 34)
        self.rect(0, 0, 210, 1.2, "F")
        self.set_font("Helvetica", "B", 8)
        self.set_text_color(*MUTED)
        self.cell(0, 5, _latin1(f"PRAMAAN pre-filled draft  |  Ref {self._ref}"), align="R",
                  new_x="LMARGIN", new_y="NEXT")
        self.ln(2)

    def footer(self):
        self.set_y(-16)
        self.set_font("Helvetica", "", 7)
        self.set_text_color(*MUTED)
        self.multi_cell(0, 3.5, _latin1(
            "Auto-drafted by PRAMAAN from the applicant's own documents (Aadhaar masked to last 4 digits). "
            "Verify every detail before signing. This draft is not legal advice; execute per your State's stamp "
            "and notary rules."), align="C")

    def h1(self, text):
        self.set_font("Helvetica", "B", 14)
        self.set_text_color(*NAVY)
        self.multi_cell(0, 7, _latin1(text), align="C", new_x="LMARGIN", new_y="NEXT")
        self.ln(1)

    def sub(self, text):
        self.set_font("Helvetica", "I", 9)
        self.set_text_color(*MUTED)
        self.multi_cell(0, 4.5, _latin1(text), align="C", new_x="LMARGIN", new_y="NEXT")
        self.ln(4)

    def para(self, text, bold=False, size=10.5, gap=2.5):
        self.set_font("Helvetica", "B" if bold else "", size)
        self.set_text_color(*INK)
        self.multi_cell(0, 5.4, _latin1(text), new_x="LMARGIN", new_y="NEXT")
        self.ln(gap)

    def kv(self, rows):
        self.set_font("Helvetica", "", 9.5)
        for k, v in rows:
            self.set_fill_color(241, 245, 249)
            self.set_text_color(*MUTED)
            self.cell(55, 7, _latin1(k), border=1, fill=True)
            self.set_text_color(*INK)
            self.set_font("Courier", "B", 10)
            self.cell(0, 7, _latin1(v or "-"), border=1, new_x="LMARGIN", new_y="NEXT")
            self.set_font("Helvetica", "", 9.5)
        self.ln(4)

    def sign_block(self, left, right):
        self.ln(8)
        y = self.get_y()
        self.set_font("Helvetica", "", 10)
        self.set_text_color(*INK)
        self.set_xy(20, y)
        self.multi_cell(80, 5.5, _latin1(left))
        self.set_xy(115, y)
        self.multi_cell(75, 5.5, _latin1(right), align="R")

    def to_bytes(self) -> bytes:
        return bytes(self.output())


def _relation(gender: str | None) -> str:
    return {"FEMALE": "daughter", "MALE": "son"}.get(gender or "", "son/daughter")


def build_affidavit(extracted: dict, diff: list[dict], ref: str, today: date) -> bytes:
    aad = extracted.get("aadhaar") or {}
    mk = extracted.get("marksheet_10th") or {}
    cert = extracted.get("income_caste_cert") or {}
    name, father = display_name(aad.get("full_name")), display_name(aad.get("father_name"))
    dob = parse_iso(aad.get("dob"))
    age = full_years(dob, today) if dob else None

    pdf = _Doc("Affidavit", ref)
    pdf.h1("AFFIDAVIT / SELF-DECLARATION\nONE AND THE SAME PERSON")
    pdf.sub("(To be executed on non-judicial stamp paper of the value prescribed by the State and attested by a "
            "Notary Public / Oath Commissioner)")
    pdf.para(
        f"I, {name}, {_relation(aad.get('gender'))} of {father or '____________'}, aged about "
        f"{age if age is not None else '__'} years, holder of Aadhaar No. {aad.get('masked_number') or 'XXXX XXXX ____'}, "
        f"residing at ________________________________________________, do hereby solemnly affirm and declare "
        f"as under:")

    n = 1
    pdf.para(f"{n}. That my name as recorded in my Aadhaar issued by UIDAI is \"{name}\" and my father's name is "
             f"\"{father}\". My date of birth is {dob.strftime('%d/%m/%Y') if dob else '__/__/____'}.")
    n += 1
    student_rows = [d for d in diff if d["label"] in ("Student name", "Account holder") and d["severity"] != PASS
                    and d["verdict"] not in ("MISSING", "PARENT_ACCOUNT")]
    father_rows = [d for d in diff if d["label"] == "Father's name" and d["severity"] != PASS
                   and d["verdict"] != "MISSING"]
    refs = {
        "marksheet_10th": f"Class 10 Marksheet (Roll No. {mk.get('roll_no') or '______'}, {mk.get('board') or 'Board'})",
        "income_caste_cert": f"Income/Caste Certificate No. {cert.get('certificate_no') or '______'}",
        "bank_passbook": "Bank Passbook",
    }
    for d in student_rows:
        pdf.para(f"{n}. That in my {refs.get(d['doc'], d['doc_label'])}, my name has been recorded as "
                 f"\"{d['doc_value']}\".")
        n += 1
    for d in father_rows:
        pdf.para(f"{n}. That in my {refs.get(d['doc'], d['doc_label'])}, my father's name has been recorded as "
                 f"\"{d['doc_value']}\" instead of \"{father}\".")
        n += 1
    variants = sorted({d["doc_value"] for d in student_rows} - {name})
    fvariants = sorted({d["doc_value"] for d in father_rows} - {father})
    if variants:
        pdf.para(f"{n}. That \"{name}\" and \"" + '", "'.join(variants) + "\" are the names of one and the same "
                 "person, i.e. myself, the deponent.", bold=True)
        n += 1
    if fvariants:
        pdf.para(f"{n}. That \"{father}\" and \"" + '", "'.join(fvariants) + "\" are the names of one and the same "
                 "person, i.e. my father.", bold=True)
        n += 1
    pdf.para(f"{n}. That this affidavit is made for submission to my institute and the National Scholarship Portal "
             f"(NSP) / PFMS in support of my scholarship application, and that the name as per my Aadhaar, "
             f"\"{name}\", may be treated as my correct name for all purposes.")
    n += 1
    pdf.para(f"{n}. That I shall be solely responsible for any consequence arising from any incorrect statement "
             f"made herein.")
    pdf.para("VERIFICATION", bold=True, gap=1)
    pdf.para("Verified at ______________ on this ____ day of ______________, 20__, that the contents of the above "
             "affidavit are true and correct to the best of my knowledge and belief, and nothing material has "
             "been concealed therefrom.")
    pdf.sign_block("Identified by / Attested by\n\n\n(Notary Public / Oath Commissioner)\nSeal & Reg. No.",
                   f"DEPONENT\n\n\n({name})")
    return pdf.to_bytes()


def build_npci_letter(extracted: dict, ref: str, today: date, convert_minor: bool) -> bytes:
    aad = extracted.get("aadhaar") or {}
    bank = extracted.get("bank_passbook") or {}
    name = display_name(aad.get("full_name") or bank.get("account_holder_name"))
    pdf = _Doc("NPCI", ref)
    pdf.para(f"Date: {today.strftime('%d/%m/%Y')}", gap=1)
    pdf.para("To,\nThe Branch Manager,\n" + (bank.get("bank_name") or "______________ Bank") +
             "\nBranch: ______________________  (IFSC: " + (bank.get("ifsc") or "___________") + ")", gap=4)
    pdf.para("Subject: Consent for Aadhaar seeding of my account in the NPCI Aadhaar Payment Bridge (DBT) mapper "
             "for receiving scholarship credit" + (" and conversion of minor account to regular savings account"
                                                   if convert_minor else ""), bold=True)
    pdf.para("Respected Sir/Madam,")
    pdf.kv([
        ("Account holder", name),
        ("Account number", f"XXXXXXXX{bank.get('account_last4') or '____'}"),
        ("IFSC", bank.get("ifsc") or ""),
        ("Bank", bank.get("bank_name") or ""),
        ("Aadhaar (masked)", aad.get("masked_number") or "XXXX XXXX ____"),
        ("Purpose", "Scholarship DBT via PFMS / NSP"),
    ])
    pdf.para(
        f"I, {name}, hold the above savings account in your branch. I hereby give my consent, under the Aadhaar "
        f"(Targeted Delivery of Financial and Other Subsidies, Benefits and Services) Act, 2016, to seed my Aadhaar "
        f"number with this account AND to map it in the NPCI Aadhaar Payment Bridge (APB) mapper as "
        f"DBT-enabled, so that scholarship amounts released through PFMS are credited to this account.")
    pdf.para("I understand that Aadhaar e-KYC on my account is not the same as NPCI mapper seeding, and that if I "
             "have more than one account, Government benefits will be credited to the account most recently "
             "seeded in the NPCI mapper. I request you to update the mapper and share the confirmation.")
    if convert_minor:
        pdf.para("Since I have attained majority (18 years), I also request that my MINOR savings account be "
                 "converted into a regular (major) savings account in my sole name, with fresh KYC. I am "
                 "enclosing my updated KYC documents and specimen signature.")
    pdf.para("Enclosures: (1) Self-attested copy of Aadhaar (masked), (2) Copy of passbook front page"
             + (", (3) KYC documents & specimen signature card" if convert_minor else ""), size=9.5)
    pdf.sign_block("For bank use:\nNPCI mapper status updated on ________\nOfficer sign & seal",
                   f"Yours faithfully,\n\n\n({name})\nMobile: __________")
    return pdf.to_bytes()


# --------------------------------------------------------------------------- #
# Checklist + PII-free voice script
# --------------------------------------------------------------------------- #
# Voice lines never contain names or numbers, so they are safe to send to
# Amazon Translate / Polly and can be rebuilt server-side from rule ids alone.
VOICE_LINES = {
    "RULE_01_UIDAI_ANCHOR_NAME_DRIFT": {
        FAIL: "Your name on one or more documents does not exactly match your Aadhaar. Do not lock your OTR yet. "
              "Get the one-and-same person affidavit notarised, or correct the name at source.",
        WARN: "Your father's name is written differently on one document. Add the affidavit while uploading it.",
    },
    "RULE_02_DOB_AND_TURNING_18_OTR_LOCK": {
        FAIL: "Your date of birth on Aadhaar and the tenth marksheet do not match. Correct Aadhaar first, "
              "because the OTR locks it permanently.",
        WARN: "You have just turned eighteen. Update your Aadhaar biometrics and redo face or biometric e-KYC on "
              "your own Aadhaar before applying.",
    },
    "RULE_03_PFMS_AND_NPCI_MAPPER_AUDIT": {
        FAIL: "Your bank account cannot receive the scholarship right now. Take the generated letter to your bank, "
              "ask them to seed your Aadhaar in the NPCI mapper, and convert any minor or basic account to a "
              "regular savings account in your own name.",
        WARN: "Your bank account may be inactive. Make a small deposit at the branch so the payment does not bounce.",
    },
    "RULE_04_CERT_FY_2026_27_AND_CEILING": {
        FAIL: "Your income certificate is not valid for this financial year or crosses the income limit. Apply for "
              "a fresh certificate on your State e-District portal now.",
        WARN: "Some details of your income certificate could not be read. Upload a clearer copy.",
    },
    "RULE_05_NSP_200KB_AND_LEGIBILITY_GATE": {
        WARN: "One of your files is above the 200 KB limit or is unclear. Download the compressed NSP-ready copy "
              "and upload that.",
        FAIL: "One of your files is above the 200 KB limit or is unclear. Download the compressed NSP-ready copy.",
    },
    "RULE_06_MUTUALLY_EXCLUSIVE_SCHEME_GUARD": {
        FAIL: "You have selected scholarships that cannot be taken together. Keep only one application this year "
              "to avoid being debarred.",
        WARN: "Check that you are not applying for two overlapping scholarships.",
    },
}
VOICE_OK = "All six checks passed. Your documents are ready. You can lock your OTR and submit."
VOICE_INTRO = "PRAMAAN pre-flight result."


def voice_script(rule_status: dict[str, str]) -> list[str]:
    lines = [VOICE_INTRO]
    for rid, st in rule_status.items():
        if st in (FAIL, WARN) and rid in VOICE_LINES:
            lines.append(VOICE_LINES[rid][st])
    if len(lines) == 1:
        lines.append(VOICE_OK)
    return lines


def checklist(rules: list[dict], advisories: list[dict]) -> list[dict]:
    items = []
    for r in sorted(rules, key=lambda r: {FAIL: 0, WARN: 1, PASS: 2}[r["status"]]):
        if r["status"] == PASS:
            continue
        for f in r["fix"] or ["Review the finding above."]:
            items.append({"rule_id": r["id"], "severity": r["status"], "step": f})
    for a in advisories:
        items.append({"rule_id": a["id"], "severity": "ADVISORY", "step": a["message"]})
    return items


def build_remediation(result: dict, extracted: dict, ref: str, today: date) -> dict:
    st = {r["id"]: r["status"] for r in result["rules"]}
    out = {
        "checklist_en": checklist(result["rules"], result["advisories"]),
        "voice_rule_status": {k: v for k, v in st.items() if v != PASS},
        "voice_script_en": voice_script(st),
        "documents": [],
    }
    needs_affidavit = st["RULE_01_UIDAI_ANCHOR_NAME_DRIFT"] != PASS and any(
        d["severity"] != PASS and d["verdict"] not in ("MISSING", "PARENT_ACCOUNT") for d in result["diff"])
    bank = extracted.get("bank_passbook") or {}
    convert_minor = bank.get("account_type") in ("MINOR_SAVINGS",) and any(
        "MINOR" in c["check"] and c["status"] != PASS for r in result["rules"] for c in r["checks"])
    needs_npci = bank and (bank.get("npci_dbt_seeded") is not True or convert_minor)
    if needs_affidavit:
        pdf = build_affidavit(extracted, result["diff"], ref, today)
        out["documents"].append({"id": "affidavit", "title": "One-and-Same Person Affidavit",
                                 "filename": "PRAMAAN_One_And_Same_Person_Affidavit.pdf",
                                 "bytes": len(pdf), "pdf_b64": base64.b64encode(pdf).decode()})
    if needs_npci:
        pdf = build_npci_letter(extracted, ref, today, convert_minor)
        out["documents"].append({"id": "npci_letter", "title": "NPCI Aadhaar DBT Mapper Seeding Consent Letter",
                                 "filename": "PRAMAAN_NPCI_DBT_Seeding_Consent.pdf",
                                 "bytes": len(pdf), "pdf_b64": base64.b64encode(pdf).decode()})
    return out


# --------------------------------------------------------------------------- #
# Amazon Translate + Amazon Polly
# --------------------------------------------------------------------------- #
# Polly neural voices by language. Polly has no Tamil voice, so Tamil returns
# translated text and the browser speaks it with speechSynthesis (ta-IN).
POLLY_VOICES = {
    "hi": {"VoiceId": os.environ.get("POLLY_HI_VOICE", "Kajal"), "LanguageCode": "hi-IN", "Engine": "neural"},
    "en": {"VoiceId": "Kajal", "LanguageCode": "en-IN", "Engine": "neural"},
    "ta": None,
}


def synthesize_guidance(lang: str, rule_status: dict[str, str], translate=None, polly=None) -> dict:
    if lang not in POLLY_VOICES:
        raise ValueError("lang must be one of hi, ta, en")
    lines_en = voice_script({k: v for k, v in rule_status.items() if v in (FAIL, WARN)})
    text_en = " ".join(lines_en)
    out = {"lang": lang, "lines_en": lines_en, "text": text_en, "translate_engine": None,
           "audio_b64": None, "audio_engine": "browser-speechSynthesis", "voice": None, "errors": []}
    if lang != "en":
        try:
            if translate is None:
                import boto3
                translate = boto3.client("translate")
            resp = translate.translate_text(Text=text_en, SourceLanguageCode="en", TargetLanguageCode=lang)
            out["text"], out["translate_engine"] = resp["TranslatedText"], "amazon-translate"
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"translate: {type(e).__name__}")
            return out  # browser will speak the English text
    voice = POLLY_VOICES.get(lang)
    if voice:
        try:
            if polly is None:
                import boto3
                polly = boto3.client("polly")
            resp = polly.synthesize_speech(Text=out["text"][:2900], OutputFormat="mp3", **voice)
            audio = resp["AudioStream"].read()
            out["audio_b64"] = base64.b64encode(audio).decode()
            out["audio_engine"], out["voice"] = "amazon-polly-neural", voice["VoiceId"]
        except Exception as e:  # noqa: BLE001 — fall back to browser speech so audio never fails live
            out["errors"].append(f"polly: {type(e).__name__}")
    else:
        out["errors"].append("polly: no Tamil voice available — browser speechSynthesis (ta-IN) fallback")
    return out
