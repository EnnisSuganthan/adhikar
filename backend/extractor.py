"""
Amazon Bedrock (Nova Lite) multimodal field extractor.

Contract: the model ONLY transcribes fields into strict JSON. It is never asked
whether a student is eligible. Every derived value (account type enum, months
since last transaction, parent-only flag, FY normalisation, income parsing,
Aadhaar masking) is computed deterministically in Python afterwards.

Image bytes live only in RAM for the duration of the request.
"""

from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

DOC_TYPES = ("aadhaar", "marksheet_10th", "income_caste_cert", "bank_passbook")

# Primary model: amazon.nova-lite-v1:0. If the region rejects on-demand calls
# to the base model id (ap-south-1 may require the APAC cross-region inference
# profile), the extractor retries with the profile id and remembers whichever
# works for the warm container. No redeploy needed either way.
MODEL_CANDIDATES = list(dict.fromkeys(m for m in [
    os.environ.get("BEDROCK_MODEL_ID"),
    "amazon.nova-lite-v1:0",
    "apac.amazon.nova-lite-v1:0",
] if m))

_SYSTEM = (
    "You are a meticulous document field transcriber for Indian scholarship paperwork. "
    "Transcribe exactly what is printed. Never guess, never correct spellings, never expand initials. "
    "If a field is not visible, output null. Output ONLY one JSON object, no prose, no markdown. "
    "The first 8 digits of any Aadhaar number have been deliberately blacked out by the user's browser for "
    "privacy; never attempt to reconstruct them and never output more than the last 4 digits of any Aadhaar number. "
    "You do NOT decide eligibility."
)

_COMMON = (
    '"document_type_detected": one of "aadhaar","marksheet_10th","income_caste_cert","bank_passbook","other", '
    '"legibility_score": number 0.0-1.0 (how clearly the text can be read; 1.0 = crisp scan)'
)

_PROMPTS = {
    "aadhaar": (
        "This should be an Aadhaar card. Return JSON with keys: "
        '"full_name" (name exactly as printed, UPPERCASE), '
        '"father_name" (from the S/O, D/O or Father line, UPPERCASE, without the S/O prefix; null if absent), '
        '"dob" (as printed, e.g. 14/03/2007), "gender" ("MALE"/"FEMALE"/"TRANSGENDER"), '
        '"aadhaar_last4" (only the last 4 visible digits), ' + _COMMON + "."
    ),
    "marksheet_10th": (
        "This should be a Class 10 (SSLC/Secondary) marksheet. Return JSON with keys: "
        '"student_name" (exactly as printed, keep initials and their position, UPPERCASE), '
        '"father_name" (exactly as printed, UPPERCASE), "dob" (as printed), "board" (examining board name), '
        '"roll_no", ' + _COMMON + "."
    ),
    "income_caste_cert": (
        "This should be an Indian income and/or caste certificate. Return JSON with keys: "
        '"applicant_name" (UPPERCASE, as printed), "father_name" (UPPERCASE, as printed, keep initials), '
        '"annual_income_inr" (annual family income as printed, digits only, e.g. 420000), '
        '"financial_year" (the financial year the certificate is valid for / issued for, as printed e.g. 2026-27), '
        '"issuing_authority_present" (true if an issuing officer designation AND seal or signature is visible), '
        '"issuing_authority" (designation, e.g. TAHSILDAR), "certificate_no", "issue_date" (as printed), '
        + _COMMON + "."
    ),
    "bank_passbook": (
        "This should be the front page of an Indian bank passbook. Return JSON with keys: "
        '"account_holder_name" (primary holder, UPPERCASE, as printed), '
        '"joint_holder_name" (second holder if any, else null), '
        '"guardian_name" (if the account is operated by a guardian, else null), '
        '"account_type_printed" (account type text exactly as printed), '
        '"account_last4" (last 4 digits of the account number), "ifsc", "bank_name", '
        '"last_txn_date" (date of the most recent transaction entry, as printed), '
        '"aadhaar_kyc_text" (verbatim text of any Aadhaar/KYC status line, else null), '
        '"npci_mapper_text" (verbatim text of any NPCI / DBT / Aadhaar-seeding-in-mapper status line, else null), '
        '"npci_dbt_seeded" (true if the passbook explicitly says the account IS seeded/active in the NPCI DBT mapper, '
        'false if it explicitly says NOT seeded, null if not stated. Aadhaar KYC alone is NOT NPCI seeding), '
        + _COMMON + "."
    ),
}


