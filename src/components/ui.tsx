import type { ReactNode } from "react";
import type { Status } from "../lib/types";

export function StatusBadge({ status, children }: { status: Status | "INFO" | "ADVISORY"; children?: ReactNode }) {
  const cls =
    status === "PASS" ? "badge-pass" : status === "FAIL" ? "badge-fail" : status === "WARN" ? "badge-warn" : "badge-info";
  const icon = status === "PASS" ? "✓" : status === "FAIL" ? "✕" : status === "WARN" ? "!" : "i";
  return (
    <span className={`badge ${cls}`}>
      <span aria-hidden className="font-mono">{icon}</span>
      {children ?? status}
    </span>
  );
}

export function Card({ title, right, children, className = "", pad = true }: {
  title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; pad?: boolean;
}) {
  return (
    <section className={`card ${className}`}>
      {title !== undefined && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-navy">{title}</h2>
          {right}
        </header>
      )}
      <div className={pad ? "p-4" : ""}>{children}</div>
    </section>
  );
}

export function Spinner({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg className={`animate-spin ${className}`} viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="10" stroke="currentColor" strokeOpacity=".25" strokeWidth="3" />
      <path d="M22 12a10 10 0 0 0-10-10" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

export function Icon({ d, className = "h-4 w-4" }: { d: string; className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={d} />
    </svg>
  );
}

export const ICONS = {
  shield: "M12 3l8 3v6c0 4.5-3.4 8.4-8 9-4.6-.6-8-4.5-8-9V6l8-3z",
  download: "M12 4v11m0 0l-4-4m4 4l4-4M5 20h14",
  upload: "M12 20V9m0 0l-4 4m4-4l4 4M5 4h14",
  play: "M7 5l12 7-12 7V5z",
  doc: "M7 3h7l5 5v13H7V3zm7 0v5h5",
  lock: "M6 11h12v9H6v-9zm2 0V8a4 4 0 118 0v3",
  bolt: "M13 3L5 13h6l-1 8 8-10h-6l1-8z",
  code: "M8 8l-4 4 4 4m8-8l4 4-4 4",
  users: "M16 19v-1a4 4 0 00-4-4H7a4 4 0 00-4 4v1m13-8a3 3 0 100-6m5 14v-1a4 4 0 00-3-3.9M9.5 10a3 3 0 100-6 3 3 0 000 6z",
  sound: "M11 5L6 9H3v6h3l5 4V5zm5 4a4 4 0 010 6m2.5-8.5a7.5 7.5 0 010 11",
  crop: "M6 2v16h16M2 6h16v16",
  x: "M6 6l12 12M18 6L6 18",
};
