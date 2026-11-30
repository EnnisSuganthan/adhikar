# PRAMAAN — Build Summary

Techfest IIT Bombay 2026-27 · Campus to Cloud (AWS) · Round 1 submission

## 1. Architecture

```
 ┌──────────────────────────── Citizen's browser (AWS Amplify Hosting) ─────────────────────────────┐
 │  React + Vite + TypeScript + Tailwind ("Civic-Cloud" light UI)                                    │
 │                                                                                                   │
 │  JPG/PNG/WebP/PDF ─▶ decode (pdf.js p.1, EXIF-aware) ─▶ ■ Aadhaar mask: digits 1-8 → XXXX XXXX ─▶ │
 │      normalise ≤1400px · JPEG q0.82 · <700 KB ──┬──▶ masked JPEG (only thing that leaves device)  │
 │                                                 └──▶ NSP-ready <190 KB download (stays local)     │
 └───────────────────────────────────────────────┬───────────────────────────────────────────────────┘
                                                 │ HTTPS POST /audit  (~0.8 MB JSON, performance.now())
                                                 ▼
                         ┌─────────────── Amazon API Gateway (HTTP API, CORS) ───────────────┐
                         │  GET /health  GET /schemes  GET /telemetry  POST /audit  POST /voice │
                         └───────────────────────────────┬────────────────────────────────────┘
                                                         ▼
 ┌──────────────────────────── AWS Lambda  pramaan-api  (Python 3.12, 1024 MB, RAM-only) ─────────────────────────┐
 │ lambda_function.py  validate · reject unmasked Aadhaar (422) · magic-byte sniff · 6 MB guard                  │
 │        │                                                                                                      │
 │        ├──▶ extractor.py ── ThreadPool ×4 ──▶ Amazon Bedrock  Nova Lite (Converse, temperature 0)            │
 │        │        strict-JSON transcription only ◀──┘  → deterministic normalisers (dates, FY, ₹, account type, │
 │        │        months-since-txn, parent-only flag, Aadhaar re-mask)                                          │
 │        ├──▶ rule_engine.py   RULE_01 … RULE_06 + advisories → score 0-100 + verdict   (pure Python, ~1 ms)    │
 │        ├──▶ remediation.py   fpdf2 → Affidavit PDF + NPCI seeding letter PDF (in-memory, base64)             │
 │        └──▶ telemetry.py ──▶ Amazon DynamoDB  PramaanData                                                    │
 │                                 pk=RULESET  sk=ACTIVE    versioned scheme rulebook (read, cached 5 min)       │
 │                                 pk=TELEMETRY sk=GLOBAL   atomic ADD counters only (zero PII)                  │
 │ POST /voice ─▶ PII-free script from rule IDs ─▶ Amazon Translate (hi / ta) ─▶ Amazon Polly neural MP3 (hi)    │
 │                                               └─ Tamil / throttled → browser speechSynthesis fallback          │
 └───────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

## 2. What's in the repository

| Path | Purpose |
|---|---|
| `backend/lambda_function.py` | HTTP API v2 router, validation, timings, privacy guards |
| `backend/extractor.py` | Bedrock Nova Lite Converse extraction (4 parallel calls), model ID `amazon.nova-lite-v1:0` with APAC-profile fallback, deterministic normalisers |
| `backend/rule_engine.py` | Name matcher (initial / spelling / reorder / truncation), the 6 rules, advisories, verdict |
| `backend/remediation.py` | Affidavit and NPCI letter PDFs (fpdf2), checklist, PII-free voice script, Translate + Polly |
| `backend/telemetry.py` | DynamoDB ruleset loader and zero-PII atomic counters |
| `backend/schemes.py` | Built-in default ruleset `2026.11-r3` (seeded into DynamoDB) |
| `backend/tests/` | 29 unit/integration tests + ground-truth fixtures |
| `backend/local_server.py` | Local harness that calls the real `lambda_handler` |
| `deploy_backend.py` | One-shot idempotent boto3 deployer for AWS CloudShell + live Bedrock smoke test |
| `template.yaml` | SAM alternative (same resources) |
| `amplify.yml` | Amplify build spec + security headers |
| `src/` | React app: input vault, Canvas PII masker, compiler output, INO batch triage |
| `scripts/generate_samples.py` | Generates the watermarked synthetic sample dossiers from the test fixtures |
| `public/samples/` | 4 synthetic bundles + `manifest.json` (Aadhaar mask coordinates, expected scores) |

## 3. Judge sandbox dossiers

Each preset fetches the real sample JPEGs, runs them through the **same Canvas masker** as user uploads, and makes a **real** `POST /audit` to the live stack. The UI never fakes a result. When the backend is unreachable it shows an error, not a score.

| Dossier | Scheme | Triggers | Score | Verdict |
|---|---|---|---|---|
| **A** Karthik Raj | PM-USP CSSS | `KARTHIK RAJ` vs `R. KARTHIK` (RULE_01 fail), minor savings + NPCI **not seeded** (RULE_03 fail), pre-dormancy and income-ceiling advisories | **38** | BLOCKED — DO NOT LOCK OTR |
| **B** Meena Kumari | Post-Matric SC/ST/OBC | FY **2025-26** certificate (RULE_04 fail), **345 KB** passbook over 200 KB (RULE_05), father `R. PRASAD` (RULE_01 warn) | **54** | CAUTION |
| **C** Anjali Verma | AICTE Pragati/Saksham | All 6 rules pass (one pre-dormancy advisory, −2) | **98** | VERIFIED READY |
| **D** Fathima Beevi *(INO batch)* | PM-USP CSSS | Turning-18 OTR alert (RULE_02), 14-month dormant account (RULE_03 warn) | **68** | CAUTION |

Scores are tested as stable on both **29 Nov 2026** and **Demo Day, 17 Dec 2026** (the date-based rules have margin built in).

## 4. Verification results

```
$ cd backend && python3 -m pytest -q tests
29 passed, 12 subtests passed

