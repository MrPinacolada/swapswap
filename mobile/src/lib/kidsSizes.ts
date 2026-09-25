/**
 * M7 (план ленты 25.09): рост и размер обуви ребёнка в детской ленте Даром переживают холодный
 * старт и смену режима. Раньше слайдеры сбрасывались при каждом выходе из Kids и на каждом
 * запуске, а сам режим Kids сохранялся — мама каждый раз заново двигала рост.
 *
 * Здесь чистые правила: как список кодов пишется на диск и читается обратно, и как коды
 * разворачиваются в положения range-слайдеров шторки. Хранит `store/kidsSizes`.
 */
import type { SizeOption } from '../types/category';

/** Ключ на диске. Коды размеров — не ПД: это ярлыки шкал каталога («110», «27»). */
export const KIDS_SIZES_KEY = 'swap.feed.kidsSizes';

/** Потолок кодов: две детские шкалы вместе короче. Больше — мусор, а не выбор. */
const MAX_CODES = 64;

/** Диск → коды. Всё, что не массив строк (битая запись, чужой формат), читается как «любой». */
export function parseKidsSizes(raw: string | null): string[] {
  if (raw == null) return [];
  try {
    const v: unknown = JSON.parse(raw);
    if (!Array.isArray(v)) return [];
    const codes = v.filter((c): c is string => typeof c === 'string' && c.length > 0);
    return codes.length > MAX_CODES ? [] : [...new Set(codes)];
  } catch {
    return [];
  }
}

export function serializeKidsSizes(codes: readonly string[]): string {
  return JSON.stringify([...new Set(codes)].slice(0, MAX_CODES));
}

/**
 * Коды → положения слайдеров `[lo, hi]` по каждой шкале (индексы опций). Шкала без выбранных
 * кодов в ответ не попадает: у шторки это «полный диапазон», то есть «любой».
 */
export function rangesFromSizes(
  sizeScales: Record<string, readonly SizeOption[]>,
  codes: readonly string[],
): Record<string, [number, number]> {
  const ranges: Record<string, [number, number]> = {};
  for (const [scale, opts] of Object.entries(sizeScales)) {
    const idxs = opts.map((o, i) => (codes.includes(o.code) ? i : -1)).filter((i) => i >= 0);
    if (idxs.length > 0) ranges[scale] = [Math.min(...idxs), Math.max(...idxs)];
  }
  return ranges;
}
