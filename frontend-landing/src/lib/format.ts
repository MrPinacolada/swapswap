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
