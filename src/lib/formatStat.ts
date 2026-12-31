// src/lib/formatStat.ts
// Compact stat numbers: 3 significant digits + suffix (max 5 chars incl. sign-free "12.3K" never happens, see below).
// 0-999 -> as is | 1,000-9,999 -> 1.2K | 10K-999K -> 12K, 123K | 1.2M ... 1.2B ... 1.2T
// Decimals under 1000 round to the nearest whole number, EXCEPT when keepDecimal is true (ratings like 4.8).
const SUFFIX = ["", "K", "M", "B", "T"];

export function formatStat(value: unknown, opts: { keepDecimal?: boolean } = {}): string | null {
  const n = typeof value === "number" ? value : Number(String(value ?? "").replace(/[, ]/g, ""));
  if (!Number.isFinite(n) || n < 0) return null;               // negatives/text are blocked upstream
  if (n < 1000) {
    if (opts.keepDecimal && !Number.isInteger(n)) return String(Math.round(n * 10) / 10);
    return String(Math.round(n));
  }
  let i = 0, v = n;
  while (v >= 1000 && i < SUFFIX.length - 1) { v /= 1000; i++; }
  let out = v < 10 ? Math.round(v * 10) / 10 : Math.round(v);  // 1.2K, 12K, 123K
  if (out >= 1000 && i < SUFFIX.length - 1) { out = Math.round(out / 1000 * 10) / 10; i++; } // 999,999 -> 1M, not 1000K
  return `${out}${SUFFIX[i]}`;
}
export const exactStat = (v: unknown) => { const n = Number(String(v ?? "").replace(/[, ]/g, "")); return Number.isFinite(n) ? n.toLocaleString("en-US") : String(v); };
