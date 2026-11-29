/**
 * In-browser document pipeline. Everything here runs on the citizen's device:
 *   decode (JPG/PNG/WebP/PDF page 1) -> Aadhaar redaction -> normalise (<=1400px, q0.82, <700 KB)
 *   -> NSP-ready (<190 KB) compressed download.
 * Only the redacted, normalised JPEG ever leaves the browser.
 */
import type { DocKey, PreparedDoc, Rect } from "./types";

export const MAX_WIDTH = 1400;
export const JPEG_QUALITY = 0.82;
export const MAX_NORMALIZED_BYTES = 700 * 1024;
export const NSP_TARGET_BYTES = 190 * 1024;
export const ACCEPTED = "image/jpeg,image/png,image/webp,application/pdf";

/** Standard Aadhaar card layout: the 12-digit number is centred near the bottom. Mask its first 8 digits. */
export const AADHAAR_TEMPLATE_RECT: Rect = { x: 0.26, y: 0.74, w: 0.31, h: 0.11 };

type Source = HTMLCanvasElement;

function canvas(w: number, h: number): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(w));
  c.height = Math.max(1, Math.round(h));
  return c;
}

function toBlob(c: HTMLCanvasElement, q: number): Promise<Blob> {
  return new Promise((resolve, reject) =>
    c.toBlob((b) => (b ? resolve(b) : reject(new Error("Canvas encode failed"))), "image/jpeg", q),
  );
}

async function decodeImage(file: Blob): Promise<Source> {
  // createImageBitmap honours EXIF orientation for phone photos.
  let bmp: ImageBitmap | HTMLImageElement;
  try {
    bmp = await createImageBitmap(file, { imageOrientation: "from-image" } as ImageBitmapOptions);
  } catch {
    bmp = await new Promise<HTMLImageElement>((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error("This image could not be decoded"));
      img.src = URL.createObjectURL(file);
    });
  }
  const w = "naturalWidth" in bmp ? bmp.naturalWidth : bmp.width;
  const h = "naturalHeight" in bmp ? bmp.naturalHeight : bmp.height;
  const c = canvas(w, h);
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, w, h);
  ctx.drawImage(bmp as CanvasImageSource, 0, 0);
  if ("close" in bmp) bmp.close();
  return c;
}

async function decodePdf(file: Blob): Promise<Source> {
  const pdfjs = await import("pdfjs-dist");
  const workerUrl = (await import("pdfjs-dist/build/pdf.worker.min.mjs?url")).default;
  pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
  const doc = await pdfjs.getDocument({ data: new Uint8Array(await file.arrayBuffer()) }).promise;
  const page = await doc.getPage(1);
  const base = page.getViewport({ scale: 1 });
  const viewport = page.getViewport({ scale: Math.min(3, MAX_WIDTH / base.width) });
  const c = canvas(viewport.width, viewport.height);
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, c.width, c.height);
  await page.render({ canvasContext: ctx, viewport }).promise;
  await doc.destroy();
  return c;
}

export async function decode(file: Blob, name = ""): Promise<Source> {
  const isPdf = file.type === "application/pdf" || name.toLowerCase().endsWith(".pdf");
  if (isPdf) return decodePdf(file);
  if (file.type && !/^image\/(jpeg|png|webp)$/.test(file.type)) {
    throw new Error(`Unsupported file type ${file.type}. Use JPG, PNG, WebP or PDF.`);
  }
  return decodeImage(file);
}

function scaled(src: Source, maxW: number): HTMLCanvasElement {
  const s = Math.min(1, maxW / src.width);
  const c = canvas(src.width * s, src.height * s);
  const ctx = c.getContext("2d")!;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(src, 0, 0, c.width, c.height);
  return c;
}

/** Black out the rect and stamp "XXXX XXXX" so the proof thumbnail is self-explanatory. */
export function redact(src: Source, r: Rect): HTMLCanvasElement {
  const c = canvas(src.width, src.height);
  const ctx = c.getContext("2d")!;
  ctx.drawImage(src, 0, 0);
  const x = r.x * c.width, y = r.y * c.height, w = r.w * c.width, h = r.h * c.height;
  ctx.fillStyle = "#000";
  ctx.fillRect(x, y, w, h);
  ctx.fillStyle = "#fff";
  ctx.font = `700 ${Math.round(h * 0.55)}px "JetBrains Mono", monospace`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText("XXXX XXXX", x + w / 2, y + h / 2, w * 0.92);
  return c;
}

async function encodeUnder(src: Source, maxBytes: number, startW: number, startQ: number): Promise<Blob> {
  let w = Math.min(startW, src.width);
  let q = startQ;
  for (let i = 0; i < 14; i++) {
    const blob = await toBlob(scaled(src, w), q);
    if (blob.size <= maxBytes) return blob;
    if (q > 0.5) q -= 0.08;
    else w = Math.round(w * 0.85);
  }
  return toBlob(scaled(src, 800), 0.45);
}

function dataUrl(b: Blob): Promise<string> {
  return new Promise((resolve) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.readAsDataURL(b);
  });
}

export async function prepare(
  key: DocKey,
  file: Blob,
  fileName: string,
  redaction?: Rect,
  decoded?: Source,
): Promise<PreparedDoc & { source: Source }> {
  const t0 = performance.now();
  const source = decoded ?? (await decode(file, fileName));
  const masked = key === "aadhaar" && redaction ? redact(source, redaction) : source;
  // Already-compliant JPEGs (non-Aadhaar) pass through byte-for-byte: re-encoding would only grow them.
  const passThrough = key !== "aadhaar" && file.type === "image/jpeg" && source.width <= MAX_WIDTH;
  const normalized = passThrough && file.size <= MAX_NORMALIZED_BYTES
    ? file.slice(0, file.size, "image/jpeg")
    : await encodeUnder(masked, MAX_NORMALIZED_BYTES, MAX_WIDTH, JPEG_QUALITY);
  const nspReady = passThrough && file.size <= NSP_TARGET_BYTES
    ? file.slice(0, file.size, "image/jpeg")
    : await encodeUnder(masked, NSP_TARGET_BYTES, 1240, 0.8);
  const preview = await dataUrl(normalized);
  return {
    key,
    fileName,
    originalBytes: file.size,
    originalType: file.type || (fileName.endsWith(".pdf") ? "application/pdf" : "unknown"),
    normalized,
    normalizedDataUrl: preview,
    nspReady,
    width: source.width,
    height: source.height,
    redaction: key === "aadhaar" ? redaction : undefined,
    prepMs: Math.round(performance.now() - t0),
    source,
  };
}

export function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function b64ToBlob(b64: string, type: string): Blob {
  const bin = atob(b64);
  const arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  return new Blob([arr], { type });
}

export const kb = (n: number) => `${Math.round(n / 1024)} KB`;
