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
