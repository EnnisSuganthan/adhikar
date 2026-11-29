import { useState } from "react";
import type { RunResult, SampleBundle } from "../lib/types";
import { postAudit } from "../lib/api";
import { preparePreset } from "../lib/presets";
import { Card, ICONS, Icon, Spinner, StatusBadge } from "./ui";

type Row = { bundle: SampleBundle; state: "queued" | "running" | "done" | "error"; run?: RunResult; error?: string };

const LANES = 2; // parallel lanes — keeps Bedrock on-demand quotas happy on a fresh Free-Plan account

export function BatchTriage({ bundles, onOpen, onTelemetry }: {
  bundles: SampleBundle[]; onOpen: (r: RunResult) => void; onTelemetry: (r: RunResult) => void;
}) {
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState(false);
  const [wall, setWall] = useState<number | null>(null);
  const list = bundles.slice(0, 4);

  const start = async () => {
    setBusy(true);
    setWall(null);
    const init: Row[] = list.map((b) => ({ bundle: b, state: "queued" }));
    setRows(init);
    const t0 = performance.now();
    let next = 0;
    const update = (i: number, patch: Partial<Row>) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
    const lane = async () => {
      while (next < list.length) {
        const i = next++;
        const b = list[i];
        update(i, { state: "running" });
        try {
          const p0 = performance.now();
          const docs = await preparePreset(b);
          const prep = Math.round(performance.now() - p0);
          const { response, roundTripMs, payloadBytes } = await postAudit({ schemeId: b.scheme_id, alsoApplying: [], docs, source: "preset", dossierHint: b.id });
          const run: RunResult = { response, clientRoundTripMs: roundTripMs, clientPrepMs: prep, payloadBytes, source: "preset", label: b.label };
          update(i, { state: "done", run });
          onTelemetry(run);
        } catch (e) {
          update(i, { state: "error", error: (e as Error).message });
        }
      }
    };
    await Promise.all(Array.from({ length: LANES }, lane));
    setWall(Math.round(performance.now() - t0));
    setBusy(false);
  };

  const done = rows.filter((r) => r.run);
  const blocked = done.filter((r) => r.run!.response.verdict.tone === "fail").length;

  return (
    <Card title="College Nodal Officer (INO) — batch triage before L1 verification lock" right={
      <button className="btn-primary" onClick={start} disabled={busy || list.length === 0}>
        {busy ? <Spinner /> : <Icon d={ICONS.users} />} {busy ? "Screening…" : `Screen ${list.length} student dossiers`}
      </button>
    }>
      <p className="mb-3 text-sm text-ink-2">
        Institute Nodal Officers verify hundreds of NSP applications at L1. PRAMAAN screens each dossier through the same
        live AWS pipeline ({LANES} parallel lanes) so defective applications are sent back <i>before</i> the officer locks
        them — not rejected weeks later at the State/Ministry level.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-tint text-[11px] uppercase tracking-wider text-ink-2">
            <tr><th className="px-3 py-2">Dossier</th><th className="px-3 py-2">Scheme</th><th className="px-3 py-2 text-right">Score</th><th className="px-3 py-2">Verdict</th><th className="px-3 py-2">Top defect</th><th className="px-3 py-2 text-right">Latency</th><th className="px-3 py-2" /></tr>
          </thead>
          <tbody>
            {(rows.length ? rows : list.map((b): Row => ({ bundle: b, state: "queued" }))).map((r: Row) => {
              const res = r.run?.response;
              const top = res?.rules.find((x) => x.status === "FAIL") ?? res?.rules.find((x) => x.status === "WARN");
              return (
                <tr key={r.bundle.id} className="border-t border-line">
                  <td className="px-3 py-2.5"><div className="font-medium text-ink">{r.bundle.label}</div><div className="text-xs text-ink-2">{r.bundle.student}</div></td>
                  <td className="px-3 py-2.5 text-xs text-ink-2">{r.bundle.scheme_id.replace(/_/g, " ")}</td>
                  <td className="tabular px-3 py-2.5 text-right font-mono text-base font-bold">{res ? res.score : "—"}</td>
                  <td className="px-3 py-2.5">
                    {r.state === "running" && <span className="flex items-center gap-1.5 text-xs text-action"><Spinner /> on AWS…</span>}
                    {r.state === "queued" && <span className="text-xs text-ink-2">{busy ? "queued" : "ready"}</span>}
                    {r.state === "error" && <span className="text-xs text-fail-fg">{r.error}</span>}
                    {res && <StatusBadge status={res.verdict.tone === "pass" ? "PASS" : res.verdict.tone === "warn" ? "WARN" : "FAIL"}>{res.verdict.label.split(" — ")[0]}</StatusBadge>}
                  </td>
                  <td className="max-w-[260px] truncate px-3 py-2.5 text-xs text-ink" title={top?.findings[0]}>{top ? `${top.id.slice(0, 7)} · ${top.findings[0] ?? ""}` : res ? "None" : ""}</td>
                  <td className="tabular px-3 py-2.5 text-right font-mono text-xs">{r.run ? `${r.run.clientRoundTripMs} ms` : ""}</td>
                  <td className="px-3 py-2.5 text-right">{r.run && <button className="btn-secondary px-2 py-1 text-xs" onClick={() => onOpen(r.run!)}>Open</button>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {wall !== null && (
        <div className="mt-3 flex flex-wrap gap-2 text-xs">
          <span className="badge badge-info font-mono">{done.length}/{list.length} screened in {(wall / 1000).toFixed(1)} s</span>
          <span className="badge badge-fail">{blocked} must be returned to student</span>
          <span className="badge badge-pass">{done.filter((r) => r.run!.response.verdict.code === "READY").length} safe to verify &amp; lock</span>
        </div>
      )}
    </Card>
  );
}
