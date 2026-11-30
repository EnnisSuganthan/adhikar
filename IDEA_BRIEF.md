# PRAMAAN — Idea Brief

**Pre-Flight Document & PFMS Readiness Compiler for Indian Scholarship Portals**
Techfest IIT Bombay 2026-27 · Campus to Cloud Hackathon (sponsored by AWS)

---

## 1. The problem: rejected for a typo, after the deadline

Every year crores of students apply for scholarships on the **National Scholarship Portal (NSP)** and state portals. Many lose the money because their papers don't line up with each other, not because they are ineligible:

| Failure point | What actually happens |
|---|---|
| **Name drift** | Aadhaar says `KARTHIK RAJ`, the 10th marksheet says `R. KARTHIK` (the usual Tamil Nadu initial-first style). NSP One-Time Registration (OTR) pulls identity from UIDAI e-KYC and **locks it for good**. The mismatch is caught weeks later at institute (L1) or state (L2) verification. |
| **Expired certificate** | The income certificate is for FY 2025-26, but the portal needs FY 2026-27. Getting a fresh one from e-District takes 7–15 days, and the deadline has usually passed by then. |
| **PFMS payout bounce** | The application is approved, but the money never arrives. The account is a **minor** or **PMJDY small** account, is dormant, or **is not seeded in the NPCI Aadhaar Payment Bridge mapper**. Most families don't know that bank-side Aadhaar KYC is **not** NPCI DBT seeding. |
| **200 KB upload wall** | A phone photo is 3 MB. NSP refuses anything over 200 KB, so students pay cyber-cafés to compress files. |
| **Turning-18 trap** | A student who registered as a minor through a guardian must redo OTR with their own adult Aadhaar and biometric e-KYC. |
| **Duplicate schemes** | Applying to two overlapping Central/State schemes gets the student debarred. |

Students find out only **after** they can no longer fix anything. College Nodal Officers (INOs) verify hundreds of these by hand.

## 2. The solution: a compiler for paperwork

PRAMAAN works like a compiler's pre-flight check, run **before** the student locks OTR or the INO locks L1 verification.

1. **Aadhaar is the root node.** NSP OTR takes identity from UIDAI e-KYC, so PRAMAAN compiles every other document against the Aadhaar.
2. **The LLM reads; Python decides.** Amazon Bedrock **Nova Lite** only copies fields into strict JSON. **Six deterministic Python rules** produce every pass/fail, so the same input always gives the same score and no verdict is hallucinated.
3. **It produces fixes, not just warnings.**
   - A **pre-filled "One-and-Same Person" affidavit PDF** with the exact conflicting names, roll number and certificate number.
   - A **pre-filled NPCI Aadhaar DBT mapper seeding consent letter** for the bank branch, including a minor-to-major conversion request when needed.
   - **Under-190 KB NSP-ready copies** of every document, made in the browser in one click.
   - **Hindi and Tamil voice guidance** (Amazon Translate + Amazon Polly) for first-generation applicants.

### The six rules

| Rule | Checks | Penalty |
|---|---|---|
| `RULE_01_UIDAI_ANCHOR_NAME_DRIFT` | Student and father name on every document vs Aadhaar: initial/expanded form, spelling, word order, missing words | −28 fail / −14 warn |
| `RULE_02_DOB_AND_TURNING_18_OTR_LOCK` | Exact DOB match between Aadhaar and 10th marksheet, plus the turning-18 window (18.0–19.0 years) | −20 |
| `RULE_03_PFMS_AND_NPCI_MAPPER_AUDIT` | Account must be the student's own; no minor/PMJDY account past its limits; NPCI mapper seeding; IFSC format; dormancy | −30 fail / −12 warn |
| `RULE_04_CERT_FY_2026_27_AND_CEILING` | Certificate is for FY 2026-27, has an issuing authority, and income is under the scheme ceiling (₹4.5 L PM-USP, ₹2.5 L Post-Matric) | −22 |
| `RULE_05_NSP_200KB_AND_LEGIBILITY_GATE` | Original file over 200 KB, legibility below 0.70, or the wrong document in a slot | −10 |
| `RULE_06_MUTUALLY_EXCLUSIVE_SCHEME_GUARD` | Selected scheme pairs that trigger duplicate-drawal debarment | −15 |

Scheme rules are **versioned in DynamoDB**, so a revised income ceiling can be published without a code deploy.

## 3. Privacy is built into the design

- **Aadhaar is masked in the browser.** An HTML5 Canvas step blacks out digits 1–8 (`XXXX XXXX 4829`) **before any byte leaves the device**, and shows the student the masked image. The Lambda **rejects** (HTTP 422) any Aadhaar image that was not masked.
- **Nothing touches disk.** Images exist only as Lambda RAM buffers and are cleared right after extraction. No S3. Logs carry no request bodies.
- **Telemetry holds no personal data.** DynamoDB stores only atomic `ADD` counters: audits run, defects caught, rejections prevented, ₹ value protected. **0 bytes of personal data are stored.**
- **Defence in depth.** Any 12-digit Aadhaar-like string in the model output is re-masked on the server. Voice scripts are built server-side from rule IDs only, so no name is ever sent to Translate or Polly.

## 4. Who it serves (Bharat impact)

- **Students**, especially first-generation applicants from rural and Tier-3 areas, who get vernacular, step-by-step fixes on any phone with no login.
- **Institute Nodal Officers** use **Batch Triage** to screen dossiers before the L1 lock and return defective ones in minutes instead of weeks.
- **The system as a whole** gets fewer L1/L2 rejections and fewer PFMS bounce-and-retry cycles, so **money reaches students on time**.

## 5. Why this is new

- It is **cross-document compilation anchored on Aadhaar**, not single-document OCR.
- **The LLM extracts and deterministic rules decide.** Results are auditable, explainable and reproducible, which matters for public-sector use.
- It encodes the **NPCI mapper vs bank KYC** distinction and the **turning-18 OTR** step, things students usually learn only after their money is stuck.
- It is a **zero-trust frontend**: personal data is masked on the device before the cloud ever sees it.

## 6. Built on AWS (Free Plan, ap-south-1)

AWS Amplify (React/Vite) → Amazon API Gateway (HTTP API) → AWS Lambda (Python 3.12) → Amazon Bedrock Nova Lite `amazon.nova-lite-v1:0` (Converse API, temperature 0) · Amazon DynamoDB · Amazon Translate · Amazon Polly.
It uses **no Textract, Transcribe or Comprehend**, staying within the Free Plan's allowed services.

## 7. Roadmap

DigiLocker pull (issuer-signed documents, no photos at all) · automatic Aadhaar QR masking · WhatsApp bot · state-portal rule packs (TN, MP, Bihar, Kerala) · INO CSV bulk upload · an officer view in DynamoDB showing which rules fail most.
