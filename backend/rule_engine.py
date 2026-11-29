"""
PRAMAAN deterministic rule compiler.

Aadhaar is the Root Identity Node: on the National Scholarship Portal the
One-Time Registration (OTR) pulls name / DOB / gender from UIDAI e-KYC and
locks them. Every other document is therefore *compiled against* Aadhaar.

The LLM never decides pass/fail. Bedrock only extracts fields; every verdict
below is plain, reproducible Python over those fields.
"""

from __future__ import annotations

import re
from datetime import date
from difflib import SequenceMatcher
from typing import Any

from schemes import default_ruleset

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
_SEVERITY = {PASS: 0, WARN: 1, FAIL: 2}

DOC_LABELS = {
    "aadhaar": "Aadhaar (Root Anchor)",
    "marksheet_10th": "10th Marksheet",
    "income_caste_cert": "Income/Caste Certificate",
    "bank_passbook": "Bank Passbook",
}

# Honorifics / relation markers stripped before name comparison. Words such as
# KUMARI or SELVI are deliberately NOT stripped: they are real name parts.
_HONORIFICS = {"MR", "MRS", "MS", "MISS", "SMT", "SHRI", "SRI", "DR", "MASTER", "KUM"}
_RELATION_PREFIX = re.compile(r"^\s*(S|D|W|C)\s*/\s*O\s*[:\-]?\s*", re.I)


# --------------------------------------------------------------------------- #
# Name normalisation and matching
# --------------------------------------------------------------------------- #
def name_tokens(name: str | None) -> list[str]:
    if not name:
        return []
    s = _RELATION_PREFIX.sub("", str(name).upper())
    s = re.sub(r"[^A-Z\s.]", " ", s)
    toks = [t for t in re.split(r"[\s.]+", s) if t]
    return [t for t in toks if t not in _HONORIFICS]


def display_name(name: str | None) -> str:
    return " ".join(str(name or "").upper().split())


def match_names(anchor: str | None, other: str | None) -> dict:
    """
    Compare a document name against the Aadhaar anchor name.

    verdict ∈ EXACT | INITIAL_VARIANT | SPELLING_VARIANT | REORDERED |
              TRUNCATED | EXTRA_TOKENS | PARTIAL | MISMATCH | MISSING
    """
    a, o = name_tokens(anchor), name_tokens(other)
    base = {"anchor_tokens": a, "other_tokens": o}
    if not a or not o:
        return {**base, "verdict": "MISSING", "drift_tokens": o, "notes": ["name not readable"]}
    if a == o:
        return {**base, "verdict": "EXACT", "drift_tokens": [], "notes": []}

    used = [False] * len(a)
    kinds: list[str | None] = [None] * len(o)
    pos: list[int] = [-1] * len(o)

    def claim(pred) -> None:
        for i, tok in enumerate(o):
            if kinds[i]:
                continue
            for j, at in enumerate(a):
                if not used[j] and pred(tok, at):
                    used[j] = True
                    kinds[i] = pred.__name__
                    pos[i] = j
                    break

    def exact(t, at):
        return t == at

    def initial(t, at):
        return (len(t) == 1 and len(at) > 1 and at.startswith(t)) or (
            len(at) == 1 and len(t) > 1 and t.startswith(at))

    def spelling(t, at):
        return len(t) > 2 and len(at) > 2 and SequenceMatcher(None, t, at).ratio() >= 0.80

    for p in (exact, initial, spelling):
        claim(p)

    unmatched_o = [o[i] for i, k in enumerate(kinds) if not k]
    unmatched_a = [a[j] for j, u in enumerate(used) if not u]
    drift = [o[i] for i, k in enumerate(kinds) if k != "exact"]
    notes: list[str] = []
    matched_pos = [p for p in pos if p >= 0]
    order_changed = matched_pos != sorted(matched_pos)

    if not unmatched_o and not unmatched_a:
        if "initial" in kinds:
            verdict = "INITIAL_VARIANT"
            notes.append("initial-vs-expanded form")
        elif "spelling" in kinds:
            verdict = "SPELLING_VARIANT"
            notes.append("spelling variant")
        else:
            verdict = "REORDERED"
            drift = list(o)
        if order_changed:
            notes.append("token order differs")
    elif not unmatched_o and unmatched_a:
        verdict = "TRUNCATED"
        notes.append("missing token(s): " + " ".join(unmatched_a))
    elif unmatched_o and not unmatched_a:
        verdict = "EXTRA_TOKENS"
        drift = drift + [t for t in unmatched_o if t not in drift]
        notes.append("extra token(s): " + " ".join(unmatched_o))
    else:
        matched = len(o) - len(unmatched_o)
        verdict = "PARTIAL" if matched * 2 >= max(len(a), len(o)) else "MISMATCH"
        drift = drift + [t for t in unmatched_o if t not in drift]
    return {**base, "verdict": verdict, "drift_tokens": drift, "notes": notes}


