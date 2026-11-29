import { useCallback, useEffect, useState } from "react";
import type { DocKey, Rect, RunResult, SampleBundle, Scheme, Telemetry } from "./lib/types";
import { apiConfigured, getHealth, getSchemes, getTelemetry, postAudit } from "./lib/api";
import { AADHAAR_TEMPLATE_RECT, prepare } from "./lib/imagePipeline";
import { FALLBACK_SCHEMES, loadManifest, preparePreset } from "./lib/presets";
import { Header, type Health } from "./components/Header";
import { InputVault, type SlotDoc } from "./components/InputVault";
import { Output } from "./components/Output";
import { BatchTriage } from "./components/Batch";
import { ICONS, Icon, Spinner } from "./components/ui";

type Mode = "student" | "ino";

export default function App() {
  const [mode, setMode] = useState<Mode>("student");
  const [health, setHealth] = useState<Health>({ state: apiConfigured ? "checking" : "unconfigured" });
  const [telemetry, setTelemetry] = useState<Telemetry | null>(null);
  const [schemes, setSchemes] = useState<Scheme[]>(FALLBACK_SCHEMES);
  const [bundles, setBundles] = useState<SampleBundle[]>([]);
  const [schemeId, setSchemeId] = useState("PM_USP_CSSS");
  const [alsoApplying, setAlsoApplying] = useState<string[]>([]);
  const [docs, setDocs] = useState<Partial<Record<DocKey, SlotDoc>>>({});
  const [preparing, setPreparing] = useState<Partial<Record<DocKey, boolean>>>({});
  const [slotErrors, setSlotErrors] = useState<Partial<Record<DocKey, string>>>({});
  const [activePreset, setActivePreset] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [stage, setStage] = useState("");
  const [run, setRun] = useState<RunResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    loadManifest().then(setBundles).catch(() => setBundles([]));
    if (!apiConfigured) return;
    getHealth().then((h) => setHealth({ state: "up", region: h.region })).catch((e) => setHealth({ state: "down", detail: e.message }));
    getTelemetry().then((t) => setTelemetry(t.telemetry)).catch(() => undefined);
    getSchemes().then((s) => s.schemes?.length && setSchemes(s.schemes)).catch(() => undefined);
  }, []);

  const absorb = useCallback((r: RunResult) => { if (r.response.telemetry) setTelemetry(r.response.telemetry); }, []);

  const execute = async (d: Partial<Record<DocKey, SlotDoc>>, scheme: string, also: string[], source: "preset" | "custom", label: string, hint?: string, prepMs?: number) => {
    setRunning(true);
    setError(null);
    setStage("Uploading masked images → API Gateway → Lambda → Bedrock Nova Lite…");
    try {
      const { response, roundTripMs, payloadBytes } = await postAudit({ schemeId: scheme, alsoApplying: also, docs: d, source, dossierHint: hint });
      const clientPrepMs = prepMs ?? Object.values(d).reduce((a, x) => a + (x?.prepMs ?? 0), 0);
      const r: RunResult = { response, clientRoundTripMs: roundTripMs, clientPrepMs, payloadBytes, source, label };
      setRun(r);
      absorb(r);
      if (health.state !== "up") setHealth({ state: "up", region: response.region });
    } catch (e) {
      setRun(null);
      setError((e as Error).message);
    } finally {
      setRunning(false);
    }
  };

  const loadPreset = async (b: SampleBundle) => {
    setMode("student");
    setActivePreset(b.id);
    setRunning(true);
    setError(null);
    setStage(`Loading ${b.label} into the on-device Canvas PII masker…`);
    setSchemeId(b.scheme_id);
    setAlsoApplying([]);
    setSlotErrors({});
    try {
      const t0 = performance.now();
      const prepared = await preparePreset(b);
      const prepMs = Math.round(performance.now() - t0);
      setDocs(prepared);
      await execute(prepared, b.scheme_id, [], "preset", b.label, b.id, prepMs);
    } catch (e) {
      setError((e as Error).message);
      setRunning(false);
    }
  };

  const onFile = async (k: DocKey, f: File) => {
    setActivePreset(null);
    setPreparing((p) => ({ ...p, [k]: true }));
    setSlotErrors((s) => ({ ...s, [k]: undefined }));
    try {
      if (f.size > 25 * 1024 * 1024) throw new Error("File larger than 25 MB");
      const d = await prepare(k, f, f.name, k === "aadhaar" ? AADHAAR_TEMPLATE_RECT : undefined);
      setDocs((x) => ({ ...x, [k]: d }));
    } catch (e) {
      setSlotErrors((s) => ({ ...s, [k]: (e as Error).message }));
    } finally {
      setPreparing((p) => ({ ...p, [k]: false }));
    }
  };

  const onRemask = async (r: Rect) => {
    const a = docs.aadhaar;
    if (!a) return;
    setPreparing((p) => ({ ...p, aadhaar: true }));
    const d = await prepare("aadhaar", a.normalized, a.fileName, r, a.source);
    setDocs((x) => ({ ...x, aadhaar: { ...d, originalBytes: a.originalBytes } }));
    setPreparing((p) => ({ ...p, aadhaar: false }));
  };

  const count = Object.values(docs).filter(Boolean).length;
  const canRun = !!docs.aadhaar && count >= 2 && apiConfigured && !Object.values(preparing).some(Boolean);
  const runHint = !apiConfigured ? "Backend endpoint not configured — set VITE_API_BASE_URL (or ?api=…)"
    : !docs.aadhaar ? "Aadhaar (root anchor) is required" : count < 4 ? `${count}/4 documents · missing ones are marked unverified, never passed` : "4/4 documents ready · ~1 MB masked payload";

  return (
    <div className="min-h-screen bg-mist">
      <Header health={health} telemetry={telemetry} />
      <main className="mx-auto max-w-[1440px] px-4 py-4 lg:px-6">
        {!apiConfigured && (
          <div className="mb-4 rounded-card border border-warn-fg/30 bg-warn-bg px-4 py-3 text-sm text-warn-fg">
            <b>Backend not connected.</b> Build with <code className="font-mono">VITE_API_BASE_URL=https://…execute-api.ap-south-1.amazonaws.com</code> or open this page with <code className="font-mono">?api=&lt;url&gt;</code>. PRAMAAN never shows simulated verdicts.
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3">
          <div role="tablist" className="inline-flex rounded-lg border border-line bg-white p-1">
            {([["student", "Student Pre-Flight Audit", ICONS.shield], ["ino", "College Nodal Officer (INO) Batch Triage", ICONS.users]] as const).map(([m, label, icon]) => (
              <button key={m} role="tab" aria-selected={mode === m} onClick={() => setMode(m)}
                className={`flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-semibold transition-colors ${mode === m ? "bg-navy text-white" : "text-ink-2 hover:text-navy"}`}>
                <Icon d={icon} /> {label}
              </button>
            ))}
          </div>
          <span className="text-xs text-ink-2">Zero login · zero PII stored · every click is a real AWS call</span>
        </div>

        <section className="card mt-3 flex flex-wrap items-center gap-2 px-4 py-3" aria-label="Judge sandbox">
          <span className="mr-1 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-navy"><Icon d={ICONS.bolt} /> 1-Click Judge Sandbox</span>
          {bundles.slice(0, 3).map((b) => {
            const tone = b.expected_score < 50 ? "fail" : b.expected_score < 90 ? "warn" : "pass";
            const ring = tone === "fail" ? "hover:border-fail-fg" : tone === "warn" ? "hover:border-warn-fg" : "hover:border-pass-fg";
            const dot = tone === "fail" ? "bg-fail-fg" : tone === "warn" ? "bg-warn-fg" : "bg-pass-fg";
            return (
              <button key={b.id} disabled={running || !apiConfigured} onClick={() => loadPreset(b)} title={b.description}
                className={`group flex items-center gap-2 rounded-lg border bg-white px-3 py-2 text-left text-sm transition-colors disabled:opacity-50 ${activePreset === b.id ? "border-action ring-2 ring-action/15" : "border-line"} ${ring}`}>
                {running && activePreset === b.id ? <Spinner className="h-3 w-3" /> : <span className={`h-2.5 w-2.5 rounded-full ${dot}`} />}
                <span>
                  <span className="font-semibold text-ink">Load {b.label}</span>{" "}
                  <span className="tabular font-mono text-xs text-ink-2">(Score: {b.expected_score}/100)</span>
                  <span className="block text-[11px] text-ink-2">{b.description.split(" · ").slice(2).join(" · ")}</span>
                </span>
              </button>
            );
          })}
          {bundles.length === 0 && <span className="text-xs text-ink-2">Loading sample dossiers…</span>}
        </section>

        {mode === "ino" ? (
          <div className="mt-4 grid gap-4 xl:grid-cols-[1fr_1fr]">
            <BatchTriage bundles={bundles} onTelemetry={absorb} onOpen={(r) => { setRun(r); setError(null); setMode("student"); }} />
            <div className="hidden xl:block"><Output run={run} running={false} stage="" error={null} /></div>
          </div>
        ) : (
          <div className="mt-4 grid gap-4 lg:grid-cols-[42fr_58fr]">
            <InputVault
              schemes={schemes} schemeId={schemeId} setSchemeId={setSchemeId}
              alsoApplying={alsoApplying} setAlsoApplying={setAlsoApplying}
              docs={docs} preparing={preparing} slotErrors={slotErrors}
              onFile={onFile} onClear={(k) => setDocs((x) => { const y = { ...x }; delete y[k]; return y; })}
              onRemask={onRemask}
              onRun={() => execute(docs, schemeId, alsoApplying, activePreset ? "preset" : "custom", activePreset ? "Preset (edited)" : "Custom upload", activePreset ?? undefined)}
              running={running} canRun={canRun} runHint={runHint}
            />
            <Output run={run} running={running} stage={stage} error={error} />
          </div>
        )}

        <footer className="mt-8 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-4 text-xs text-ink-2">
          <span>PRAMAAN · Techfest IIT Bombay 2026-27 Campus to Cloud · Amplify · API Gateway · Lambda · Bedrock Nova Lite · DynamoDB · Translate · Polly</span>
          <span>Sample dossiers are synthetic, watermarked, and depict fictitious people.</span>
        </footer>
      </main>
    </div>
  );
}
