#!/usr/bin/env python3
"""
PRAMAAN one-shot backend deployer (AWS Free Plan, ap-south-1). Idempotent: re-run to update.

Creates / updates:
  * DynamoDB table  PramaanData (on-demand) + seeds the versioned ruleset
  * IAM role        pramaan-lambda-role (least privilege: logs, 1 table, Nova Lite, Translate, Polly)
  * Lambda          pramaan-api (Python 3.12, x86_64, 1024 MB, 29 s)
  * HTTP API        pramaan-http-api (CORS, $default stage, auto-deploy)

Usage:
  python3 deploy_backend.py                 # deploy everything, print the API URL
  python3 deploy_backend.py --smoke         # + run the 3 judge dossiers through live Bedrock
  python3 deploy_backend.py --smoke-only    # only the live smoke test against the deployed API
Requires: AWS credentials for ap-south-1, Python 3.10+, boto3, pip (and Pillow for --smoke).
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

import boto3
from botocore.exceptions import ClientError

ROOT = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(ROOT, "backend")
BUILD = os.path.join(ROOT, ".build")
REGION = os.environ.get("AWS_REGION", "ap-south-1")
TABLE = "PramaanData"
ROLE = "pramaan-lambda-role"
FN = "pramaan-api"
API = "pramaan-http-api"
MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "amazon.nova-lite-v1:0")
OUT_FILE = os.path.join(ROOT, "pramaan-api.json")

session = boto3.session.Session(region_name=REGION)
ddb, iam, lam, apigw, sts = (session.client(s) for s in ("dynamodb", "iam", "lambda", "apigatewayv2", "sts"))


def log(msg):
    print(f"\033[1;34m▸\033[0m {msg}", flush=True)


# --------------------------------------------------------------------------- #
def ensure_table():
    try:
        ddb.describe_table(TableName=TABLE)
        log(f"DynamoDB table {TABLE} exists")
    except ddb.exceptions.ResourceNotFoundException:
        log(f"Creating DynamoDB table {TABLE} (on-demand)")
        ddb.create_table(TableName=TABLE, BillingMode="PAY_PER_REQUEST",
                         AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                                               {"AttributeName": "sk", "AttributeType": "S"}],
                         KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"},
                                    {"AttributeName": "sk", "KeyType": "RANGE"}],
                         Tags=[{"Key": "project", "Value": "pramaan"}])
        ddb.get_waiter("table_exists").wait(TableName=TABLE)
    sys.path.insert(0, BACKEND)
    from schemes import default_ruleset
    rs = default_ruleset()
    ddb.put_item(TableName=TABLE, Item={"pk": {"S": "RULESET"}, "sk": {"S": "ACTIVE"},
                                        "version": {"S": rs["version"]}, "ruleset": {"S": json.dumps(rs)},
                                        "published_at": {"N": str(int(time.time()))}})
    ddb.put_item(TableName=TABLE, Item={"pk": {"S": "RULESET"}, "sk": {"S": f"V#{rs['version']}"},
                                        "ruleset": {"S": json.dumps(rs)}})
    log(f"Seeded ruleset {rs['version']} (RULESET/ACTIVE + immutable V# copy)")


def ensure_role(account: str) -> str:
    trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"},
                                                     "Action": "sts:AssumeRole"}]}
    try:
        arn = iam.get_role(RoleName=ROLE)["Role"]["Arn"]
        log(f"IAM role {ROLE} exists")
        fresh = False
    except iam.exceptions.NoSuchEntityException:
        log(f"Creating IAM role {ROLE}")
        arn = iam.create_role(RoleName=ROLE, AssumeRolePolicyDocument=json.dumps(trust),
                              Description="PRAMAAN Lambda least-privilege role")["Role"]["Arn"]
        fresh = True
    policy = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
         "Resource": f"arn:aws:logs:{REGION}:{account}:*"},
        {"Effect": "Allow", "Action": ["dynamodb:GetItem", "dynamodb:UpdateItem", "dynamodb:PutItem"],
         "Resource": f"arn:aws:dynamodb:{REGION}:{account}:table/{TABLE}"},
        {"Effect": "Allow", "Action": ["bedrock:InvokeModel", "bedrock:Converse"],
         "Resource": ["arn:aws:bedrock:*::foundation-model/amazon.nova-lite-v1:0",
                      f"arn:aws:bedrock:*:{account}:inference-profile/*nova-lite*"]},
        {"Effect": "Allow", "Action": ["translate:TranslateText", "polly:SynthesizeSpeech"], "Resource": "*"},
    ]}
    iam.put_role_policy(RoleName=ROLE, PolicyName="pramaan-inline", PolicyDocument=json.dumps(policy))
    if fresh:
        log("Waiting 12 s for IAM propagation")
        time.sleep(12)
    return arn


def build_zip() -> bytes:
    log("Building Lambda package (fpdf2 + manylinux wheels for Python 3.12 x86_64)")
    pkg = os.path.join(BUILD, "pkg")
    shutil.rmtree(BUILD, ignore_errors=True)
    os.makedirs(pkg)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "-r", os.path.join(BACKEND, "requirements.txt"),
                           "--target", pkg, "--platform", "manylinux2014_x86_64", "--implementation", "cp",
                           "--python-version", "3.12", "--only-binary=:all:", "--upgrade"])
    for f in os.listdir(BACKEND):
        if f.endswith(".py") and f != "local_server.py":
            shutil.copy(os.path.join(BACKEND, f), pkg)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for base, dirs, files in os.walk(pkg):
            dirs[:] = [d for d in dirs if d != "__pycache__" and not d.endswith(".dist-info")]
            for f in files:
                p = os.path.join(base, f)
                z.write(p, os.path.relpath(p, pkg))
    log(f"Package size {buf.tell() / 1e6:.1f} MB")
    return buf.getvalue()


def ensure_lambda(role_arn: str, code: bytes) -> str:
    env = {"Variables": {"TABLE_NAME": TABLE, "BEDROCK_MODEL_ID": MODEL_ID, "BEDROCK_REGION": REGION}}
    cfg = dict(Runtime="python3.12", Handler="lambda_function.lambda_handler", Role=role_arn, Timeout=29,
               MemorySize=1024, Environment=env)
    try:
        lam.get_function(FunctionName=FN)
        log(f"Updating Lambda {FN}")
        lam.update_function_code(FunctionName=FN, ZipFile=code)
        lam.get_waiter("function_updated_v2").wait(FunctionName=FN)
        lam.update_function_configuration(FunctionName=FN, **cfg)
    except lam.exceptions.ResourceNotFoundException:
        log(f"Creating Lambda {FN}")
        for attempt in range(8):
            try:
                lam.create_function(FunctionName=FN, Code={"ZipFile": code}, Architectures=["x86_64"],
                                    Description="PRAMAAN NSP/PFMS pre-flight compiler", **cfg)
                break
            except ClientError as e:  # role not yet assumable
                if e.response["Error"]["Code"] == "InvalidParameterValueException" and attempt < 7:
                    time.sleep(5)
                    continue
                raise
    lam.get_waiter("function_updated_v2").wait(FunctionName=FN)
    return lam.get_function(FunctionName=FN)["Configuration"]["FunctionArn"]


def ensure_api(fn_arn: str, account: str) -> str:
    cors = {"AllowOrigins": ["*"], "AllowMethods": ["GET", "POST", "OPTIONS"], "AllowHeaders": ["content-type"],
            "MaxAge": 3600}
    existing = [a for a in apigw.get_apis().get("Items", []) if a["Name"] == API]
    if existing:
        api = existing[0]
        apigw.update_api(ApiId=api["ApiId"], CorsConfiguration=cors)
        log(f"HTTP API {API} exists ({api['ApiId']})")
    else:
        log(f"Creating HTTP API {API}")
        api = apigw.create_api(Name=API, ProtocolType="HTTP", Target=fn_arn, CorsConfiguration=cors)
    api_id = api["ApiId"]
    try:
        lam.add_permission(FunctionName=FN, StatementId="apigw-invoke", Action="lambda:InvokeFunction",
                           Principal="apigateway.amazonaws.com",
                           SourceArn=f"arn:aws:execute-api:{REGION}:{account}:{api_id}/*")
    except lam.exceptions.ResourceConflictException:
        pass
    return f"https://{api_id}.execute-api.{REGION}.amazonaws.com"


# --------------------------------------------------------------------------- #
def smoke(url: str):
    """Live end-to-end check: PIL-mask the sample Aadhaar exactly like the browser, then POST /audit."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        sys.exit("Smoke test needs Pillow:  python3 -m pip install --user pillow   (then re-run with --smoke-only)")
    log(f"Smoke test against {url}")
    print("  /health ->", urllib.request.urlopen(url + "/health", timeout=15).read().decode()[:160])
    manifest = json.load(open(os.path.join(ROOT, "public", "samples", "manifest.json")))
    for b in manifest["bundles"][:3]:
        docs = {}
        for k, rel in b["files"].items():
            path = os.path.join(ROOT, "public", rel)
            raw = open(path, "rb").read()
            if k == "aadhaar":
                im = Image.open(path).convert("RGB")
                r = b["aadhaar_redaction"]
                W, H = im.size
                ImageDraw.Draw(im).rectangle([r["x"] * W, r["y"] * H, (r["x"] + r["w"]) * W, (r["y"] + r["h"]) * H], fill="black")
                out = io.BytesIO()
                im.save(out, "JPEG", quality=82)
                img = out.getvalue()
            else:
                img = raw
            docs[k] = {"image_b64": base64.b64encode(img).decode(), "original_bytes": len(raw),
                       "redaction_applied": k == "aadhaar"}
        body = json.dumps({"scheme_id": b["scheme_id"], "source": "preset", "documents": docs}).encode()
        req = urllib.request.Request(url + "/audit", data=body, headers={"content-type": "application/json"})
        t0 = time.perf_counter()
        try:
            res = json.loads(urllib.request.urlopen(req, timeout=60).read())
            ok = "✓" if res["score"] == b["expected_score"] else "≠"
            print(f"  {ok} {b['label']:<26} score {res['score']:>3} (expected {b['expected_score']})  "
                  f"{res['verdict']['code']:<12} rtt {int((time.perf_counter() - t0) * 1000)} ms  "
                  f"lambda {res['timings']['lambda_ms']} ms  model {res['model_id']}")
            if res["score"] != b["expected_score"]:
                print("    extracted:", json.dumps(res["extracted"])[:600])
        except urllib.error.HTTPError as e:
            print(f"  ✕ {b['label']}: HTTP {e.code} {e.read().decode()[:300]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--smoke-only", action="store_true")
    args = ap.parse_args()
    if args.smoke_only:
        smoke(json.load(open(OUT_FILE))["api_url"])
        return
    account = sts.get_caller_identity()["Account"]
    log(f"Account {account} · region {REGION} · model {MODEL_ID}")
    ensure_table()
    role = ensure_role(account)
    fn_arn = ensure_lambda(role, build_zip())
    url = ensure_api(fn_arn, account)
    json.dump({"api_url": url, "region": REGION, "function": FN, "table": TABLE}, open(OUT_FILE, "w"), indent=2)
    print(f"\n\033[1;32m✓ PRAMAAN API live:\033[0m {url}\n  Set Amplify env var  VITE_API_URL={url}\n")
    if args.smoke:
        time.sleep(3)
        smoke(url)


if __name__ == "__main__":
    main()