def _is_drift(verdict: str) -> bool:
    return verdict not in ("EXACT", "MISSING", "MISMATCH")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def parse_iso(d: Any) -> date | None:
    if not d or not isinstance(d, str):
        return None
    try:
        y, m, dd = (int(x) for x in d[:10].split("-"))
        return date(y, m, dd)
    except (ValueError, TypeError):
        return None


def age_years(dob: date, today: date) -> float:
    days = (today - dob).days
    return round(days / 365.2425, 2)


def full_years(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def months_between(earlier: date, later: date) -> float:
    return round((later - earlier).days / 30.4375, 1)


def inr(n: int | float | None) -> str:
    """Indian digit grouping: 450000 -> 4,50,000."""
    if n is None:
        return "—"
    n = int(round(n))
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        s = head + "," + tail
    return ("-" if n < 0 else "") + "Rs. " + s


def _rule(rule_id: str, title: str, penalties: dict) -> dict:
    return {
        "id": rule_id,
        "title": title,
        "status": PASS,
        "penalty": 0,
        "max_penalty": penalties[rule_id]["FAIL"],
        "checks": [],        # boolean trace shown in the inspector drawer
        "findings": [],      # human-readable defects
        "fix": [],           # concrete corrective steps (English)
    }


def _check(rule: dict, name: str, ok: bool | None, detail: str, on_fail: str = FAIL) -> None:
    """Record a boolean check; escalate the rule status if it did not pass."""
    status = PASS if ok else (WARN if ok is None else on_fail)
    rule["checks"].append({"check": name, "result": ok, "status": status, "detail": detail})
    if _SEVERITY[status] > _SEVERITY[rule["status"]]:
        rule["status"] = status
    if status != PASS:
        rule["findings"].append(detail)


def _finalise(rule: dict, penalties: dict) -> dict:
    rule["penalty"] = penalties[rule["id"]].get(rule["status"], 0) if rule["status"] != PASS else 0
    return rule


# --------------------------------------------------------------------------- #
# RULE 01 — UIDAI anchor name drift
# --------------------------------------------------------------------------- #
def rule_01(x: dict, rs: dict, ctx: dict) -> tuple[dict, list[dict]]:
    r = _rule("RULE_01_UIDAI_ANCHOR_NAME_DRIFT", "UIDAI Aadhaar anchor — name & father's-name drift",
              rs["penalties"])
    aad = x.get("aadhaar") or {}
    diffs: list[dict] = []
    anchor_name, anchor_father = aad.get("full_name"), aad.get("father_name")

    if not anchor_name:
        _check(r, "aadhaar.full_name readable", None,
               "Aadhaar name could not be read — the root anchor is missing, so no document can be verified.")
        r["fix"].append("Re-capture the Aadhaar card in daylight, flat, with the name line in focus.")
        return _finalise(r, rs["penalties"]), diffs

    comparisons = [
        ("marksheet_10th", "student_name", "full_name", "Student name"),
        ("marksheet_10th", "father_name", "father_name", "Father's name"),
        ("income_caste_cert", "applicant_name", "full_name", "Student name"),
        ("income_caste_cert", "father_name", "father_name", "Father's name"),
        ("bank_passbook", "account_holder_name", "full_name", "Account holder"),
    ]
    student_drift_docs, father_drift_docs = [], []
    for doc, field, anchor_field, label in comparisons:
        d = x.get(doc)
        if not d:
            continue
        anchor_val = aad.get(anchor_field)
        val = d.get(field)
        if anchor_field == "father_name" and not anchor_val:
            continue
        m = match_names(anchor_val, val)
        # A bank account in the father's name is a PFMS defect handled by RULE_03,
        # not a name-drift defect.
        if doc == "bank_passbook" and m["verdict"] != "EXACT" and anchor_father and \
                match_names(anchor_father, val)["verdict"] in ("EXACT", "INITIAL_VARIANT"):
            m = {**m, "verdict": "PARENT_ACCOUNT", "notes": ["account is in parent's name — see RULE_03"]}

        is_student = anchor_field == "full_name"
        if m["verdict"] == "EXACT" or m["verdict"] == "PARENT_ACCOUNT":
            sev = PASS
        elif m["verdict"] == "MISSING":
            sev = WARN
        elif is_student:
            sev = FAIL           # NSP OTR + PFMS name match are strict on the student's name
        else:
            sev = WARN if _is_drift(m["verdict"]) else FAIL

        diffs.append({
            "doc": doc, "doc_label": DOC_LABELS[doc], "field": field, "label": label,
            "anchor_value": display_name(anchor_val), "doc_value": display_name(val),
            "verdict": m["verdict"], "severity": sev,
            "drift_tokens": m["drift_tokens"], "notes": m["notes"],
        })
        detail = (f"{label} on {DOC_LABELS[doc]} is '{display_name(val) or '—'}' but Aadhaar says "
                  f"'{display_name(anchor_val)}' ({m['verdict'].replace('_', ' ').lower()}).")
        _check(r, f"{doc}.{field} == aadhaar.{anchor_field}",
               True if sev == PASS else (None if sev == WARN and m["verdict"] == "MISSING" else False),
               detail if sev != PASS else f"{label} on {DOC_LABELS[doc]} matches Aadhaar exactly.",
               on_fail=sev if sev != PASS else FAIL)
        if sev != PASS and m["verdict"] != "MISSING":
            (student_drift_docs if is_student else father_drift_docs).append(DOC_LABELS[doc])

    if student_drift_docs:
        r["findings"].append(
            "NSP OTR locks name, DOB and gender from Aadhaar e-KYC permanently on submission; "
            "PFMS then name-matches every payout against it. Mismatching documents are rejected at "
            "institute (L1) verification.")
        r["fix"].append(
            "Execute the pre-filled 'One-and-Same Person' self-declaration affidavit (generated below) "
            "on non-judicial stamp paper and get it notarised.")
        r["fix"].append(
            f"Preferably get the name corrected at source on: {', '.join(sorted(set(student_drift_docs)))} "
            f"so it reads exactly as on Aadhaar.")
    if father_drift_docs:
        r["fix"].append(
            f"Father's name differs on {', '.join(sorted(set(father_drift_docs)))} — include the father's-name "
            f"clause in the affidavit and attach it with the certificate upload.")
    return _finalise(r, rs["penalties"]), diffs


# --------------------------------------------------------------------------- #
# RULE 02 — DOB consistency + Turning-18 OTR alert
# --------------------------------------------------------------------------- #
def rule_02(x: dict, rs: dict, ctx: dict) -> dict:
    r = _rule("RULE_02_DOB_AND_TURNING_18_OTR_LOCK", "DOB consistency & Turning-18 minor-to-adult OTR lock",
              rs["penalties"])
    today: date = ctx["today"]
    aad_dob = parse_iso((x.get("aadhaar") or {}).get("dob"))
    mk_dob = parse_iso((x.get("marksheet_10th") or {}).get("dob"))

    if not aad_dob:
        _check(r, "aadhaar.dob readable", None, "Aadhaar date of birth not readable (or only year of birth printed).")
        r["fix"].append("Download e-Aadhaar showing full DOB, or update DOB at an Aadhaar Seva Kendra.")
    if x.get("marksheet_10th") and not mk_dob:
        _check(r, "marksheet_10th.dob readable", None, "10th Marksheet date of birth not readable.")
    if aad_dob and mk_dob:
        same = aad_dob == mk_dob
        _check(r, "aadhaar.dob == marksheet_10th.dob", same,
               f"DOB mismatch: Aadhaar {aad_dob.isoformat()} vs 10th Marksheet {mk_dob.isoformat()}. "
               f"NSP treats the 10th certificate as DOB proof and OTR locks the Aadhaar DOB.")
        if not same:
            r["fix"].append("Update DOB in Aadhaar (as per 10th certificate) at an Aadhaar Seva Kendra BEFORE "
                            "creating the OTR — it cannot be edited after locking.")
    if aad_dob:
        age = age_years(aad_dob, today)
        r["age_years"] = age
        if 18.0 <= age < 19.0:
            _check(r, "18.0 <= age < 19.0 (turning-18 window)", False,
                   f"Applicant is {age:.1f} years old — inside the Turning-18 window. A minor OTR created with a "
                   f"guardian must be updated to the student's own adult Aadhaar with biometric e-KYC.",
                   on_fail=WARN)
            r["fix"].append("Complete Aadhaar biometric update (mandatory after 15/18) and re-do OTR face/biometric "
                            "e-KYC on the student's own Aadhaar before applying.")
        else:
            _check(r, "age outside turning-18 window", True, f"Applicant age {age:.1f} years.")
    return _finalise(r, rs["penalties"])


# --------------------------------------------------------------------------- #
# RULE 03 — PFMS & NPCI Aadhaar Payment Bridge mapper audit
# --------------------------------------------------------------------------- #
def rule_03(x: dict, rs: dict, ctx: dict, scheme: dict) -> dict:
    r = _rule("RULE_03_PFMS_AND_NPCI_MAPPER_AUDIT", "PFMS payout & NPCI Aadhaar DBT mapper audit", rs["penalties"])
    bank = x.get("bank_passbook")
    aad = x.get("aadhaar") or {}
    if not bank:
        _check(r, "bank_passbook present", None, "Bank passbook not provided — PFMS readiness cannot be verified.")
        return _finalise(r, rs["penalties"])

    # (a) Account must be in the student's own name.
    parent_only = bool(bank.get("is_parent_only_or_invalid_joint"))
    _check(r, "account in student's own name (not parent-only / invalid joint)", not parent_only,
           f"Account holder '{display_name(bank.get('account_holder_name'))}' is not the student alone. NSP mandates "
           f"an active account in the student's own name; parent or joint-first-holder accounts fail PFMS validation.")
    if parent_only:
        r["fix"].append("Open a regular savings account in the student's own name (any bank) and seed it with Aadhaar.")

    # (b) Account type vs scheme payout ceilings.
    acct = bank.get("account_type") or "UNKNOWN"
    payout = scheme.get("max_annual_payout_inr", 0)
    ceiling = rs["small_account_balance_ceiling_inr"]
    age = None
    dob = parse_iso(aad.get("dob"))
    if dob:
        age = full_years(dob, ctx["today"])
    if acct == "MINOR_SAVINGS":
        bad = (age is None or age >= 18) or payout >= ceiling
        _check(r, "account_type != MINOR_SAVINGS for adult beneficiary", not bad,
               f"Account is a MINOR savings account but the student is {age if age is not None else 'an adult'}. "
               f"Minor accounts must be converted to a regular (major) account on attaining 18; PFMS rejects "
               f"guardian-operated accounts for adult beneficiaries.")
        if bad:
            r["fix"].append("Visit the branch with Aadhaar + PAN/photo and request 'minor-to-major account conversion' "
                            "with fresh KYC (request included in the generated bank letter).")
    elif acct == "PMJDY_BASIC":
        bad = payout >= ceiling
        _check(r, "PMJDY/BSBDA small-account ceiling not breached by payout", not bad,
               f"PMJDY basic / small account with a {inr(ceiling)} balance ceiling; a {scheme['short']} credit of up to "
               f"{inr(payout)} risks a credit-limit bounce.")
        if bad:
            r["fix"].append("Upgrade the PMJDY/BSBDA small account to a full-KYC regular savings account.")
    else:
        _check(r, "account_type eligible", acct not in ("CURRENT",),
               f"Account type {acct} cannot receive DBT scholarship credits.")

    # (c) NPCI mapper seeding — distinct from bank-side Aadhaar KYC.
    seeded = bank.get("npci_dbt_seeded")
    if seeded is None:
        _check(r, "npci_dbt_seeded == True", None,
               "NPCI Aadhaar Payment Bridge (DBT) mapper status not visible on passbook — unverified. Bank-side "
               "Aadhaar KYC does NOT imply NPCI mapper seeding.")
        r["fix"].append("Check 'Bank Seeding Status' on myAadhaar (resident.uidai.gov.in) and print the result.")
    else:
        _check(r, "npci_dbt_seeded == True", bool(seeded),
               "Account is NOT seeded in the NPCI Aadhaar Payment Bridge mapper. Note: Aadhaar e-KYC on the bank "
               "account is NOT the same as NPCI DBT mapper seeding — PFMS routes scholarship credit via the mapper, "
               "so the payout will bounce.")
        if not seeded:
            r["fix"].append("Submit the pre-filled NPCI Aadhaar DBT seeding consent letter (generated below) at the "
                            "branch and ask for the NPCI mapper confirmation SMS.")

    # (d) IFSC sanity.
    ifsc = bank.get("ifsc")
    if ifsc:
        _check(r, "ifsc matches ^[A-Z]{4}0[A-Z0-9]{6}$", bool(re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc)),
               f"IFSC '{ifsc}' is malformed — PFMS account validation will fail.", on_fail=WARN)

    # (e) Dormancy.
    months = bank.get("months_since_last_txn")
    if months is not None:
        dormant = months > rs["dormancy_months"]
        _check(r, f"months_since_last_txn <= {rs['dormancy_months']}", not dormant,
               f"Last transaction {months:.0f} months ago — account is likely dormant/inoperative; PFMS credits to "
               f"inoperative accounts bounce back.", on_fail=WARN)
        if dormant:
            r["fix"].append("Re-activate the account: do a small deposit/withdrawal at the branch with fresh KYC.")
    return _finalise(r, rs["penalties"])


