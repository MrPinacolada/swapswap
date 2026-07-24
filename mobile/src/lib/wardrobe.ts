/**
 * Wardrobe (D-66) client helpers: the feature flag + the OWN category mapping.
 *
 * Flag mirrors the server WARDROBE_ENABLED (staged rollout). EXPO_PUBLIC_* is inlined at bundle
 * time — set EXPO_PUBLIC_WARDROBE_ENABLED=1 in mobile/.env and restart Metro with `-c`. When off,
 * the entry row + «В гардероб» action stay hidden (the backend routes 404 anyway).
 */
export const WARDROBE_ENABLED = process.env.EXPO_PUBLIC_WARDROBE_ENABLED === '1';

/** The coarse buckets a user tags an OWN garment with + browses by (wardrobe.md §7.5). Order = chip
 * order. The clothing buckets reuse real moderator group keys (TOPS/BOTTOMS/DRESSES/FOOTWEAR) so the
 * fit-gate / fashn category already understand them; OTHER is a deliberate sentinel (grab-bag, never
 * one of the 10 groups). «Платья» is split out of OTHER (owner) — for a female-skew audience dresses
 * are an emotionally-salient category and OTHER would otherwise become the largest bucket. */
export const WARDROBE_BUCKETS = ['TOPS', 'BOTTOMS', 'DRESSES', 'FOOTWEAR', 'OTHER'] as const;
export type WardrobeBucket = (typeof WARDROBE_BUCKETS)[number];

export const BUCKET_LABEL: Record<WardrobeBucket, string> = {
  TOPS: 'Верх',
  BOTTOMS: 'Низ',
  DRESSES: 'Платья',
  FOOTWEAR: 'Обувь',
  OTHER: 'Другое',
};

/**
 * Collapse a D-67 auto-detected group (one of the 10 moderator groups) to a browse/tag bucket, both
 * to PRE-HIGHLIGHT the add-chip AND to bin a garment into a wardrobe filter-chip. The stored
 * group_key keeps the fine 10-value when auto-detect is confident (so a coat/swimwear keeps its real
 * identity for look slots + try-on) — a manual chip tap overrides it down to the coarse bucket.
 * Unknown/absent → null (callers default to OTHER via `bucketOf`).
 */
export function collapseToBucket(group: string | null | undefined): WardrobeBucket | null {
  switch (group) {
    case 'TOPS':
    case 'OUTERWEAR': // no «верхняя одежда» chip → users reach for Верх (mirrors fashn tops mapping)
      return 'TOPS';
    case 'BOTTOMS':
      return 'BOTTOMS';
    case 'DRESSES':
      return 'DRESSES';
    case 'FOOTWEAR':
      return 'FOOTWEAR';
    case 'BAGS':
    case 'ACCESSORIES':
    case 'UNDERWEAR_HOME':
    case 'SWIMWEAR':
    case 'KIDS':
      return 'OTHER';
    default:
      return null;
  }
}

/** The wardrobe filter-chip bucket a garment falls into. `?? 'OTHER'` is REQUIRED — collapseToBucket
 * returns null for a null/legacy/unknown group_key, and those garments must still land somewhere or
 * they'd vanish from every chip and the counts wouldn't sum to the total. */
export function bucketOf(item: { group_key: string | null }): WardrobeBucket {
  return collapseToBucket(item.group_key) ?? 'OTHER';
}

/** §4.1 примерка образа: имена НАДЕВАЕМЫХ слотов, как их называет цепочка. OUTERWEAR — «верхний
 * слой» намеренно: склоняется чисто во всех фразах примерки («надеваем верхний слой»), в отличие
 * от «верхней одежды». Сами шаги и их порядок присылает сервер (LookTryOnAccepted.steps / WS). */
export const TRYON_SLOT_LABEL: Record<string, string> = {
  TOP: 'Верх',
  BOTTOM: 'Низ',
  DRESS: 'Платье',
  OUTERWEAR: 'Верхний слой',
  FOOTWEAR: 'Обувь', // в цепочке с 2026-07-24 (owner): последний шаг поверх аутфита
};

export function tryonSlotLabel(slot: string): string {
  return TRYON_SLOT_LABEL[slot] ?? slot;
}
