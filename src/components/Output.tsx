import { useEffect, useRef, useState } from "react";
import type { DiffRow, RuleResult, RunResult, Status } from "../lib/types";
import { DOC_META } from "../lib/types";
import { charDiff } from "../lib/diff";
import { postVoice } from "../lib/api";
import { b64ToBlob, download } from "../lib/imagePipeline";
import { Card, ICONS, Icon, Spinner, StatusBadge } from "./ui";

const RULE_SHORT: Record<string, string> = {
  RULE_01: "UIDAI anchor name drift",
  RULE_02: "DOB + Turning-18 OTR lock",
  RULE_03: "PFMS + NPCI mapper",
  RULE_04: "Cert FY 2026-27 + ceiling",
  RULE_05: "NSP 200 KB + legibility",
  RULE_06: "Duplicate scheme guard",
};

export function Output({ run, running, stage, error }: { run: RunResult | null; running: boolean; stage: string; error: string | null }) {
  if (running) return <Running stage={stage} />;
  if (error) return <ErrorCard error={error} />;
  if (!run) return <Empty />;
  const r = run.response;
  return (
    <div className="flex flex-col gap-4">
      <PipelineBar run={run} />
      <ScoreHero run={run} />
      <DiffTable rows={r.diff} />
      <RuleBoard rules={r.rules} advisories={r.advisories} />
      <Remediation run={run} />
      <Inspector run={run} />
    </div>
  );
}

function Empty() {
  return (
    <div className="card flex min-h-[520px] flex-col items-center justify-center gap-4 p-10 text-center">
      <div className="grid h-14 w-14 place-items-center rounded-2xl bg-slate-tint text-navy"><Icon d={ICONS.shield} className="h-7 w-7" /></div>
      <div>
        <h2 className="text-lg font-bold text-navy">Compile a dossier before you lock your OTR</h2>
        <p className="mx-auto mt-1 max-w-md text-sm text-ink-2">
          Load a judge sandbox dossier above, or drop your own four documents on the left. PRAMAAN anchors every
          document to Aadhaar, runs 6 deterministic NSP/PFMS rules, and generates the fixes.
        </p>
      </div>
      <ol className="grid w-full max-w-lg grid-cols-3 gap-2 text-left text-xs">
        {[["1", "Mask on-device", "Aadhaar digits 1–8 blacked out in Canvas"], ["2", "Extract on AWS", "Bedrock Nova Lite → strict JSON only"], ["3", "Compile in Python", "6 rules, zero LLM verdicts"]].map(([n, h, s]) => (
          <li key={n} className="rounded-lg border border-line p-3"><div className="font-mono text-[11px] text-action">STEP {n}</div><div className="font-semibold text-ink">{h}</div><div className="text-ink-2">{s}</div></li>
        ))}
      </ol>
    </div>
  );
}

function Running({ stage }: { stage: string }) {
  return (
    <div className="flex flex-col gap-4" aria-busy>
      <div className="card flex items-center gap-3 p-4 text-sm text-ink">
        <Spinner className="h-5 w-5 text-action" />
        <div><div className="font-semibold">{stage}</div><div className="text-xs text-ink-2">Real request to API Gateway → Lambda → Bedrock Nova Lite (ap-south-1)</div></div>
      </div>
      {[180, 120, 220].map((h, i) => <div key={i} className="shimmer rounded-card border border-line" style={{ height: h }} />)}
    </div>
  );
}

function ErrorCard({ error }: { error: string }) {
  return (
    <div className="card border-fail-fg/30 bg-fail-bg p-5">
      <div className="flex items-center gap-2 font-semibold text-fail-fg"><Icon d={ICONS.x} /> Audit could not complete</div>
      <p className="mt-1 text-sm text-ink">{error}</p>
      <p className="mt-2 text-xs text-ink-2">No result is shown because PRAMAAN never fabricates a verdict. Check the API endpoint / Bedrock access and retry.</p>
    </div>
  );
}

