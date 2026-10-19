/** Время шага и до ответа — бакетом, без миллисекунд (сервер: `analytics._T_BUCKET`). */
export type TBucket = 'lt5' | '5_15' | '15_30' | '30_60' | 'gt60';

export function tBucket(ms: number): TBucket {
  const s = ms / 1000;
  if (s < 5) return 'lt5';
  if (s < 15) return '5_15';
  if (s < 30) return '15_30';
  if (s < 60) return '30_60';
  return 'gt60';
}
