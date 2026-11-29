"""
PRAMAAN — API Gateway (HTTP API, payload v2) -> Lambda orchestrator.

Routes
  GET  /health      liveness + region + model
  GET  /schemes     active scheme rulebook (for the UI selector)
  GET  /telemetry   zero-PII aggregate impact counters
  POST /audit       compile a 4-document dossier
  POST /voice       Hindi/Tamil corrective guidance (Translate + Polly)

Privacy: request bodies are never logged. Images are decoded into RAM, sent
to Bedrock, and dropped when the handler returns. Logs carry only request id,
timings and rule statuses.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import time
import uuid
from datetime import date, datetime, timedelta, timezone

import remediation
import telemetry
from extractor import DOC_TYPES, BedrockExtractor, FixtureExtractor
from rule_engine import compile_dossier

ENGINE_VERSION = "pramaan-1.0.0"
REGION = os.environ.get("AWS_REGION", "ap-south-1")
IST = timezone(timedelta(hours=5, minutes=30))
MAX_IMAGE_BYTES = 1_200_000          # per normalised image (browser targets < 700 KB)
MAX_BODY_BYTES = 5_800_000           # stay under Lambda's 6 MB synchronous payload limit

_extractor = None


def _get_extractor():
    global _extractor
    if _extractor is None:
        if os.environ.get("PRAMAAN_EXTRACTOR") == "fixture":
            from tests.fixtures import FIXTURES  # local dev only; not packaged in the Lambda zip
            _extractor = FixtureExtractor(FIXTURES)
        else:
            _extractor = BedrockExtractor()
    return _extractor


def _today_ist() -> date:
    return datetime.now(IST).date()


def _resp(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/json",
            "access-control-allow-origin": os.environ.get("ALLOW_ORIGIN", "*"),
            "access-control-allow-headers": "content-type",
            "access-control-allow-methods": "GET,POST,OPTIONS",
            "cache-control": "no-store",
        },
        "body": json.dumps(body, separators=(",", ":"), default=str),
    }


def _log(**kw) -> None:
    print(json.dumps({"svc": "pramaan", **kw}, default=str))


def _body(event) -> dict:
    raw = event.get("body") or ""
    if len(raw) > MAX_BODY_BYTES:
        raise ValueError("payload too large — the browser should normalise images below 700 KB each")
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw or "{}")


def _sniff(img: bytes) -> str | None:
    if img[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if img[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if img[:4] == b"RIFF" and img[8:12] == b"WEBP":
        return "webp"
    return None


# --------------------------------------------------------------------------- #
def handle_audit(body: dict, request_id: str) -> tuple[int, dict]:
    t0 = time.perf_counter()
    ruleset, rules_source = telemetry.load_ruleset()
    scheme_id = body.get("scheme_id")
    if scheme_id not in ruleset["schemes"]:
        return 400, {"error": "unknown scheme_id", "allowed": list(ruleset["schemes"])}
    docs = body.get("documents") or {}
    if "aadhaar" not in docs:
        return 400, {"error": "Aadhaar (root anchor) is required"}
    if not docs["aadhaar"].get("redaction_applied"):
        # Zero-trust: refuse an Aadhaar image that was not masked in the browser.
        return 422, {"error": "Aadhaar image must be masked client-side (first 8 digits) before upload"}

    images, files = {}, {}
    for doc in DOC_TYPES:
        d = docs.get(doc)
        if not d:
            continue
        try:
            img = base64.b64decode(d.get("image_b64") or "", validate=True)
        except (binascii.Error, ValueError):
            return 400, {"error": f"{doc}: image_b64 is not valid base64"}
        fmt = _sniff(img)
        if not fmt:
            return 400, {"error": f"{doc}: only JPEG/PNG/WebP images are accepted (PDFs are rasterised in-browser)"}
        if len(img) > MAX_IMAGE_BYTES:
            return 413, {"error": f"{doc}: normalised image is {len(img)} bytes; limit {MAX_IMAGE_BYTES}"}
        images[doc] = (img, fmt)
        files[doc] = {"original_bytes": d.get("original_bytes"), "normalized_bytes": len(img), "format": fmt}
    t_decode = time.perf_counter()

    today = _today_ist()
    ex = _get_extractor()
    if isinstance(ex, FixtureExtractor):
        extracted, ex_meta = ex.extract_all(images, today, hint=body.get("dossier_hint"))
    else:
        extracted, ex_meta = ex.extract_all(images, today)
    images.clear()  # drop raw bytes as soon as extraction is done
    t_extract = time.perf_counter()
    if "aadhaar" not in extracted:
        return 502, {"error": "Bedrock could not read the Aadhaar anchor", "extraction_errors": ex_meta["errors"],
                     "request_id": request_id}

    result = compile_dossier(extracted, scheme_id, body.get("also_applying"), files, today, ruleset)
    t_rules = time.perf_counter()
    ref = request_id[:8].upper()
    rem = remediation.build_remediation(result, extracted, ref, today)
    t_pdf = time.perf_counter()
    tel = telemetry.record_audit(result, "preset" if body.get("source") == "preset" else "custom")
    t_end = time.perf_counter()

    per_doc = ex_meta["per_doc"]
    timings = {
        "lambda_ms": round((t_end - t0) * 1000),
        "decode_ms": round((t_decode - t0) * 1000),
        "bedrock_wall_ms": round((t_extract - t_decode) * 1000),
        "bedrock_per_doc_ms": {d: m.get("wall_ms") for d, m in per_doc.items()},
        "bedrock_model_latency_ms": {d: m.get("bedrock_latency_ms") for d, m in per_doc.items()},
        "rules_ms": round((t_rules - t_extract) * 1000, 2),
        "pdf_ms": round((t_pdf - t_rules) * 1000),
        "dynamodb_ms": round((t_end - t_pdf) * 1000),
    }
    tokens = {d: {"in": m.get("input_tokens"), "out": m.get("output_tokens")} for d, m in per_doc.items()}
    _log(event="audit", request_id=request_id, scheme=scheme_id, score=result["score"],
         verdict=result["verdict"]["code"], rules={r["id"][:7]: r["status"] for r in result["rules"]},
         timings=timings, extraction_errors=list(ex_meta["errors"]))
    return 200, {
        "request_id": request_id,
        "engine_version": ENGINE_VERSION,
        "region": REGION,
        "extraction_mode": ex.name,
        "model_id": ex_meta["model_id"],
        "rules_source": rules_source,
        "tokens": tokens,
        "extraction_errors": ex_meta["errors"],
        "files": files,
        "extracted": extracted,
        **result,
        "remediation": rem,
        "timings": timings,
        "telemetry": tel,
        "privacy": {"images_persisted": False, "pii_logged": False, "pii_bytes_stored": 0,
                    "aadhaar_masked_client_side": True},
    }


def handle_voice(body: dict) -> tuple[int, dict]:
    lang = body.get("lang")
    status = body.get("rule_status") or {}
    if not isinstance(status, dict):
        return 400, {"error": "rule_status must be an object {rule_id: status}"}
    t0 = time.perf_counter()
    try:
        out = remediation.synthesize_guidance(lang, status)
    except ValueError as e:
        return 400, {"error": str(e)}
    out["lambda_ms"] = round((time.perf_counter() - t0) * 1000)
    return 200, out


def lambda_handler(event, context):
    request_id = getattr(context, "aws_request_id", None) or str(uuid.uuid4())
    http = (event.get("requestContext") or {}).get("http") or {}
    method = http.get("method", event.get("httpMethod", "GET")).upper()
    path = (event.get("rawPath") or event.get("path") or "/").rstrip("/") or "/"
    stage = (event.get("requestContext") or {}).get("stage")
    if stage and stage != "$default" and path.startswith(f"/{stage}"):
        path = path[len(stage) + 1:] or "/"

    if method == "OPTIONS":
        return _resp(204, {})
    try:
        if method == "GET" and path in ("/", "/health"):
            return _resp(200, {"ok": True, "service": "pramaan", "engine_version": ENGINE_VERSION,
                               "region": REGION, "model_candidates": [_get_extractor().model_id],
                               "time_ist": datetime.now(IST).isoformat(timespec="seconds")})
        if method == "GET" and path == "/schemes":
            rs, src = telemetry.load_ruleset()
            return _resp(200, {"ruleset_version": rs["version"], "source": src, "current_fy": rs["current_fy"],
                               "schemes": list(rs["schemes"].values()),
                               "conflicts": rs["exclusivity_conflicts"]})
        if method == "GET" and path == "/telemetry":
            return _resp(200, {"telemetry": telemetry.read()})
        if method == "POST" and path == "/audit":
            code, out = handle_audit(_body(event), request_id)
            return _resp(code, out)
        if method == "POST" and path == "/voice":
            code, out = handle_voice(_body(event))
            return _resp(code, out)
        return _resp(404, {"error": f"no route {method} {path}"})
    except ValueError as e:
        return _resp(400, {"error": str(e), "request_id": request_id})
    except Exception as e:  # noqa: BLE001
        _log(event="error", request_id=request_id, path=path, error=type(e).__name__)  # message omitted: may echo PII
        return _resp(500, {"error": "internal error", "type": type(e).__name__, "request_id": request_id})