function PipelineBar({ run }: { run: RunResult }) {
  const t = run.response.timings;
  const net = Math.max(0, run.clientRoundTripMs - t.lambda_ms);
  const docs = Object.entries(t.bedrock_per_doc_ms);
  const segs = [
    { k: "Client mask + normalise", v: run.clientPrepMs, c: "#94A3B8" },
    { k: "Network ↔ API Gateway", v: net, c: "#CBD5E1" },
    { k: "Bedrock Nova Lite (4× parallel)", v: t.bedrock_wall_ms, c: "#006CE0" },
    { k: "Rules + PDFs + DynamoDB", v: t.rules_ms + t.pdf_ms + t.dynamodb_ms + t.decode_ms, c: "#1B365D" },
  ];
  const total = segs.reduce((a, s) => a + s.v, 0) || 1;
  const mode = run.response.extraction_mode;
  return (
    <Card title="Real-time pipeline telemetry" right={
      <span className={`badge ${mode === "bedrock-nova-lite" ? "badge-pass" : "badge-warn"} font-mono`}>{mode === "bedrock-nova-lite" ? run.response.model_id : "LOCAL FIXTURE MODE"}</span>
    }>
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-slate-tint">
        {segs.map((s) => <div key={s.k} style={{ width: `${(s.v / total) * 100}%`, background: s.c }} title={`${s.k}: ${s.v} ms`} />)}
      </div>
      <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-4">
        <Metric k="Client round-trip" v={`${run.clientRoundTripMs} ms`} sub="performance.now()" strong />
        <Metric k="Lambda execution" v={`${t.lambda_ms} ms`} sub="reported by backend" strong />
        <Metric k="Bedrock wall" v={`${t.bedrock_wall_ms} ms`} sub={docs.map(([d, ms]) => `${DOC_META[d as keyof typeof DOC_META]?.short ?? d} ${ms}`).join(" · ")} />
        <Metric k="Rule compile" v={`${t.rules_ms} ms`} sub={`PDF ${t.pdf_ms} ms · DDB ${t.dynamodb_ms} ms`} />
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-ink-2">
        {segs.map((s) => <span key={s.k} className="flex items-center gap-1"><span className="h-2 w-2 rounded-sm" style={{ background: s.c }} />{s.k} <b className="font-mono text-ink">{s.v} ms</b></span>)}
        <span className="ml-auto font-mono">payload {(run.payloadBytes / 1024).toFixed(0)} KB · req {run.response.request_id.slice(0, 8)}</span>
      </div>
    </Card>
  );
}

function Metric({ k, v, sub, strong }: { k: string; v: string; sub?: string; strong?: boolean }) {
  return (
    <div>
      <div className="text-[11px] text-ink-2">{k}</div>
      <div className={`tabular font-mono ${strong ? "text-lg font-bold text-ink" : "text-base font-semibold text-ink"}`}>{v}</div>
      {sub && <div className="truncate text-[10px] text-ink-2" title={sub}>{sub}</div>}
    </div>
  );
}