# --------------------------------------------------------------------------- #
# Deterministic normalisers
# --------------------------------------------------------------------------- #
def norm_name(v) -> str | None:
    if not v or not isinstance(v, str):
        return None
    v = re.sub(r"^\s*(S|D|W|C)\s*/\s*O\s*[:\-]?\s*", "", v.strip(), flags=re.I)
    v = re.sub(r"\s+", " ", v).strip().upper()
    return v or None


_MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


def norm_date(v) -> str | None:
    """Indian documents print DD/MM/YYYY; normalise to ISO. Returns None if unparseable."""
    if not v or not isinstance(v, str):
        return None
    s = v.strip().upper()
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
    else:
        m = re.search(r"(\d{1,2})[/\-. ](\d{1,2})[/\-. ](\d{4})", s)
        if m:
            d, mo, y = int(m[1]), int(m[2]), int(m[3])
        else:
            m = re.search(r"(\d{1,2})[\s\-]*([A-Z]{3})[A-Z]*[\s\-,]*(\d{4})", s)
            if not m or m[2] not in _MONTHS:
                return None
            d, mo, y = int(m[1]), _MONTHS[m[2]], int(m[3])
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def norm_fy(v) -> str | None:
    if not v:
        return None
    m = re.search(r"(20\d\d)\s*[-–/ ]\s*(20)?(\d\d)", str(v))
    if not m:
        return None
    return f"{m[1]}-{m[3]}"


def norm_income(v) -> int | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(v).replace("Rs.", " ").replace("INR", " "))
    if not m:
        return None
    return int(float(m[0].replace(",", "")))


def norm_bool(v) -> bool | None:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "yes", "y", "seeded", "active"):
            return True
        if s in ("false", "no", "n", "not seeded", "inactive"):
            return False
    return None


def norm_score(v) -> float | None:
    try:
        f = float(v)
        return round(max(0.0, min(1.0, f)), 2)
    except (TypeError, ValueError):
        return None


def last4(v) -> str | None:
    digits = re.sub(r"\D", "", str(v or ""))
    return digits[-4:] if len(digits) >= 4 else None


def map_account_type(text: str | None) -> str:
    t = (text or "").upper()
    if "MINOR" in t:
        return "MINOR_SAVINGS"
    if any(k in t for k in ("PMJDY", "JAN DHAN", "JANDHAN", "BSBDA", "BASIC SAVINGS", "SMALL ACCOUNT")):
        return "PMJDY_BASIC"
    if "CURRENT" in t:
        return "CURRENT"
    if "JOINT" in t:
        return "JOINT_SAVINGS"
    if "SAVING" in t or t.strip() in ("SB", "S/B"):
        return "SAVINGS"
    return "UNKNOWN"


def infer_npci_seeded(raw_bool, mapper_text: str | None) -> bool | None:
    t = (mapper_text or "").upper()
    if t:
        if re.search(r"\b(NOT|NON|UN)[\s\-]?SEEDED\b|\bINACTIVE\b|\bNOT\s+MAPPED\b|\bNOT\s+LINKED\b", t):
            return False
        if re.search(r"\bSEEDED\b|\bACTIVE\b|\bMAPPED\b|\bLINKED\b", t):
            return True
    return norm_bool(raw_bool)


_AADHAAR_FULL = re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")


def scrub(obj):
    """Defence in depth: mask any 12-digit Aadhaar-like number that slipped through."""
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    if isinstance(obj, str):
        return _AADHAAR_FULL.sub(lambda m: "XXXX XXXX " + re.sub(r"\D", "", m[0])[-4:], obj)
    return obj


