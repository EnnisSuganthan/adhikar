export type DocKey = "aadhaar" | "marksheet_10th" | "income_caste_cert" | "bank_passbook";
export const DOC_KEYS: DocKey[] = ["aadhaar", "marksheet_10th", "income_caste_cert", "bank_passbook"];

export const DOC_META: Record<DocKey, { label: string; short: string; hint: string }> = {
  aadhaar: { label: "Aadhaar — Root Anchor", short: "Aadhaar", hint: "UIDAI e-KYC identity node; OTR locks these fields" },
  marksheet_10th: { label: "10th Marksheet", short: "10th Marksheet", hint: "DOB proof + name as per board" },
  income_caste_cert: { label: "Income / Caste Certificate", short: "Income Cert", hint: "Must be FY 2026-27 with issuing authority" },
  bank_passbook: { label: "Bank Passbook", short: "Passbook", hint: "Front page with account type, IFSC, KYC/DBT status" },
};

export type Status = "PASS" | "WARN" | "FAIL";

export interface Rect { x: number; y: number; w: number; h: number }

export interface PreparedDoc {
  key: DocKey;
  fileName: string;
  originalBytes: number;
  originalType: string;
  normalized: Blob;           // JPEG sent to Lambda (<700 KB)
  normalizedDataUrl: string;  // preview of exactly what leaves the browser
  nspReady: Blob;             // <190 KB download
  width: number;
  height: number;
  redaction?: Rect;
  prepMs: number;
}

export interface SampleBundle {
  id: string;
  label: string;
  description: string;
  scheme_id: string;
  expected_score: number;
  files: Record<DocKey, string>;
  bytes: Record<DocKey, number>;
  aadhaar_redaction: Rect;
  student: string;
}

export interface Scheme {
  id: string;
  name: string;
  short: string;
  portal: string;
  income_limit_inr: number;
  max_annual_payout_inr: number;
  selectable_as_primary?: boolean;
}

export interface RuleCheck { check: string; result: boolean | null; status: Status; detail: string }
export interface RuleResult {
  id: string;
  title: string;
  status: Status;
  penalty: number;
  max_penalty: number;
  checks: RuleCheck[];
  findings: string[];
  fix: string[];
  age_years?: number;
}
export interface DiffRow {
  doc: DocKey;
  doc_label: string;
  field: string;
  label: string;
  anchor_value: string;
  doc_value: string;
  verdict: string;
  severity: Status;
  drift_tokens: string[];
  notes: string[];
}
export interface Telemetry {
  audits_run: number;
  defects_prevented: number;
  rejections_prevented: number;
  value_protected_inr: number;
  ready_dossiers: number;
  audits_preset: number;
  audits_custom: number;
  pii_bytes_stored: number;
  rule_counters: Record<string, number>;
}
export interface RemediationDoc { id: string; title: string; filename: string; bytes: number; pdf_b64: string }
export interface AuditResponse {
  request_id: string;
  engine_version: string;
  region: string;
  extraction_mode: string;
  model_id: string;
  rules_source: string;
  ruleset_version: string;
  evaluated_on: string;
  score: number;
  verdict: { code: string; label: string; tone: "pass" | "warn" | "fail" };
  rules: RuleResult[];
  advisories: { id: string; penalty: number; message: string }[];
  diff: DiffRow[];
  scheme: Scheme;
  extracted: Record<string, Record<string, unknown>>;
  extraction_errors: Record<string, string>;
  files: Record<string, { original_bytes: number; normalized_bytes: number; format: string }>;
  tokens: Record<string, { in: number | null; out: number | null }>;
  summary: { fail: number; warn: number; pass: number; total_penalty: number };
  remediation: {
    checklist_en: { rule_id: string; severity: string; step: string }[];
    voice_rule_status: Record<string, Status>;
    voice_script_en: string[];
    documents: RemediationDoc[];
  };
  timings: {
    lambda_ms: number;
    decode_ms: number;
    bedrock_wall_ms: number;
    bedrock_per_doc_ms: Record<string, number>;
    bedrock_model_latency_ms: Record<string, number | null>;
    rules_ms: number;
    pdf_ms: number;
    dynamodb_ms: number;
  };
  telemetry: Telemetry | null;
  privacy: Record<string, boolean | number>;
}
export interface VoiceResponse {
  lang: string;
  text: string;
  lines_en: string[];
  translate_engine: string | null;
  audio_b64: string | null;
  audio_engine: string;
  voice: string | null;
  errors: string[];
  lambda_ms: number;
}

export interface RunResult {
  response: AuditResponse;
  clientRoundTripMs: number;
  clientPrepMs: number;
  payloadBytes: number;
  source: "preset" | "custom";
  label: string;
}