function ScoreHero({ run }: { run: RunResult }) {
  const r = run.response;
  const tone = r.verdict.tone;
  const color = tone === "pass" ? "#0F6B2F" : tone === "warn" ? "#9A3412" : "#C81E1E";
  const bg = tone === "pass" ? "#ECFDF3" : tone === "warn" ? "#FFFBEB" : "#FFF5F5";
  const name = String(r.extracted.aadhaar?.full_name ?? "");
  const masked = String(r.extracted.aadhaar?.masked_number ?? "");
  const C = 2 * Math.PI * 52;
  return (
    <section className="card overflow-hidden">
      <div className="flex flex-col gap-5 p-5 sm:flex-row sm:items-center">
        <div className="relative h-32 w-32 shrink-0">
          <svg viewBox="0 0 120 120" className="h-32 w-32 -rotate-90">
            <circle cx="60" cy="60" r="52" stroke="#F1F5F9" strokeWidth="11" fill="none" />
            <circle cx="60" cy="60" r="52" stroke={color} strokeWidth="11" fill="none" strokeLinecap="round"
              strokeDasharray={C} strokeDashoffset={C * (1 - r.score / 100)} style={{ transition: "stroke-dashoffset .8s ease" }} />
          </svg>
          <div className="absolute inset-0 grid place-items-center text-center">
            <div><div className="tabular font-mono text-4xl font-extrabold" style={{ color }}>{r.score}</div><div className="text-[11px] text-ink-2">/ 100 readiness</div></div>
          </div>
        </div>
        <div className="min-w-0 flex-1">
          <div className="inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm font-extrabold tracking-wide" style={{ color, background: bg }}>
            {tone === "pass" ? "✓" : tone === "warn" ? "!" : "✕"} {r.verdict.label}
          </div>
          <div className="mt-2 text-sm text-ink">
            <span className="font-semibold">{name || "—"}</span>
            {masked && <span className="ml-2 rounded bg-slate-tint px-1.5 py-0.5 font-mono text-xs">{masked}</span>}
            <span className="ml-2 text-ink-2">· {r.scheme.name}</span>
          </div>
          <div className="mt-3 flex flex-wrap gap-2 text-xs">
            <StatusBadge status="FAIL">{r.summary.fail} fatal</StatusBadge>
            <StatusBadge status="WARN">{r.summary.warn} caution</StatusBadge>
            <StatusBadge status="PASS">{r.summary.pass} passed</StatusBadge>
            {r.advisories.length > 0 && <StatusBadge status="ADVISORY">{r.advisories.length} advisory</StatusBadge>}
            <span className="badge badge-info font-mono">−{r.summary.total_penalty} pts · ruleset {r.ruleset_version}</span>
          </div>
        </div>
      </div>
      {Object.keys(r.extraction_errors).length > 0 && (
        <div className="border-t border-line bg-warn-bg px-5 py-2 text-xs text-warn-fg">
          Extraction incomplete for: {Object.keys(r.extraction_errors).join(", ")} — affected rules are marked unverified, not passed.
        </div>
      )}
    </section>
  );
}

function Segs({ segs, highlight }: { segs: { text: string; kind: string }[]; highlight: "add" | "del" }) {
  return (
    <>
      {segs.map((s, i) => (
        <span key={i} className={s.kind === highlight ? "rounded-sm bg-drift text-fail-fg font-bold" : ""}>{s.text}</span>
      ))}
    </>
  );
}

