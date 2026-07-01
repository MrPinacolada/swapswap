/** RU plural for points: 1 балл · 2 балла · 5 баллов. */
export function pointsLabel(n: number): string {
  const abs = Math.abs(n) % 100;
  const last = abs % 10;
  let word = 'баллов';
  if (abs < 11 || abs > 14) {
    if (last === 1) word = 'балл';
    else if (last >= 2 && last <= 4) word = 'балла';
  }
  return `${n} ${word}`;
}

/** Signed points for ledger rows: +9 / −7. */
export function signedPoints(n: number): string {
  return n > 0 ? `+${n}` : `${n}`.replace('-', '−');
}

/** RU plural for deals: 1 сделка · 2 сделки · 5 сделок. Used in the «★ 4.8 · N сделок» trust line. */
export function dealsLabel(n: number): string {
  const abs = Math.abs(n) % 100;
  const last = abs % 10;
  let word = 'сделок';
  if (abs < 11 || abs > 14) {
    if (last === 1) word = 'сделка';
    else if (last >= 2 && last <= 4) word = 'сделки';
  }
  return `${n} ${word}`;
}

/** Compact reputation line for a trust profile (D-13/D-40). Below the D-13 floor (< 3 completed
 * deals) the numeric rating isn't meaningful and reads as a low score → show the neutral «Новый
 * участник» instead of «★ 4.0» (ux-gate: don't stigmatise newcomers). Used in the accept-card,
 * the deal header and the partner sheet so cold-start is framed identically everywhere. */
export function trustLine(rating: number, dealCount: number): string {
  if (dealCount < 3) return 'Новый участник';
  return `★ ${rating.toFixed(1)} · ${dealsLabel(dealCount)}`;
}
