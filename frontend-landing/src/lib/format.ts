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

/** RU-плюрал по трём формам: plural(1,'примерка','примерки','примерок'). */
export function plural(n: number, one: string, few: string, many: string): string {
  const abs = Math.abs(n) % 100
  const last = abs % 10
  if (abs >= 11 && abs <= 14) return many
  if (last === 1) return one
  if (last >= 2 && last <= 4) return few
  return many
}

/** Цена в рублях: 890 ₽ с неразрывным пробелом (в вёрстке не должно рвать строку). */
export function rub(n: number): string {
  return `${n.toLocaleString('ru-RU')} ₽`
}

/** Цена за единицу: 24,9 ₽ — RU-запятая, максимум один знак. */
export function perUnit(price: number, units: number): string {
  const v = price / units
  return `${v.toLocaleString('ru-RU', { maximumFractionDigits: 1 })} ₽`
}