$ npm run build
✓ tsc -b (strict) · vite build — 0 errors
```

The tests cover:
- the name matcher;
- date, FY, ₹ and Aadhaar-scrub normalisers;
- all 4 preset scores on both dates;
- parent-only account routing (no double penalty);
- DOB mismatch, income-ceiling breach, scheme conflict, and missing documents (degrade to WARN, never PASS);
- determinism;
- that both PDFs are valid and pre-filled (checked with pypdf text extraction);
- that the voice script contains no personal data;
- the Polly path, the throttle fallback and the Tamil fallback;
- the full `lambda_handler` path with a stubbed Bedrock client: all presets, the 422 for an unmasked Aadhaar, the non-image 400, unknown routes, and a partial Bedrock failure.

The browser E2E (Playwright, local harness) loaded A/B/C → 38/54/98 and the INO batch screened 4/4. Both PDFs downloaded, and the browser console showed 0 errors.

## 5. Privacy analysis

| Data | Where it goes | Retained |
|---|---|---|
| Full Aadhaar number | Never leaves the device (Canvas mask). Lambda rejects unmasked uploads. | Never |
| Document images | Browser → Lambda RAM → Bedrock (in-region inference) | Not persisted. Buffer cleared after extraction. No S3. |
| Extracted names/fields | Returned to the requesting browser only | Not stored. Not logged. |
| Voice text | Built from rule IDs only (no names/numbers) → Translate/Polly | None |
| CloudWatch logs | request id, timings, rule statuses, exception *type* | No bodies, no fields |
| DynamoDB | Aggregate integer counters + ruleset | **0 bytes PII** |

Amazon Bedrock does not store or use prompts or images to train models.

## 6. Cost analysis (AWS Free Plan, $200 credits)

These are estimates. Check the AWS pricing pages for ap-south-1 before relying on them.

| Service | Per audit (4 docs) | 10,000 audits |
|---|---|---|
| Bedrock Nova Lite | ~4 × (≈1.5–2 K input + ≈150 output tokens) ≈ **$0.0006–0.001** | ≈ $6–10 |
| Lambda (1024 MB × ~4 s) | ~4 GB-s | Mostly within the monthly free compute allowance |
| API Gateway HTTP API | 1 request (~1 MB) | ≈ $0.01 |
| DynamoDB on-demand | 1 read + 1 write | < $0.05 |
| Translate + Polly | Only when "Listen" is clicked (~400 characters) | Pennies |
| Amplify Hosting | Static SPA | Negligible |

That works out to **under ₹0.10 per student audit**. The $200 credit covers the hackathon and Demo Day many times over. There are no idle costs: everything is serverless and on-demand, with no NAT, no VPC and no provisioned capacity.

## 7. Deployment (2 steps, no local AWS keys)

The backend is deployed from **AWS CloudShell**, which is already signed in to your AWS account. No access keys are stored on any laptop or in this repository.

**Step 1: backend, in AWS CloudShell** (region selector set to **Asia Pacific (Mumbai) ap-south-1**)

Get the code into CloudShell. Either clone it (for a private repo, use a GitHub personal access token as the password):
```bash
git clone -b claude/friendly-bohr-tfn4nl https://github.com/EnnisSuganthan/adhikar.git && cd adhikar
```
Or download the repo ZIP from GitHub, then use CloudShell *Actions → Upload file* and run:
```bash
unzip adhikar-*.zip && cd adhikar-*
```
Deploy and run the live smoke test:
```bash
python3 -m pip install --user pillow
```
```bash
python3 deploy_backend.py --smoke
```
This creates or updates DynamoDB, the IAM role, Lambda and the HTTP API, and prints `VITE_API_URL=https://….execute-api.ap-south-1.amazonaws.com`. It then masks the sample Aadhaar cards exactly as the browser does, runs dossiers A/B/C through live Bedrock, and prints each score next to the expected 38/54/98. The script runs on CloudShell's Python 3.9, uses only boto3 (pre-installed there), and fetches the Lambda's Linux wheels with pip.

