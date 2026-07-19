/** RU plural for points: 1 балл · 2 балла · 5 баллов.
 *  Ручное зеркало mobile/src/lib/format.ts (no-shared-package: правим обе стороны). */
export function pointsLabel(n: number): string {
  const abs = Math.abs(n) % 100
  const last = abs % 10
  let word = 'баллов'
  if (abs < 11 || abs > 14) {
    if (last === 1) word = 'балл'
    else if (last >= 2 && last <= 4) word = 'балла'
  }
  return `${n} ${word}`
}
