import { useRef, useState, type PointerEvent as RPE } from "react";
import type { DocKey, PreparedDoc, Rect, Scheme } from "../lib/types";
import { DOC_KEYS, DOC_META } from "../lib/types";
import { ACCEPTED, download, kb, NSP_TARGET_BYTES } from "../lib/imagePipeline";
import { inr } from "../lib/diff";
import { Card, ICONS, Icon, Spinner, StatusBadge } from "./ui";

export type SlotDoc = PreparedDoc & { source: HTMLCanvasElement };

interface Props {
  schemes: Scheme[];
  schemeId: string;
  setSchemeId: (s: string) => void;
  alsoApplying: string[];
  setAlsoApplying: (s: string[]) => void;
  docs: Partial<Record<DocKey, SlotDoc>>;
  preparing: Partial<Record<DocKey, boolean>>;
  slotErrors: Partial<Record<DocKey, string>>;
  onFile: (k: DocKey, f: File) => void;
  onClear: (k: DocKey) => void;
  onRemask: (r: Rect) => void;
  onRun: () => void;
  running: boolean;
  canRun: boolean;
  runHint: string;
}

export function InputVault(p: Props) {
  const primary = p.schemes.filter((s) => s.selectable_as_primary !== false);
  const scheme = p.schemes.find((s) => s.id === p.schemeId);
  return (
    <div className="flex flex-col gap-4">
      <Card title="1 · Scheme & eligibility envelope" right={<span className="label">Versioned rulebook</span>}>
        <label className="label" htmlFor="scheme">Scholarship scheme</label>
        <select
          id="scheme"
          className="mt-1 w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm font-medium text-ink focus:border-action focus:outline-none focus:ring-2 focus:ring-action/20"
          value={p.schemeId}
          onChange={(e) => {
            p.setSchemeId(e.target.value);
            p.setAlsoApplying(p.alsoApplying.filter((x) => x !== e.target.value));
          }}
        >
          {primary.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        {scheme && (
          <div className="mt-2 flex flex-wrap gap-2 text-xs text-ink-2">
            <span className="badge badge-info">Income ceiling <b className="font-mono text-ink">{inr(scheme.income_limit_inr)}</b></span>
            <span className="badge badge-info">Max payout <b className="font-mono text-ink">{inr(scheme.max_annual_payout_inr)}/yr</b></span>
            <span className="badge badge-info">Portal {scheme.portal}</span>
          </div>
        )}
        <div className="mt-3">
          <span className="label">Also applying this year (RULE_06 duplicate guard)</span>
          <div className="mt-1.5 flex flex-wrap gap-2">
            {p.schemes.filter((s) => s.id !== p.schemeId).map((s) => {
              const on = p.alsoApplying.includes(s.id);
              return (
                <button
                  key={s.id}
                  type="button"
                  aria-pressed={on}
                  onClick={() => p.setAlsoApplying(on ? p.alsoApplying.filter((x) => x !== s.id) : [...p.alsoApplying, s.id])}
                  className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${on ? "border-action bg-[#EAF3FF] text-action" : "border-line bg-white text-ink-2 hover:border-action"}`}
                >
                  {on ? "✓ " : "+ "}{s.short}
                </button>
              );
            })}
          </div>
        </div>
      </Card>

      <Card title="2 · Document vault" right={<span className="label">Processed on-device</span>}>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {DOC_KEYS.map((k) => (
            <DocSlot key={k} k={k} doc={p.docs[k]} busy={!!p.preparing[k]} error={p.slotErrors[k]}
              onFile={(f) => p.onFile(k, f)} onClear={() => p.onClear(k)} onRemask={p.onRemask} />
          ))}
        </div>
        <p className="mt-3 text-xs text-ink-2">
          JPG · PNG · WebP · PDF (page 1). Each file is normalised in your browser to ≤1400 px, JPEG q0.82, &lt;700 KB —
          phone photos never hit Lambda&apos;s 6 MB limit. Aadhaar digits 1–8 are blacked out before upload.
        </p>
      </Card>

      <div className="card flex flex-col gap-2 p-4">
        <button className="btn-primary w-full py-3 text-base" onClick={p.onRun} disabled={!p.canRun || p.running}>
          {p.running ? <Spinner /> : <Icon d={ICONS.play} />} {p.running ? "Compiling dossier on AWS…" : "Run Pre-Flight Audit"}
        </button>
        <p className="text-center text-xs text-ink-2">{p.runHint}</p>
      </div>
    </div>
  );
}

function DocSlot({ k, doc, busy, error, onFile, onClear, onRemask }: {
  k: DocKey; doc?: SlotDoc; busy: boolean; error?: string;
  onFile: (f: File) => void; onClear: () => void; onRemask: (r: Rect) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [editing, setEditing] = useState(false);
  const meta = DOC_META[k];
  const over200 = doc && doc.originalBytes > 200 * 1024;

  return (
    <div
      className={`flex flex-col rounded-lg border ${over ? "border-action bg-[#F3F8FF]" : "border-line bg-white"} ${k === "aadhaar" ? "ring-1 ring-navy/10" : ""}`}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files?.[0]; if (f) onFile(f); }}
    >
      <div className="flex items-center justify-between gap-2 border-b border-line px-3 py-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[13px] font-semibold text-ink">
            {k === "aadhaar" && <span className="rounded bg-navy px-1 text-[9px] font-bold text-white">ROOT</span>}
            {meta.label}
          </div>
          <div className="truncate text-[11px] text-ink-2">{meta.hint}</div>
        </div>
        {doc && <button className="text-ink-2 hover:text-fail-fg" onClick={onClear} aria-label={`Remove ${meta.short}`}><Icon d={ICONS.x} /></button>}
      </div>

      {editing && doc ? (
        <MaskEditor doc={doc} onCancel={() => setEditing(false)} onApply={(r) => { setEditing(false); onRemask(r); }} />
      ) : (
        <button
          type="button"
          onClick={() => input.current?.click()}
          className="relative grid h-36 place-items-center overflow-hidden bg-slate-tint text-ink-2 hover:text-action"
          aria-label={`Upload ${meta.short}`}
        >
          {busy ? (
            <span className="flex items-center gap-2 text-xs"><Spinner /> Masking &amp; normalising…</span>
          ) : doc ? (
            <img src={doc.normalizedDataUrl} alt={`${meta.short} — exactly what leaves your browser`} className="h-full w-full object-contain" />
          ) : (
            <span className="flex flex-col items-center gap-1 text-xs">
              <Icon d={ICONS.upload} className="h-5 w-5" /> Drop file or click to browse
            </span>
          )}
          {doc && k === "aadhaar" && (
            <span className="absolute left-1.5 top-1.5 badge bg-[#0F141A] text-white">■ XXXX XXXX masked</span>
          )}
        </button>
      )}
      <input ref={input} type="file" accept={ACCEPTED} className="hidden"
        onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ""; }} />

      <div className="flex flex-wrap items-center gap-1.5 px-3 py-2 text-[11px]">
        {error && <span className="text-fail-fg">{error}</span>}
        {doc && !error && (
          <>
            <span className={`badge ${over200 ? "badge-warn" : "badge-info"} font-mono`} title="Original file size (NSP limit 200 KB)">
              {kb(doc.originalBytes)}{over200 ? " > 200 KB" : ""}
            </span>
            <span className="badge badge-info font-mono" title="Normalised image sent to AWS">→ {kb(doc.normalized.size)} sent</span>
            <button className="badge border border-line bg-white text-action hover:border-action"
              onClick={() => download(doc.nspReady, `NSP_${k}_${Math.round(doc.nspReady.size / 1024)}KB.jpg`)}
              title={`NSP-ready compressed copy (< ${NSP_TARGET_BYTES / 1024} KB)`}>
              <Icon d={ICONS.download} className="h-3 w-3" /> NSP-ready {kb(doc.nspReady.size)}
            </button>
            {k === "aadhaar" && (
              <button className="badge border border-line bg-white text-ink hover:border-action" onClick={() => setEditing(true)}>
                <Icon d={ICONS.crop} className="h-3 w-3" /> Adjust mask
              </button>
            )}
          </>
        )}
        {!doc && !error && <StatusBadge status="INFO">Empty</StatusBadge>}
      </div>
    </div>
  );
}

/** Draw a rectangle over the original (on-device only) to reposition the Aadhaar redaction. */
function MaskEditor({ doc, onApply, onCancel }: { doc: SlotDoc; onApply: (r: Rect) => void; onCancel: () => void }) {
  const [rect, setRect] = useState<Rect>(doc.redaction ?? { x: 0.26, y: 0.74, w: 0.31, h: 0.11 });
  const start = useRef<{ x: number; y: number } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const src = useRef<string>(doc.source.toDataURL("image/jpeg", 0.7));

  const pos = (e: RPE) => {
    const b = box.current!.getBoundingClientRect();
    return { x: Math.min(1, Math.max(0, (e.clientX - b.left) / b.width)), y: Math.min(1, Math.max(0, (e.clientY - b.top) / b.height)) };
  };
  return (
    <div className="p-2">
      <div
        ref={box}
        className="relative cursor-crosshair select-none touch-none"
        style={{ aspectRatio: `${doc.width} / ${doc.height}` }}
        onPointerDown={(e) => { (e.target as HTMLElement).setPointerCapture(e.pointerId); start.current = pos(e); }}
        onPointerMove={(e) => {
          if (!start.current) return;
          const p = pos(e), s = start.current;
          setRect({ x: Math.min(s.x, p.x), y: Math.min(s.y, p.y), w: Math.abs(p.x - s.x), h: Math.abs(p.y - s.y) });
        }}
        onPointerUp={() => { start.current = null; }}
      >
        <img src={src.current} alt="Original Aadhaar (never uploaded)" className="pointer-events-none h-full w-full rounded" />
        <div className="absolute border-2 border-saffron bg-black/85"
          style={{ left: `${rect.x * 100}%`, top: `${rect.y * 100}%`, width: `${rect.w * 100}%`, height: `${rect.h * 100}%` }} />
      </div>
      <p className="mt-1 text-[11px] text-ink-2">Drag over the first 8 Aadhaar digits. The original never leaves this device.</p>
      <div className="mt-1.5 flex gap-2">
        <button className="btn-primary px-3 py-1.5 text-xs" disabled={rect.w < 0.02 || rect.h < 0.01} onClick={() => onApply(rect)}>Apply mask</button>
        <button className="btn-secondary px-3 py-1.5 text-xs" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}
