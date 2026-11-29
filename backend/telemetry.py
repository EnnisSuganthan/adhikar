"""
Zero-PII aggregate impact telemetry + versioned ruleset store (DynamoDB `PramaanData`).

Item layout (single table):
  pk=TELEMETRY  sk=GLOBAL   -> atomic ADD counters only (no names, no images, no ids)
  pk=RULESET    sk=ACTIVE   -> {"version": ..., "ruleset": <json>}  (published scheme rules)

Every write is an UpdateItem with ADD, so concurrent Lambdas never race.
If DynamoDB is unavailable, audits still complete; telemetry returns null.
"""

from __future__ import annotations

import json
import os
import time
from decimal import Decimal

from schemes import default_ruleset

TABLE_NAME = os.environ.get("TABLE_NAME", "PramaanData")
_table = None
_ruleset_cache: dict = {"at": 0.0, "value": None, "source": "built-in"}


def _tbl():
    global _table
    if _table is None:
        import boto3
        _table = boto3.resource("dynamodb").Table(TABLE_NAME)
    return _table


def _plain(v):
    if isinstance(v, Decimal):
        return int(v) if v == int(v) else float(v)
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def load_ruleset(ttl_s: int = 300) -> tuple[dict, str]:
    """Active ruleset from DynamoDB (cached per warm container) or the built-in default."""
    now = time.time()
    if _ruleset_cache["value"] and now - _ruleset_cache["at"] < ttl_s:
        return _ruleset_cache["value"], _ruleset_cache["source"]
    value, source = default_ruleset(), "built-in"
    if os.environ.get("PRAMAAN_DISABLE_DDB") != "1":
        try:
            item = _tbl().get_item(Key={"pk": "RULESET", "sk": "ACTIVE"}).get("Item")
            if item and item.get("ruleset"):
                value, source = json.loads(item["ruleset"]), f"dynamodb:{item.get('version')}"
        except Exception:  # noqa: BLE001
            source = "built-in (dynamodb unavailable)"
    _ruleset_cache.update(at=now, value=value, source=source)
    return value, source


def record_audit(result: dict, source: str) -> dict | None:
    """Atomically bump aggregate counters. Contains zero personal data."""
    if os.environ.get("PRAMAAN_DISABLE_DDB") == "1":
        return None
    defects = result["summary"]["fail"] + result["summary"]["warn"]
    blocking = result["summary"]["fail"] > 0
    adds = {
        "audits_run": 1,
        "defects_prevented": defects,
        "rejections_prevented": 1 if blocking else 0,
        "value_protected_inr": result["scheme"]["max_annual_payout_inr"] if blocking else 0,
        "ready_dossiers": 1 if result["verdict"]["code"] == "READY" else 0,
        f"audits_{'preset' if source == 'preset' else 'custom'}": 1,
    }
    for r in result["rules"]:
        if r["status"] != "PASS":
            adds[f"{r['id'][:7].lower()}_{r['status'].lower()}"] = 1
    expr = "ADD " + ", ".join(f"#{k} :{k}" for k in adds)
    try:
        resp = _tbl().update_item(
            Key={"pk": "TELEMETRY", "sk": "GLOBAL"},
            UpdateExpression=expr + " SET #u = :u",
            ExpressionAttributeNames={**{f"#{k}": k for k in adds}, "#u": "updated_at"},
            ExpressionAttributeValues={**{f":{k}": v for k, v in adds.items()}, ":u": int(time.time())},
            ReturnValues="ALL_NEW",
        )
        return shape(_plain(resp["Attributes"]))
    except Exception:  # noqa: BLE001
        return None


def read() -> dict | None:
    if os.environ.get("PRAMAAN_DISABLE_DDB") == "1":
        return None
    try:
        item = _tbl().get_item(Key={"pk": "TELEMETRY", "sk": "GLOBAL"}).get("Item") or {}
        return shape(_plain(item))
    except Exception:  # noqa: BLE001
        return None


def shape(item: dict) -> dict:
    keys = ("audits_run", "defects_prevented", "rejections_prevented", "value_protected_inr",
            "ready_dossiers", "audits_preset", "audits_custom")
    out = {k: int(item.get(k, 0)) for k in keys}
    out["rule_counters"] = {k: int(v) for k, v in item.items() if k.startswith("rule_")}
    out["pii_bytes_stored"] = 0
    out["updated_at"] = item.get("updated_at")
    return out
