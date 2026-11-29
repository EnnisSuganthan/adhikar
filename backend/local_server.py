#!/usr/bin/env python3
"""
Local HTTP harness that invokes the real lambda_handler (API Gateway v2 event shape).

    # Real Bedrock / Translate / Polly using your local AWS credentials:
    python3 backend/local_server.py
    # Offline UI development (labelled LOCAL FIXTURE MODE in the UI; presets only):
    PRAMAAN_EXTRACTOR=fixture PRAMAAN_DISABLE_DDB=1 python3 backend/local_server.py

Then: VITE_API_BASE_URL=http://localhost:8787 npm run dev
"""

import json
import os
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lambda_function  # noqa: E402


class Ctx:
    def __init__(self):
        self.aws_request_id = str(uuid.uuid4())


class H(BaseHTTPRequestHandler):
    def _run(self, method):
        n = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(n).decode() if n else None
        event = {"rawPath": self.path.split("?")[0], "body": body, "isBase64Encoded": False,
                 "requestContext": {"http": {"method": method}, "stage": "$default"}}
        out = lambda_function.lambda_handler(event, Ctx())
        self.send_response(out["statusCode"])
        for k, v in out["headers"].items():
            self.send_header(k, v)
        self.end_headers()
        if out["statusCode"] != 204:
            self.wfile.write(out["body"].encode())

    def do_GET(self):
        self._run("GET")

    def do_POST(self):
        self._run("POST")

    def do_OPTIONS(self):
        self._run("OPTIONS")

    def log_message(self, fmt, *args):  # no request bodies in logs
        sys.stderr.write("%s %s\n" % (self.command, self.path))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8787"))
    print(f"PRAMAAN local API on http://localhost:{port}  extractor={os.environ.get('PRAMAAN_EXTRACTOR', 'bedrock')}")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