**Step 2: frontend, in the AWS Amplify Console.** Go to *Create app* → GitHub → `EnnisSuganthan/adhikar` → this branch; it auto-detects `amplify.yml`. Under Environment variables, add `VITE_API_URL` with the URL from step 1, then *Save and deploy*. Any later `git push` redeploys.

You can also point a deployed frontend at any backend at runtime with `https://<amplify-url>/?api=<api-url>`.

## 8. Known limits

- **Not yet deployed.** By design, the build environment has no AWS keys; deployment happens in CloudShell (step 1). The browser test above used the local harness in its *labelled* fixture mode. The first real Bedrock extraction is the CloudShell `--smoke` run.
- **Nova Lite model ID.** The primary model is `amazon.nova-lite-v1:0`. If ap-south-1 rejects on-demand calls to the base ID, the extractor retries with the APAC cross-region inference profile `apac.amazon.nova-lite-v1:0` (the IAM policy allows both) and remembers whichever works. Override with the `BEDROCK_MODEL_ID` Lambda env var.
- **No Tamil voice in Polly.** Tamil guidance is translated by Amazon Translate and spoken by the browser's `speechSynthesis` (ta-IN). Hindi uses Polly neural (Kajal).
- **Mask placement for real cards.** Custom-upload Aadhaar masking uses the standard card-layout template plus a manual *Adjust mask* tool. Exact coordinates exist only for the synthetic samples.
- **Real-document accuracy is unmeasured.** Extraction has been exercised on the synthetic samples; accuracy on real scans and photos has not been measured yet. Rules are scheme-level simplifications of public guidelines, so verify against the current NSP FAQs.