function DiffTable({ rows }: { rows: DiffRow[] }) {
  if (!rows.length) return null;
  return (
    <Card title="Character-level diff — anchored to Aadhaar (UIDAI e-KYC)" pad={false}
      right={<span className="label">{rows.filter((r) => r.severity !== "PASS").length} drift / {rows.length} fields</span>}>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-tint text-[11px] uppercase tracking-wider text-ink-2">
            <tr><th className="px-4 py-2 font-semibold">Field · Document</th><th className="px-4 py-2 font-semibold">Aadhaar anchor</th><th className="px-4 py-2 font-semibold">Document value</th><th className="px-4 py-2 font-semibold">Verdict</th></tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const d = charDiff(r.anchor_value, r.doc_value);
              const bad = r.severity !== "PASS";
              return (
                <tr key={i} className="border-t border-line align-top">
                  <td className="px-4 py-2.5"><div className="font-medium text-ink">{r.label}</div><div className="text-xs text-ink-2">{r.doc_label}</div></td>
                  <td className="px-4 py-2.5 font-mono text-[13px]">{bad ? <Segs segs={d.anchor} highlight="del" /> : r.anchor_value}</td>
                  <td className="px-4 py-2.5 font-mono text-[13px]">{bad ? <Segs segs={d.other} highlight="add" /> : r.doc_value || "—"}</td>
                  <td className="px-4 py-2.5">
                    <StatusBadge status={r.severity}>{r.verdict.replace(/_/g, " ")}</StatusBadge>
                    {r.notes.length > 0 && <div className="mt-1 text-[11px] text-ink-2">{r.notes.join(" · ")}</div>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function RuleBoard({ rules, advisories }: { rules: RuleResult[]; advisories: { id: string; penalty: number; message: string }[] }) {
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => { setOpen(rules.find((r) => r.status !== "PASS")?.id ?? null); }, [rules]);
  return (
    <Card title="Deterministic rule compiler" pad={false} right={<span className="label">Python · zero LLM verdicts</span>}>
      <ul>
        {rules.map((r) => {
          const id = r.id.slice(0, 7);
          const isOpen = open === r.id;
          return (
            <li key={r.id} className="border-t border-line first:border-t-0">
              <button className="flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-slate-tint/60" onClick={() => setOpen(isOpen ? null : r.id)} aria-expanded={isOpen}>
                <span className="w-16 font-mono text-xs font-semibold text-ink-2">{id}</span>
                <span className="flex-1 text-sm font-medium text-ink">{RULE_SHORT[id] ?? r.title}</span>
                <span className="tabular w-12 text-right font-mono text-xs text-ink-2">{r.penalty ? `−${r.penalty}` : "0"}</span>
                <StatusBadge status={r.status} />
              </button>
              {isOpen && (
                <div className="space-y-2 bg-slate-tint/40 px-4 pb-3 pl-[5.75rem] text-sm">
                  {r.findings.map((f, i) => <p key={i} className="text-ink">{f}</p>)}
                  {r.findings.length === 0 && <p className="text-ink-2">All checks passed.</p>}
                  {r.fix.length > 0 && (
                    <ul className="list-disc space-y-1 pl-5 text-ink">
                      {r.fix.map((f, i) => <li key={i}><span className="font-semibold text-action">Fix: </span>{f}</li>)}
                    </ul>
                  )}
                </div>
              )}
            </li>
          );
        })}
        {advisories.map((a) => (
          <li key={a.id} className="flex items-center gap-3 border-t border-line px-4 py-2.5">
            <span className="w-16 font-mono text-[10px] font-semibold text-ink-2">ADVISORY</span>
            <span className="flex-1 text-sm text-ink-2">{a.message}</span>
            <span className="tabular w-12 text-right font-mono text-xs text-ink-2">−{a.penalty}</span>
            <StatusBadge status="ADVISORY">NOTE</StatusBadge>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Remediation({ run }: { run: RunResult }) {
  const rem = run.response.remediation;
  const [audio, setAudio] = useState<{ lang: string; state: "idle" | "loading" | "playing" | "error"; engine?: string; text?: string; ms?: number; note?: string }>({ lang: "", state: "idle" });
  const player = useRef<HTMLAudioElement | null>(null);

  useEffect(() => () => { player.current?.pause(); window.speechSynthesis?.cancel(); }, []);

  const speakBrowser = (text: string, lang: string) => {
    if (!("speechSynthesis" in window)) return false;
    const u = new SpeechSynthesisUtterance(text);
    u.lang = lang;
    const v = window.speechSynthesis.getVoices().find((x) => x.lang.toLowerCase().startsWith(lang.slice(0, 2)));
    if (v) u.voice = v;
    u.rate = 0.95;
    u.onend = () => setAudio((a) => ({ ...a, state: "idle" }));
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(u);
    return true;
  };

  const listen = async (lang: "hi" | "ta") => {
    player.current?.pause();
    window.speechSynthesis?.cancel();
    setAudio({ lang, state: "loading" });
    try {
      const v = await postVoice(lang, rem.voice_rule_status);
      if (v.audio_b64) {
        const url = URL.createObjectURL(b64ToBlob(v.audio_b64, "audio/mpeg"));
        const a = new Audio(url);
        player.current = a;
        a.onended = () => setAudio((s) => ({ ...s, state: "idle" }));
        await a.play();
        setAudio({ lang, state: "playing", engine: `Amazon Polly · ${v.voice}`, text: v.text, ms: v.roundTripMs });
      } else {
        const ok = speakBrowser(v.text, lang === "hi" ? "hi-IN" : "ta-IN");
        setAudio({ lang, state: ok ? "playing" : "error", engine: ok ? "Browser speechSynthesis (fallback)" : "No speech engine", text: v.text, ms: v.roundTripMs,
          note: v.errors.join("; ") });
      }
    } catch (e) {
      const text = rem.voice_script_en.join(" ");
      const ok = speakBrowser(text, "en-IN");
      setAudio({ lang, state: ok ? "playing" : "error", engine: "Browser speechSynthesis (English fallback)", text, note: (e as Error).message });
    }
  };

  const stop = () => { player.current?.pause(); window.speechSynthesis?.cancel(); setAudio((a) => ({ ...a, state: "idle" })); };

  return (
    <Card title="Actionable remediation" right={<span className="label">{rem.checklist_en.length} steps</span>}>
      <div className="flex flex-wrap gap-2">
        {rem.documents.map((d) => (
          <button key={d.id} className="btn-primary" onClick={() => download(b64ToBlob(d.pdf_b64, "application/pdf"), d.filename)}>
            <Icon d={ICONS.download} /> {d.title} <span className="font-mono text-xs opacity-80">.pdf · {(d.bytes / 1024).toFixed(1)} KB</span>
          </button>
        ))}
        {rem.documents.length === 0 && <span className="badge badge-pass">No affidavit or bank letter needed</span>}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button className="btn-secondary font-tamil" onClick={() => listen("ta")} disabled={audio.state === "loading"}>
          {audio.state === "loading" && audio.lang === "ta" ? <Spinner /> : <Icon d={ICONS.sound} />} Listen in Tamil · தமிழ்
        </button>
        <button className="btn-secondary font-deva" onClick={() => listen("hi")} disabled={audio.state === "loading"}>
          {audio.state === "loading" && audio.lang === "hi" ? <Spinner /> : <Icon d={ICONS.sound} />} Listen in Hindi · हिंदी
        </button>
        {audio.state === "playing" && <button className="btn-secondary" onClick={stop}>■ Stop</button>}
        {audio.engine && <span className="badge badge-info font-mono">{audio.engine}{audio.ms ? ` · ${audio.ms} ms` : ""}</span>}
      </div>
      {audio.text && (
        <p className={`mt-2 rounded-lg bg-slate-tint p-3 text-sm leading-relaxed text-ink ${audio.lang === "ta" ? "font-tamil" : audio.lang === "hi" ? "font-deva" : ""}`}>{audio.text}</p>
      )}
      {audio.note && <p className="mt-1 text-[11px] text-ink-2">{audio.note}</p>}
      <ol className="mt-3 space-y-1.5">
        {rem.checklist_en.map((c, i) => (
          <li key={i} className="flex gap-2 text-sm">
            <span className="tabular mt-0.5 w-5 shrink-0 font-mono text-xs text-ink-2">{i + 1}.</span>
            <StatusBadge status={c.severity as Status | "ADVISORY"}>{c.rule_id.startsWith("RULE") ? c.rule_id.slice(0, 7) : "NOTE"}</StatusBadge>
            <span className="text-ink">{c.step}</span>
          </li>
        ))}
      </ol>
    </Card>
  );
}

function Inspector({ run }: { run: RunResult }) {
  const [open, setOpen] = useState(false);
  const r = run.response;
  const trace = r.rules.map((x) => ({ rule: x.id, status: x.status, penalty: x.penalty, checks: x.checks.map((c) => ({ [c.check]: c.result })) }));
  return (
    <section className="card">
      <button className="flex w-full items-center justify-between px-4 py-3 text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="flex items-center gap-2 font-mono text-sm font-semibold text-navy"><Icon d={ICONS.code} /> &lt;/&gt; Inspect Sanitized JSON &amp; Deterministic Rule Trace</span>
        <span className="text-ink-2">{open ? "▴" : "▾"}</span>
      </button>
      {open && (
        <div className="grid gap-3 border-t border-line p-4 lg:grid-cols-2">
          <div>
            <div className="label mb-1">Bedrock-extracted fields (normalised, Aadhaar last-4 only)</div>
            <pre className="max-h-96 overflow-auto rounded-lg bg-slate-tint p-3 font-mono text-[11px] leading-relaxed text-ink">{JSON.stringify(r.extracted, null, 2)}</pre>
          </div>
          <div>
            <div className="label mb-1">Rule trace (boolean evaluations)</div>
            <pre className="max-h-96 overflow-auto rounded-lg bg-slate-tint p-3 font-mono text-[11px] leading-relaxed text-ink">{JSON.stringify({ score: r.score, verdict: r.verdict.code, ruleset: r.ruleset_version, rules_source: r.rules_source, evaluated_on: r.evaluated_on, trace, advisories: r.advisories.map((a) => a.id), tokens: r.tokens, privacy: r.privacy }, null, 2)}</pre>
          </div>
        </div>
      )}
    </section>
  );
}