def normalise(doc: str, raw: dict, today: date) -> dict:
    """Map raw model output onto the strict PRAMAAN schema, computing derived fields in Python."""
    raw = scrub(raw or {})
    detected = raw.get("document_type_detected")
    common = {
        "legibility_score": norm_score(raw.get("legibility_score")),
        "document_type_detected": detected,
        "doc_type_ok": None if detected is None else detected == doc,
    }
    if doc == "aadhaar":
        l4 = last4(raw.get("aadhaar_last4"))
        g = str(raw.get("gender") or "").upper()
        return {
            "full_name": norm_name(raw.get("full_name")),
            "father_name": norm_name(raw.get("father_name")),
            "dob": norm_date(raw.get("dob")),
            "gender": "FEMALE" if g.startswith("F") else "MALE" if g.startswith("M") else
                      "TRANSGENDER" if g.startswith("T") else None,
            "masked_number": f"XXXX XXXX {l4}" if l4 else None,
            **common,
        }
    if doc == "marksheet_10th":
        return {
            "student_name": norm_name(raw.get("student_name")),
            "father_name": norm_name(raw.get("father_name")),
            "dob": norm_date(raw.get("dob")),
            "board": (raw.get("board") or None),
            "roll_no": (str(raw["roll_no"]).strip() if raw.get("roll_no") else None),
            **common,
        }
    if doc == "income_caste_cert":
        return {
            "applicant_name": norm_name(raw.get("applicant_name")),
            "father_name": norm_name(raw.get("father_name")),
            "annual_income_inr": norm_income(raw.get("annual_income_inr")),
            "financial_year": norm_fy(raw.get("financial_year")),
            "issuing_authority_present": norm_bool(raw.get("issuing_authority_present")),
            "issuing_authority": raw.get("issuing_authority") or None,
            "certificate_no": (str(raw["certificate_no"]).strip() if raw.get("certificate_no") else None),
            "issue_date": norm_date(raw.get("issue_date")),
            **common,
        }
    if doc == "bank_passbook":
        holder = norm_name(raw.get("account_holder_name"))
        joint = norm_name(raw.get("joint_holder_name"))
        acct_type = map_account_type(raw.get("account_type_printed"))
        if joint and acct_type == "SAVINGS":
            acct_type = "JOINT_SAVINGS"
        last_txn = norm_date(raw.get("last_txn_date"))
        months = None
        if last_txn:
            months = round((today - date.fromisoformat(last_txn)).days / 30.4375, 1)
        ifsc = re.sub(r"[^A-Z0-9]", "", str(raw.get("ifsc") or "").upper()) or None
        return {
            "account_holder_name": holder,
            "joint_holder_name": joint,
            "guardian_name": norm_name(raw.get("guardian_name")),
            "account_type": acct_type,
            "account_type_printed": raw.get("account_type_printed") or None,
            # Filled in by finalise_cross_doc() once the Aadhaar anchor is known.
            "is_parent_only_or_invalid_joint": False,
            "account_last4": last4(raw.get("account_last4")),
            "ifsc": ifsc,
            "bank_name": raw.get("bank_name") or None,
            "last_txn_date": last_txn,
            "months_since_last_txn": months,
            "aadhaar_kyc_text": raw.get("aadhaar_kyc_text") or None,
            "npci_mapper_text": raw.get("npci_mapper_text") or None,
            "npci_dbt_seeded": infer_npci_seeded(raw.get("npci_dbt_seeded"), raw.get("npci_mapper_text")),
            **common,
        }
    raise ValueError(doc)


def finalise_cross_doc(extracted: dict) -> dict:
    """Deterministically derive the parent-only / invalid-joint flag against the Aadhaar anchor."""
    from rule_engine import match_names

    bank, aad = extracted.get("bank_passbook"), extracted.get("aadhaar") or {}
    if bank and aad.get("full_name"):
        holder = bank.get("account_holder_name")
        holder_is_student = match_names(aad["full_name"], holder)["verdict"] not in ("MISMATCH", "MISSING", "PARTIAL")
        holder_is_father = bool(aad.get("father_name")) and match_names(aad["father_name"], holder)["verdict"] in (
            "EXACT", "INITIAL_VARIANT", "SPELLING_VARIANT")
        joint = bank.get("joint_holder_name")
        bank["is_parent_only_or_invalid_joint"] = (not holder_is_student) or holder_is_father or bool(joint)
    return extracted