# --------------------------------------------------------------------------- #
# RULE 04 — Certificate FY, authority & income ceiling
# --------------------------------------------------------------------------- #
def rule_04(x: dict, rs: dict, ctx: dict, scheme: dict) -> dict:
    r = _rule("RULE_04_CERT_FY_2026_27_AND_CEILING", f"Income/caste certificate — FY {rs['current_fy']}, "
              f"issuing authority & income ceiling", rs["penalties"])
    c = x.get("income_caste_cert")
    if not c:
        _check(r, "income_caste_cert present", None, "Income/caste certificate not provided.")
        return _finalise(r, rs["penalties"])

    fy = c.get("financial_year")
    if not fy:
        _check(r, f"financial_year == '{rs['current_fy']}'", None, "Certificate financial year not readable.")
    else:
        ok = fy == rs["current_fy"]
        _check(r, f"financial_year == '{rs['current_fy']}'", ok,
               f"Certificate is for FY {fy} — expired. NSP requires a certificate valid for FY {rs['current_fy']}.")
        if not ok:
            r["fix"].append(f"Apply for a fresh FY {rs['current_fy']} income certificate on the State e-District / "
                            f"e-Sevai portal (typically 7–15 working days) before the NSP deadline.")

    auth = c.get("issuing_authority_present")
    _check(r, "issuing_authority_present == True", auth if auth is not None else None,
           "No issuing authority seal/signature (Tahsildar / Revenue Officer) detected — certificate will be "
           "rejected at L1 verification.")
    if auth is False:
        r["fix"].append("Obtain a digitally signed certificate or one bearing the Tahsildar's seal and signature.")

    income = c.get("annual_income_inr")
    limit = scheme["income_limit_inr"]
    if income is None:
        _check(r, "annual_income_inr <= scheme_income_limit", None, "Annual family income not readable.")
    else:
        ok = income <= limit
        _check(r, f"annual_income_inr <= {limit}", ok,
               f"Family income {inr(income)} exceeds the {scheme['short']} ceiling of {inr(limit)} — ineligible.")
        if not ok:
            r["fix"].append("Check whether a different scheme with a higher ceiling applies (e.g. AICTE Pragati: Rs. 8,00,000).")
    if not c.get("certificate_no"):
        _check(r, "certificate_no present", None, "Certificate number not readable — NSP asks for it in the form.")
    return _finalise(r, rs["penalties"])


