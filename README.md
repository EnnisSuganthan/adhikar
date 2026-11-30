# PRAMAAN — NSP & PFMS Pre-Flight Shield

A deterministic document-readiness compiler for Indian scholarship portals. PRAMAAN anchors every document to Aadhaar, extracts fields with Amazon Bedrock Nova Lite, decides with 6 pure-Python rules, and generates the fixes: an affidavit PDF, an NPCI seeding letter, NSP-ready under-200 KB files, and Hindi/Tamil voice guidance.

- [`IDEA_BRIEF.md`](IDEA_BRIEF.md): the problem, the solution, impact and novelty
- [`BUILD_SUMMARY.md`](BUILD_SUMMARY.md): architecture, verification, privacy and cost

## Deploy (2 steps)

1. Deploy the backend from **AWS CloudShell** (already signed in, region `ap-south-1`; no local keys needed). After cloning or uploading this repo there:

   ```bash
   python3 -m pip install --user pillow && python3 deploy_backend.py --smoke
   ```

   Full CloudShell steps are in `BUILD_SUMMARY.md` §7.

2. In the Amplify Console, connect this GitHub repo and branch and set the environment variable `VITE_API_URL=<url printed in step 1>`. Then deploy.

## Develop

Install dependencies:

```bash
npm install
```

Run the backend tests:

```bash
cd backend && python3 -m pytest -q tests
```

Start the real handler locally against real AWS (only if you have local AWS credentials):

```bash
python3 backend/local_server.py
```

Or start it offline, presets only. The UI labels this as LOCAL FIXTURE MODE:

```bash
PRAMAAN_EXTRACTOR=fixture PRAMAAN_DISABLE_DDB=1 python3 backend/local_server.py
```

Start the frontend against the local server:

```bash
VITE_API_URL=http://localhost:8787 npm run dev
```

Regenerate the synthetic sample dossiers:

```bash
python3 scripts/generate_samples.py
```

All sample documents are synthetic, watermarked, and depict fictitious people, boards and banks.
