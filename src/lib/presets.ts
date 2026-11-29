import type { DocKey, SampleBundle, Scheme } from "./types";
import { DOC_KEYS } from "./types";
import { prepare } from "./imagePipeline";

export async function loadManifest(): Promise<SampleBundle[]> {
  const res = await fetch(`${import.meta.env.BASE_URL}samples/manifest.json`, { cache: "no-cache" });
  if (!res.ok) throw new Error("Sample manifest missing");
  return (await res.json()).bundles as SampleBundle[];
}

/** Fetch the real sample images and run them through the same Canvas mask + normaliser as user uploads. */
export async function preparePreset(b: SampleBundle) {
  const out = await Promise.all(
    DOC_KEYS.map(async (k: DocKey) => {
      const res = await fetch(`${import.meta.env.BASE_URL}${b.files[k]}`);
      if (!res.ok) throw new Error(`Could not load ${b.files[k]}`);
      const blob = await res.blob();
      return prepare(k, blob, b.files[k].split("/").pop()!, k === "aadhaar" ? b.aadhaar_redaction : undefined);
    }),
  );
  return Object.fromEntries(out.map((d) => [d.key, d])) as Record<DocKey, Awaited<ReturnType<typeof prepare>>>;
}

/** Display-only fallback used until GET /schemes answers; the backend's DynamoDB ruleset is authoritative. */
export const FALLBACK_SCHEMES: Scheme[] = [
  { id: "PM_USP_CSSS", name: "PM-USP Central Sector Scheme of Scholarship", short: "PM-USP CSSS", portal: "NSP", income_limit_inr: 450000, max_annual_payout_inr: 20000 },
  { id: "POST_MATRIC_SC_ST_OBC", name: "Post-Matric Scholarship for SC/ST/OBC (State/NSP)", short: "Post-Matric SC/ST/OBC", portal: "NSP / State", income_limit_inr: 250000, max_annual_payout_inr: 60000 },
  { id: "AICTE_PRAGATI_SAKSHAM", name: "AICTE Pragati (Girls) / Saksham (Specially-abled)", short: "AICTE Pragati/Saksham", portal: "NSP", income_limit_inr: 800000, max_annual_payout_inr: 50000 },
  { id: "STATE_MERIT", name: "State Government Merit Scholarship (State Portal)", short: "State Merit", portal: "State", income_limit_inr: 250000, max_annual_payout_inr: 10000, selectable_as_primary: false },
];
