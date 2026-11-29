"""
Run:  cd backend && python -m pytest -q      (or: python -m unittest discover -s tests)
"""

import base64
import io
import json
import os
import sys
import unittest
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["PRAMAAN_DISABLE_DDB"] = "1"

import lambda_function  # noqa: E402
import remediation  # noqa: E402
from extractor import BedrockExtractor, finalise_cross_doc, norm_date, norm_fy, norm_income, normalise  # noqa: E402
from rule_engine import FAIL, PASS, WARN, compile_dossier, inr, match_names  # noqa: E402
from tests.fixtures import FIXTURES  # noqa: E402

BUILD_DAY = date(2026, 11, 29)
DEMO_DAY = date(2026, 12, 17)
DOCS = ("aadhaar", "marksheet_10th", "income_caste_cert", "bank_passbook")


def extracted_for(bundle: str, today: date) -> dict:
    b = FIXTURES[bundle]
    return finalise_cross_doc({d: normalise(d, b[d], today) for d in DOCS})


def files_for(bundle: str) -> dict:
    big = FIXTURES[bundle]["_meta"].get("inflate_passbook_kb")
    return {d: {"original_bytes": (big * 1024 if (big and d == "bank_passbook") else 150 * 1024)} for d in DOCS}


def run(bundle: str, today: date = BUILD_DAY, also=None) -> dict:
    return compile_dossier(extracted_for(bundle, today), FIXTURES[bundle]["_meta"]["scheme_id"], also,
                           files_for(bundle), today)


def status(res, prefix):
    return next(r["status"] for r in res["rules"] if r["id"].startswith(prefix))


class TestNameMatcher(unittest.TestCase):
    def test_initial_vs_expanded(self):
        m = match_names("KARTHIK RAJ", "R. KARTHIK")
        self.assertEqual(m["verdict"], "INITIAL_VARIANT")
        self.assertIn("R", m["drift_tokens"])

    def test_exact_and_honorific(self):
        self.assertEqual(match_names("MEENA KUMARI", "Kum. Meena Kumari")["verdict"], "EXACT")
        self.assertEqual(match_names("ANJALI VERMA", "MS ANJALI VERMA")["verdict"], "EXACT")

    def test_mismatch(self):
        self.assertEqual(match_names("KARTHIK RAJ", "PRIYA SHARMA")["verdict"], "MISMATCH")

    def test_relation_prefix(self):
        self.assertEqual(match_names("SURESH VERMA", "S/O: SURESH VERMA")["verdict"], "EXACT")