# --------------------------------------------------------------------------- #
# RULE 05 — NSP 200 KB upload ceiling & legibility
# --------------------------------------------------------------------------- #
def rule_05(x: dict, rs: dict, ctx: dict) -> dict:
    r = _rule("RULE_05_NSP_200KB_AND_LEGIBILITY_GATE", "NSP 200 KB upload ceiling & legibility gate", rs["penalties"])
    files = ctx.get("files") or {}
    limit = rs["nsp_max_upload_bytes"]
    for doc, label in DOC_LABELS.items():
        meta = files.get(doc)
        if meta and meta.get("original_bytes") is not None:
            size = int(meta["original_bytes"])
            _check(r, f"{doc}.original_bytes <= {limit}", size <= limit,
                   f"{label} original file is {size / 1024:.0f} KB — exceeds NSP's 200 KB upload ceiling; the portal "
                   f"will refuse it. Use the 1-click <190 KB NSP-ready download.", on_fail=WARN)
        leg = (x.get(doc) or {}).get("legibility_score")
        if leg is not None:
            _check(r, f"{doc}.legibility_score >= {rs['min_legibility']}", leg >= rs["min_legibility"],
                   f"{label} legibility {leg:.2f} is below {rs['min_legibility']:.2f} — L1 verifiers reject blurry "
                   f"scans.", on_fail=WARN)
        if (x.get(doc) or {}).get("doc_type_ok") is False:
            _check(r, f"{doc} slot holds the right document", False,
                   f"The file in the {label} slot does not look like a {label}.", on_fail=WARN)
    if r["status"] != PASS:
        r["fix"].append("Download the NSP-ready (<190 KB) compressed copy for each flagged document and upload that.")
    return _finalise(r, rs["penalties"])


