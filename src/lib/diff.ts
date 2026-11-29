/** Character-level LCS diff used to highlight drift against the Aadhaar anchor. */
export interface Seg { text: string; kind: "same" | "add" | "del" }

export function charDiff(anchor: string, other: string): { anchor: Seg[]; other: Seg[] } {
  const a = anchor, b = other;
  const n = a.length, m = b.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const A: Seg[] = [], B: Seg[] = [];
  const push = (arr: Seg[], ch: string, kind: Seg["kind"]) => {
    const last = arr[arr.length - 1];
    if (last && last.kind === kind) last.text += ch;
    else arr.push({ text: ch, kind });
  };
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { push(A, a[i], "same"); push(B, b[j], "same"); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { push(A, a[i], "del"); i++; }
    else { push(B, b[j], "add"); j++; }
  }
  while (i < n) push(A, a[i++], "del");
  while (j < m) push(B, b[j++], "add");
  return { anchor: A, other: B };
}

export const inr = (n: number | null | undefined) =>
  n == null ? "—" : "₹" + Math.round(n).toLocaleString("en-IN");
