import type { Telemetry } from "../lib/types";
import { inr } from "../lib/diff";
import { API_BASE, apiConfigured } from "../lib/api";
import { ICONS, Icon } from "./ui";

export type Health = { state: "checking" | "up" | "down" | "unconfigured"; region?: string; detail?: string };

export function Header({ health, telemetry }: { health: Health; telemetry: Telemetry | null }) {
  const dot =
    health.state === "up" ? "bg-[#16A34A]" : health.state === "checking" ? "bg-[#F59E0B]" : "bg-[#C81E1E]";
  const healthText =
    health.state === "up" ? `AWS ${health.region ?? "ap-south-1"} · live`
      : health.state === "checking" ? "Connecting to AWS…"
        : health.state === "unconfigured" ? "API endpoint not set" : "AWS endpoint unreachable";
  return (
    <header className="sticky top-0 z-30 border-t-[3px] border-saffron bg-white/95 backdrop-blur border-b border-line">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 lg:px-6">
        <div className="flex items-center gap-3">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-navy text-white">
            <Icon d={ICONS.shield} className="h-5 w-5" />
          </div>
          <div className="leading-tight">
            <h1 className="text-[17px] font-extrabold tracking-tight text-navy">
              PRAMAAN <span className="font-semibold text-ink-2">— NSP &amp; PFMS Pre-Flight Shield</span>
            </h1>
            <p className="text-xs text-ink-2">Deterministic document-readiness compiler for Indian scholarship portals</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="badge border border-line bg-white text-ink" title={apiConfigured ? API_BASE : "Set VITE_API_BASE_URL"}>
            <span className={`h-2 w-2 rounded-full ${dot} ${health.state === "up" ? "pulse-dot" : ""}`} />
            {healthText}
          </span>
          <span className="badge badge-pass" title="Aadhaar digits are blacked out on-device before any upload">
            <Icon d={ICONS.lock} className="h-3.5 w-3.5" /> Zero-Trust Client PII Mask Active
          </span>
        </div>
        <TelemetryStrip t={telemetry} />
      </div>
    </header>
  );
}

function TelemetryStrip({ t }: { t: Telemetry | null }) {
  const items = [
    { k: "Audits run", v: t ? t.audits_run.toLocaleString("en-IN") : "—" },
    { k: "Rejections prevented", v: t ? t.rejections_prevented.toLocaleString("en-IN") : "—" },
    { k: "Defects caught", v: t ? t.defects_prevented.toLocaleString("en-IN") : "—" },
    { k: "Scholarship value protected", v: t ? inr(t.value_protected_inr) : "—" },
    { k: "PII stored", v: "0 bytes" },
  ];
  return (
    <div className="ml-auto flex items-stretch overflow-x-auto rounded-lg border border-line bg-slate-tint" aria-label="DynamoDB Bharat Impact Telemetry">
      <div className="flex items-center gap-1.5 border-r border-line px-3 text-[10px] font-semibold uppercase tracking-wider text-navy">
        <Icon d={ICONS.bolt} className="h-3.5 w-3.5" /> Bharat Impact
        <span className="font-normal normal-case tracking-normal text-ink-2">· DynamoDB live</span>
      </div>
      {items.map((i) => (
        <div key={i.k} className="whitespace-nowrap border-r border-line px-3 py-1.5 last:border-r-0">
          <div className="text-[10px] text-ink-2">{i.k}</div>
          <div className="tabular font-mono text-sm font-bold text-ink">{i.v}</div>
        </div>
      ))}
    </div>
  );
}