# --------------------------------------------------------------------------- #
# RULE 06 — Mutually exclusive scheme guard
# --------------------------------------------------------------------------- #
def rule_06(x: dict, rs: dict, ctx: dict) -> dict:
    r = _rule("RULE_06_MUTUALLY_EXCLUSIVE_SCHEME_GUARD", "Mutually exclusive Central/State scheme guard",
              rs["penalties"])
    selected = [ctx["scheme_id"]] + [s for s in (ctx.get("also_applying") or []) if s != ctx["scheme_id"]]
    conflicts = []
    for c in rs["exclusivity_conflicts"]:
        a, b = c["pair"]
        if a in selected and b in selected:
            conflicts.append(c)
    names = {k: v["short"] for k, v in rs["schemes"].items()}
    if not conflicts:
        _check(r, "no overlapping scheme pair selected", True,
               "Only non-conflicting scheme(s) selected: " + ", ".join(names.get(s, s) for s in selected))
    for c in conflicts:
        a, b = c["pair"]
        _check(r, f"not ({a} AND {b})", False,
               f"Applying to both {names.get(a, a)} and {names.get(b, b)}: {c['reason']}")
    if conflicts:
        r["fix"].append("Withdraw all but one scholarship application for this academic year before the institute "
                        "verification (L1) stage to avoid debarment.")
    r["selected_schemes"] = selected
    return _finalise(r, rs["penalties"])