class TestNormalisers(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(norm_date("14/03/2007"), "2007-03-14")
        self.assertEqual(norm_date("14-03-2007"), "2007-03-14")
        self.assertEqual(norm_date("14 Mar 2007"), "2007-03-14")
        self.assertIsNone(norm_date("Year of Birth: 2007"))

    def test_fy_and_income(self):
        self.assertEqual(norm_fy("FY 2026-2027"), "2026-27")
        self.assertEqual(norm_fy("2025-26"), "2025-26")
        self.assertEqual(norm_income("Rs. 4,20,000/-"), 420000)
        self.assertEqual(inr(450000), "Rs. 4,50,000")

    def test_aadhaar_scrub(self):
        out = normalise("aadhaar", {"full_name": "X Y 1234 5678 9012", "aadhaar_last4": "1234 5678 9012"}, BUILD_DAY)
        self.assertNotIn("5678", json.dumps(out))
        self.assertEqual(out["masked_number"], "XXXX XXXX 9012")

    def test_bank_derivations(self):
        b = normalise("bank_passbook", FIXTURES["bundle_1_fail"]["bank_passbook"], BUILD_DAY)
        self.assertEqual(b["account_type"], "MINOR_SAVINGS")
        self.assertFalse(b["npci_dbt_seeded"])
        self.assertAlmostEqual(b["months_since_last_txn"], 9.2, delta=0.3)
        self.assertNotIn("account_number", b)


class TestPresetScores(unittest.TestCase):
    """The three judge-sandbox dossiers must score 38 / 54 / 98 on build day AND demo day."""

    def test_scores_stable_until_demo_day(self):
        for day in (BUILD_DAY, DEMO_DAY):
            for bundle, b in FIXTURES.items():
                with self.subTest(bundle=bundle, day=day):
                    self.assertEqual(run(bundle, day)["score"], b["_meta"]["expected_score"])

    def test_dossier_a_failing(self):
        r = run("bundle_1_fail")
        self.assertEqual(r["verdict"]["code"], "BLOCKED_OTR")
        self.assertEqual(status(r, "RULE_01"), FAIL)
        self.assertEqual(status(r, "RULE_02"), PASS)
        self.assertEqual(status(r, "RULE_03"), FAIL)
        self.assertEqual({a["id"] for a in r["advisories"]}, {"ADV_PRE_DORMANCY", "ADV_INCOME_CEILING_PROXIMITY"})
        drift = [d for d in r["diff"] if d["severity"] != PASS]
        self.assertTrue(any(d["doc_value"] == "R. KARTHIK" and d["verdict"] == "INITIAL_VARIANT" for d in drift))
        r3 = next(x for x in r["rules"] if x["id"].startswith("RULE_03"))
        self.assertTrue(any("NOT the same as NPCI" in f for f in r3["findings"]))

    def test_dossier_b_caution(self):
        r = run("bundle_2_warn")
        self.assertEqual(r["verdict"]["code"], "CAUTION")
        self.assertEqual(status(r, "RULE_01"), WARN)   # father's name R. PRASAD
        self.assertEqual(status(r, "RULE_04"), FAIL)   # FY 2025-26
        self.assertEqual(status(r, "RULE_05"), WARN)   # 340 KB passbook
        self.assertEqual(status(r, "RULE_03"), PASS)

    def test_dossier_c_clean(self):
        r = run("bundle_3_pass")
        self.assertEqual(r["verdict"]["code"], "READY")
        self.assertTrue(all(x["status"] == PASS for x in r["rules"]))
        self.assertEqual([a["id"] for a in r["advisories"]], ["ADV_PRE_DORMANCY"])

    def test_dossier_d_turning_18(self):
        r = run("bundle_4_turning18")
        self.assertEqual(status(r, "RULE_02"), WARN)
        self.assertEqual(status(r, "RULE_03"), WARN)  # 14-month dormant account

    def test_rule_06_conflict(self):
        r = run("bundle_3_pass", also=["PM_USP_CSSS"])
        self.assertEqual(status(r, "RULE_06"), FAIL)
        self.assertEqual(r["score"], 98 - 15)

    def test_income_ceiling_breach(self):
        x = extracted_for("bundle_3_pass", BUILD_DAY)
        r = compile_dossier(x, "POST_MATRIC_SC_ST_OBC", today=BUILD_DAY)  # 3.1L > 2.5L
        self.assertEqual(status(r, "RULE_04"), FAIL)

    def test_parent_only_account(self):
        x = extracted_for("bundle_3_pass", BUILD_DAY)
        x["bank_passbook"]["account_holder_name"] = "SURESH VERMA"
        x = finalise_cross_doc(x)
        r = compile_dossier(x, "AICTE_PRAGATI_SAKSHAM", today=BUILD_DAY)
        self.assertEqual(status(r, "RULE_03"), FAIL)
        self.assertEqual(status(r, "RULE_01"), PASS)  # routed to RULE_03, not double-penalised
        self.assertEqual(r["verdict"]["code"], "BLOCKED_PFMS")

    def test_dob_mismatch(self):
        x = extracted_for("bundle_3_pass", BUILD_DAY)
        x["marksheet_10th"]["dob"] = "2006-11-15"
        self.assertEqual(status(compile_dossier(x, "AICTE_PRAGATI_SAKSHAM", today=BUILD_DAY), "RULE_02"), FAIL)

    def test_missing_documents_degrade_gracefully(self):
        x = {"aadhaar": extracted_for("bundle_3_pass", BUILD_DAY)["aadhaar"]}
        r = compile_dossier(x, "PM_USP_CSSS", today=BUILD_DAY)
        self.assertEqual(status(r, "RULE_03"), WARN)
        self.assertEqual(status(r, "RULE_04"), WARN)

    def test_deterministic(self):
        a = json.dumps(run("bundle_1_fail"), sort_keys=True)
        b = json.dumps(run("bundle_1_fail"), sort_keys=True)
        self.assertEqual(a, b)


class TestRemediation(unittest.TestCase):
    def test_pdfs_for_dossier_a(self):
        x = extracted_for("bundle_1_fail", BUILD_DAY)
        res = run("bundle_1_fail")
        rem = remediation.build_remediation(res, x, "TEST1234", BUILD_DAY)
        ids = {d["id"] for d in rem["documents"]}
        self.assertEqual(ids, {"affidavit", "npci_letter"})
        for d in rem["documents"]:
            pdf = base64.b64decode(d["pdf_b64"])
            self.assertTrue(pdf.startswith(b"%PDF-"))
            self.assertGreater(len(pdf), 1500)
        self.assertTrue(rem["checklist_en"])
        # voice script must be PII-free
        script = " ".join(rem["voice_script_en"])
        for pii in ("KARTHIK", "RAJENDRAN", "4829", "2291"):
            self.assertNotIn(pii, script.upper())

    def test_pdf_content_prefilled(self):
        x = extracted_for("bundle_1_fail", BUILD_DAY)
        res = run("bundle_1_fail")
        pdf = remediation.build_affidavit(x, res["diff"], "T", BUILD_DAY)
        try:
            from pypdf import PdfReader  # optional
            text = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
            self.assertIn("R. KARTHIK", text)
            self.assertIn("XXXX XXXX 4829", text)
        except ImportError:
            self.assertTrue(pdf.startswith(b"%PDF"))

    def test_no_documents_for_clean_dossier(self):
        x = extracted_for("bundle_3_pass", BUILD_DAY)
        rem = remediation.build_remediation(run("bundle_3_pass"), x, "T", BUILD_DAY)
        self.assertEqual(rem["documents"], [])

    def test_voice_polly_and_fallback(self):
        class T:
            def translate_text(self, **kw):
                return {"TranslatedText": "[hi] " + kw["Text"]}

        class P:
            def synthesize_speech(self, **kw):
                assert kw["VoiceId"] == "Kajal" and kw["Engine"] == "neural"
                return {"AudioStream": io.BytesIO(b"ID3fake-mp3")}

        class Boom:
            def synthesize_speech(self, **kw):
                raise RuntimeError("ThrottlingException")

        st = {"RULE_01_UIDAI_ANCHOR_NAME_DRIFT": FAIL}
        hi = remediation.synthesize_guidance("hi", st, translate=T(), polly=P())
        self.assertEqual(hi["audio_engine"], "amazon-polly-neural")
        self.assertTrue(hi["audio_b64"])
        thr = remediation.synthesize_guidance("hi", st, translate=T(), polly=Boom())
        self.assertIsNone(thr["audio_b64"])
        self.assertEqual(thr["audio_engine"], "browser-speechSynthesis")
        ta = remediation.synthesize_guidance("ta", st, translate=T(), polly=P())
        self.assertIsNone(ta["audio_b64"])
        self.assertTrue(ta["text"].startswith("[hi]"))  # translated text still returned for browser TTS


# --------------------------------------------------------------------------- #
# End-to-end through lambda_handler with a stubbed Bedrock runtime client
# --------------------------------------------------------------------------- #
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


class FakeBedrock:
    """Mimics bedrock-runtime.converse(): returns the fixture JSON for the requested document type."""

    def __init__(self, bundle):
        self.bundle, self.calls = bundle, []

    def converse(self, **kw):
        prompt = kw["messages"][0]["content"][1]["text"]
        doc = next(d for d, p in __import__("extractor")._PROMPTS.items() if p == prompt)
        self.calls.append((kw["modelId"], doc, kw["inferenceConfig"]["temperature"]))
        raw = {k: v for k, v in FIXTURES[self.bundle][doc].items()}
        return {"output": {"message": {"content": [{"text": "```json\n" + json.dumps(raw) + "\n```"}]}},
                "usage": {"inputTokens": 1800, "outputTokens": 120}, "metrics": {"latencyMs": 900}}


def event(path, body=None, method="POST"):
    return {"rawPath": path, "requestContext": {"http": {"method": method}, "stage": "$default"},
            "body": json.dumps(body) if body is not None else None, "isBase64Encoded": False}


def audit_body(bundle, redacted=True):
    b64 = base64.b64encode(JPEG).decode()
    docs = {d: {"image_b64": b64, "mime": "image/jpeg",
                "original_bytes": files_for(bundle)[d]["original_bytes"]} for d in DOCS}
    docs["aadhaar"]["redaction_applied"] = redacted
    return {"scheme_id": FIXTURES[bundle]["_meta"]["scheme_id"], "source": "preset", "documents": docs}


class Ctx:
    aws_request_id = "1b2c3d4e-0000-4000-8000-000000000000"


class TestHandler(unittest.TestCase):
    def setUp(self):
        lambda_function._today_ist = lambda: BUILD_DAY

    def _with(self, bundle):
        fake = FakeBedrock(bundle)
        lambda_function._extractor = BedrockExtractor(client=fake)
        return fake

    def test_audit_all_presets(self):
        for bundle, b in FIXTURES.items():
            with self.subTest(bundle=bundle):
                fake = self._with(bundle)
                resp = lambda_function.lambda_handler(event("/audit", audit_body(bundle)), Ctx())
                self.assertEqual(resp["statusCode"], 200, resp["body"][:300])
                out = json.loads(resp["body"])
                self.assertEqual(out["score"], b["_meta"]["expected_score"])
                self.assertEqual(out["extraction_mode"], "bedrock-nova-lite")
                self.assertEqual(len(fake.calls), 4)
                self.assertTrue(all(t == 0.0 for _, _, t in fake.calls))
                self.assertIn("lambda_ms", out["timings"])
                self.assertEqual(out["privacy"]["pii_bytes_stored"], 0)

    def test_rejects_unmasked_aadhaar(self):
        self._with("bundle_1_fail")
        resp = lambda_function.lambda_handler(event("/audit", audit_body("bundle_1_fail", redacted=False)), Ctx())
        self.assertEqual(resp["statusCode"], 422)

    def test_rejects_non_image(self):
        self._with("bundle_1_fail")
        body = audit_body("bundle_1_fail")
        body["documents"]["marksheet_10th"]["image_b64"] = base64.b64encode(b"%PDF-1.4 ...").decode()
        self.assertEqual(lambda_function.lambda_handler(event("/audit", body), Ctx())["statusCode"], 400)

    def test_unknown_scheme_and_route(self):
        body = audit_body("bundle_1_fail")
        body["scheme_id"] = "NOPE"
        self.assertEqual(lambda_function.lambda_handler(event("/audit", body), Ctx())["statusCode"], 400)
        self.assertEqual(lambda_function.lambda_handler(event("/nope", {}), Ctx())["statusCode"], 404)

    def test_health_schemes_options(self):
        self._with("bundle_1_fail")
        self.assertEqual(lambda_function.lambda_handler(event("/health", method="GET"), Ctx())["statusCode"], 200)
        s = json.loads(lambda_function.lambda_handler(event("/schemes", method="GET"), Ctx())["body"])
        self.assertIn("PM_USP_CSSS", [x["id"] for x in s["schemes"]])
        self.assertEqual(lambda_function.lambda_handler(event("/audit", method="OPTIONS"), Ctx())["statusCode"], 204)

    def test_partial_bedrock_failure_still_compiles(self):
        fake = self._with("bundle_3_pass")
        orig = fake.converse

        def flaky(**kw):
            if "front page of an Indian bank passbook" in kw["messages"][0]["content"][1]["text"]:
                raise RuntimeError("boom")
            return orig(**kw)
        fake.converse = flaky
        out = json.loads(lambda_function.lambda_handler(event("/audit", audit_body("bundle_3_pass")), Ctx())["body"])
        self.assertIn("bank_passbook", out["extraction_errors"])
        self.assertEqual(status(out, "RULE_03"), WARN)


if __name__ == "__main__":
    unittest.main(verbosity=2)