# --------------------------------------------------------------------------- #
# Bedrock call
# --------------------------------------------------------------------------- #
def _parse_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.M)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("model returned no JSON object")
    return json.loads(text[start:end + 1])


class BedrockExtractor:
    name = "bedrock-nova-lite"

    def __init__(self, client=None):
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client(
                "bedrock-runtime",
                region_name=os.environ.get("BEDROCK_REGION", os.environ.get("AWS_REGION", "ap-south-1")),
                config=Config(retries={"max_attempts": 6, "mode": "adaptive"},
                              read_timeout=25, connect_timeout=5),
            )
        self.client = client
        self.model_id = MODEL_CANDIDATES[0]

    def _converse(self, doc: str, image: bytes, fmt: str) -> tuple[dict, dict]:
        last_err = None
        candidates = [self.model_id] + [m for m in MODEL_CANDIDATES if m != self.model_id]
        for model in candidates:
            try:
                resp = self.client.converse(
                    modelId=model,
                    system=[{"text": _SYSTEM}],
                    messages=[{"role": "user", "content": [
                        {"image": {"format": fmt, "source": {"bytes": image}}},
                        {"text": _PROMPTS[doc]},
                    ]}],
                    inferenceConfig={"maxTokens": 700, "temperature": 0.0, "topP": 0.1},
                )
                self.model_id = model  # remember the profile that works for this warm container
                text = "".join(c.get("text", "") for c in resp["output"]["message"]["content"])
                usage = resp.get("usage", {})
                return _parse_json(text), {"model_id": model, "input_tokens": usage.get("inputTokens"),
                                           "output_tokens": usage.get("outputTokens"),
                                           "bedrock_latency_ms": resp.get("metrics", {}).get("latencyMs")}
            except Exception as e:  # noqa: BLE001 — try next candidate only for model-id problems
                last_err = e
                code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
                if code in ("ValidationException", "ResourceNotFoundException", "AccessDeniedException"):
                    continue
                raise
        raise last_err  # type: ignore[misc]

    def extract_one(self, doc: str, image: bytes, fmt: str, today: date) -> tuple[dict, dict]:
        t0 = time.perf_counter()
        raw, meta = self._converse(doc, image, fmt)
        meta["wall_ms"] = round((time.perf_counter() - t0) * 1000)
        return normalise(doc, raw, today), meta

    def extract_all(self, images: dict[str, tuple[bytes, str]], today: date) -> tuple[dict, dict]:
        """Run the 4 document extractions in parallel threads. Returns (extracted, per-doc meta)."""
        out, meta, errors = {}, {}, {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {doc: pool.submit(self.extract_one, doc, img, fmt, today) for doc, (img, fmt) in images.items()}
            for doc, f in futs.items():
                try:
                    out[doc], meta[doc] = f.result()
                except Exception as e:  # noqa: BLE001
                    errors[doc] = f"{type(e).__name__}: {str(e)[:160]}"
        return finalise_cross_doc(out), {"per_doc": meta, "errors": errors, "model_id": self.model_id}


class FixtureExtractor:
    """
    LOCAL DEVELOPMENT ONLY (PRAMAAN_EXTRACTOR=fixture). Returns the ground-truth
    fields printed on the synthetic sample bundles so the UI and rule engine can
    be exercised offline. Responses are labelled extraction_mode=local-fixture
    and the UI shows that label; the deployed Lambda never enables this.
    """
    name = "local-fixture"

    def __init__(self, fixtures: dict):
        self.fixtures = fixtures
        self.model_id = "local-fixture"

    def extract_all(self, images, today, hint=None):
        bundle = self.fixtures.get(hint or "")
        if not bundle:
            raise ValueError("fixture mode only supports preset dossiers")
        out = {doc: normalise(doc, bundle[doc], today) for doc in images if doc in bundle}
        return finalise_cross_doc(out), {"per_doc": {d: {"model_id": "local-fixture", "wall_ms": 0} for d in out},
                                         "errors": {}, "model_id": "local-fixture"}
