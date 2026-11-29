import type { AuditResponse, DocKey, PreparedDoc, Scheme, Telemetry, VoiceResponse } from "./types";

// Set at build time (Amplify env var VITE_API_BASE_URL), or at runtime via ?api=<url> for judges' laptops.
function resolveBase(): string {
  const fromQuery = new URLSearchParams(window.location.search).get("api");
  if (fromQuery) {
    try { localStorage.setItem("pramaan.api", fromQuery); } catch { /* storage blocked */ }
    return fromQuery;
  }
  let stored: string | null = null;
  try { stored = localStorage.getItem("pramaan.api"); } catch { /* storage blocked */ }
  return (import.meta.env.VITE_API_BASE_URL as string | undefined) || stored || "";
}

export const API_BASE = resolveBase().replace(/\/+$/, "");
export const apiConfigured = API_BASE.length > 0;

export class ApiError extends Error {
  constructor(message: string, public status: number, public body?: unknown) { super(message); }
}

async function call<T>(path: string, init?: RequestInit, timeoutMs = 60000): Promise<T> {
  if (!apiConfigured) throw new ApiError("API endpoint not configured (VITE_API_BASE_URL)", 0);
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(API_BASE + path, { ...init, signal: ctrl.signal });
    const text = await res.text();
    let body: unknown = null;
    try { body = text ? JSON.parse(text) : null; } catch { body = text; }
    if (!res.ok) {
      const msg = (body && typeof body === "object" && "error" in body) ? String((body as { error: string }).error) : `HTTP ${res.status}`;
      throw new ApiError(msg, res.status, body);
    }
    return body as T;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    if ((e as Error).name === "AbortError") throw new ApiError(`Request timed out after ${timeoutMs / 1000}s`, 0);
    throw new ApiError(`Network error: ${(e as Error).message}`, 0);
  } finally {
    clearTimeout(t);
  }
}

export const getHealth = () => call<{ ok: boolean; region: string; engine_version: string; model_candidates: string[] }>("/health", undefined, 8000);
export const getTelemetry = () => call<{ telemetry: Telemetry | null }>("/telemetry", undefined, 8000);
export const getSchemes = () => call<{ schemes: Scheme[]; ruleset_version: string; source: string; current_fy: string }>("/schemes", undefined, 8000);

export async function blobToB64(b: Blob): Promise<string> {
  const buf = new Uint8Array(await b.arrayBuffer());
  let s = "";
  const chunk = 0x8000;
  for (let i = 0; i < buf.length; i += chunk) s += String.fromCharCode(...buf.subarray(i, i + chunk));
  return btoa(s);
}

export async function postAudit(opts: {
  schemeId: string;
  alsoApplying: string[];
  docs: Partial<Record<DocKey, PreparedDoc>>;
  source: "preset" | "custom";
  dossierHint?: string;
}): Promise<{ response: AuditResponse; roundTripMs: number; payloadBytes: number }> {
  const documents: Record<string, unknown> = {};
  for (const [k, d] of Object.entries(opts.docs)) {
    if (!d) continue;
    documents[k] = {
      image_b64: await blobToB64(d.normalized),
      mime: "image/jpeg",
      original_bytes: d.originalBytes,
      normalized_bytes: d.normalized.size,
      redaction_applied: k === "aadhaar" ? Boolean(d.redaction) : undefined,
    };
  }
  const body = JSON.stringify({
    scheme_id: opts.schemeId,
    also_applying: opts.alsoApplying,
    source: opts.source,
    dossier_hint: opts.dossierHint,
    documents,
  });
  const t0 = performance.now();
  const response = await call<AuditResponse>("/audit", { method: "POST", headers: { "content-type": "application/json" }, body }, 90000);
  return { response, roundTripMs: Math.round(performance.now() - t0), payloadBytes: body.length };
}

export async function postVoice(lang: "hi" | "ta" | "en", ruleStatus: Record<string, string>) {
  const t0 = performance.now();
  const r = await call<VoiceResponse>("/voice", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ lang, rule_status: ruleStatus }),
  }, 30000);
  return { ...r, roundTripMs: Math.round(performance.now() - t0) };
}