# --------------------------------------------------------------------------- #
# Advisories (never change rule status, -2 each)
# --------------------------------------------------------------------------- #
def advisories(x: dict, rs: dict, ctx: dict, scheme: dict) -> list[dict]:
    out = []
    p = rs["advisory_penalty"]
    months = (x.get("bank_passbook") or {}).get("months_since_last_txn")
    if months is not None and rs["pre_dormancy_months"] < months <= rs["dormancy_months"]:
        out.append({"id": "ADV_PRE_DORMANCY", "penalty": p,
                    "message": f"No bank transaction for {months:.0f} months — do one small transaction before the "
                               f"payout window so the account does not turn inoperative."})
    income = (x.get("income_caste_cert") or {}).get("annual_income_inr")
    limit = scheme["income_limit_inr"]
    if income is not None and 0.9 * limit <= income <= limit:
        out.append({"id": "ADV_INCOME_CEILING_PROXIMITY", "penalty": p,
                    "message": f"Declared income {inr(income)} is within 10% of the {inr(limit)} ceiling — any "
                               f"upward revision on re-issue will make the student ineligible."})
    return out


# --------------------------------------------------------------------------- #
# Compiler entry point
# --------------------------------------------------------------------------- #
VERDICTS = {
    "BLOCKED_OTR": {"code": "BLOCKED_OTR", "label": "BLOCKED — DO NOT LOCK OTR", "tone": "fail"},
    "BLOCKED_PFMS": {"code": "BLOCKED_PFMS", "label": "BLOCKED — PFMS PAYOUT WILL BOUNCE", "tone": "fail"},
    "CAUTION": {"code": "CAUTION", "label": "CAUTION — FIX BEFORE FINAL SUBMIT", "tone": "warn"},
    "READY": {"code": "READY", "label": "VERIFIED READY — OTR & PFMS READY", "tone": "pass"},
}


def compile_dossier(extracted: dict, scheme_id: str, also_applying: list[str] | None = None,
                    files: dict | None = None, today: date | None = None, ruleset: dict | None = None) -> dict:
    rs = ruleset or default_ruleset()
    if scheme_id not in rs["schemes"]:
        raise ValueError(f"unknown scheme_id {scheme_id!r}")
    scheme = rs["schemes"][scheme_id]
    ctx = {"today": today or date.today(), "scheme_id": scheme_id,
           "also_applying": [s for s in (also_applying or []) if s in rs["schemes"]], "files": files or {}}

    r1, diffs = rule_01(extracted, rs, ctx)
    rules = [r1, rule_02(extracted, rs, ctx), rule_03(extracted, rs, ctx, scheme),
             rule_04(extracted, rs, ctx, scheme), rule_05(extracted, rs, ctx), rule_06(extracted, rs, ctx)]
    adv = advisories(extracted, rs, ctx, scheme)

    total_penalty = sum(r["penalty"] for r in rules) + sum(a["penalty"] for a in adv)
    score = max(0, min(100, 100 - total_penalty))

    st = {r["id"][:7]: r["status"] for r in rules}
    if FAIL in (st["RULE_01"], st["RULE_02"]):
        verdict = VERDICTS["BLOCKED_OTR"]
    elif st["RULE_03"] == FAIL:
        verdict = VERDICTS["BLOCKED_PFMS"]
    elif any(s != PASS for s in st.values()):
        verdict = VERDICTS["CAUTION"]
    else:
        verdict = VERDICTS["READY"]

    return {
        "score": score,
        "verdict": verdict,
        "rules": rules,
        "advisories": adv,
        "diff": diffs,
        "scheme": scheme,
        "ruleset_version": rs["version"],
        "evaluated_on": ctx["today"].isoformat(),
        "summary": {
            "fail": sum(r["status"] == FAIL for r in rules),
            "warn": sum(r["status"] == WARN for r in rules),
            "pass": sum(r["status"] == PASS for r in rules),
            "total_penalty": total_penalty,
        },
    }
