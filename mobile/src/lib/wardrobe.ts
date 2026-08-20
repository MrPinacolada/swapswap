/**
 * Wardrobe (D-66) client helpers: the feature flag + the OWN category mapping.
 *
 * Flag mirrors the server WARDROBE_ENABLED (staged rollout). EXPO_PUBLIC_* is inlined at bundle
 * time — set EXPO_PUBLIC_WARDROBE_ENABLED=1 in mobile/.env and restart Metro with `-c`. When off,
 * the entry row + «В гардероб» action stay hidden (the backend routes 404 anyway).
 */
import type { LookSlot } from '../types/wardrobe';

export const WARDROBE_ENABLED = process.env.EXPO_PUBLIC_WARDROBE_ENABLED === '1';

/** The coarse buckets a user tags an OWN garment with + browses by (wardrobe.md §7.5). Order = chip
 * order. The clothing buckets reuse real moderator group keys (TOPS/BOTTOMS/DRESSES/FOOTWEAR) so the
 * fit-gate / fashn category already understand them; OTHER is a deliberate sentinel (grab-bag, never
 * one of the 10 groups). «Платья» is split out of OTHER (owner) — for a female-skew audience dresses
 * are an emotionally-salient category and OTHER would otherwise become the largest bucket. */
export const WARDROBE_BUCKETS = ['TOPS', 'BOTTOMS', 'DRESSES', 'FOOTWEAR', 'OTHER'] as const;
export type WardrobeBucket = (typeof WARDROBE_BUCKETS)[number];

/** D-94: бакеты, которые предлагает ПИКЕР категории (owner 2026-08-15: «всего 4, без Другое») —
 * OTHER остаётся внутренним sentinel'ом: в него падает промах детекта, но выбрать его руками
 * нельзя; вместо него юзер заводит свою «полку». Фильтр-бирка «Другое» показывается только при
 * count > 0. */
export const WARDROBE_PICKER_BUCKETS = ['TOPS', 'BOTTOMS', 'DRESSES', 'FOOTWEAR'] as const;
export type WardrobePickerBucket = (typeof WARDROBE_PICKER_BUCKETS)[number];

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

/** The wardrobe bucket a garment falls into BY ITS GROUP. `?? 'OTHER'` is REQUIRED — collapseToBucket
 * returns null for a null/legacy/unknown group_key, and those garments must still land somewhere.
 * D-94: это только «групповая» половина категории — видимая категория вещи = кастомная полка
 * (custom_category_id) ?? этот бакет. Σ бакетов больше НЕ равна total: вещи на полках считаются
 * на полках, а бирка «Другое» скрыта при нуле — это осознанный слом старого инварианта, не баг. */
export function bucketOf(item: { group_key: string | null }): WardrobeBucket {
  return collapseToBucket(item.group_key) ?? 'OTHER';
}

/** D-96 (композер = шкафы юзера): производный боди-слот вещи из её group_key (нейродетект).
 * Композер больше не спрашивает слот у юзера — рулетки строятся из шкафов комода, слот выводится
 * отсюда. Ненадеваемое (сумки/аксессуары/бельё/купальники/детское/нераспознанное) — ACCESSORY:
 * в цепочку примерки не идёт (KIDS — owner-запрет D-57). BAGS тоже ACCESSORY, не BAG: серверный
 * BAG — одиночный слот, а ACCESSORY — открытый (мультивыбор до капа); сцена рисует их вместе.
 * Сама fashn-категория tryon-max определяется по фото — слот нужен порядку цепочки и откату v1.6. */
export function derivedSlot(group: string | null | undefined): LookSlot {
  switch (group) {
    case 'TOPS':
      return 'TOP';
    case 'OUTERWEAR':
      return 'OUTERWEAR';
    case 'BOTTOMS':
      return 'BOTTOM';
    case 'DRESSES':
      return 'DRESS';
    case 'FOOTWEAR':
      return 'FOOTWEAR';
    default:
      return 'ACCESSORY';
  }
}

/** Слоты, которые реально надеваются в цепочке примерки (§4.1, зеркало серверного _CHAIN_ORDER). */
export const WEARABLE_SLOTS: ReadonlySet<LookSlot> = new Set<LookSlot>([
  'TOP',
  'BOTTOM',
  'DRESS',
  'OUTERWEAR',
  'FOOTWEAR',
]);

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

// ── Что из «Сохранённого» можно снапшотить в гардероб ────────────────────────────────────────
// Единая точка правды для ОБОИХ экранов импорта (шторка вещи и сетка избранного). До этого
// правило было продублировано в двух компонентах разными формами, и одна из копий падала
// ОТКРЫТО: новое состояние с бэка не попадало ни в один список, плитка снова становилась
// тапаемой и мёртвой — ровно тот баг, который чинили (ревью правок 2026-08-20).
//
// Зеркалит `wardrobe_service.add_feed_item`: бэкенд принимает только ACTIVE-вещь не-владельца,
// а это в терминах избранного ровно `available`. Owner-ветка бэка («свою не-ACTIVE добавить
// нельзя, но видно») отсюда недостижима — самолайк режется на добавлении в избранное.
//
// Список ЗАПРЕЩЁННЫХ не заводим намеренно: allow-list падает ЗАКРЫТО. Появится новое состояние
// на бэке — кнопка просто не покажется, вместо того чтобы вести в 404.
const IMPORTABLE_FAVORITE_STATES: ReadonlySet<string> = new Set(['available']);

export function canImportFavorite(state: string): boolean {
  return IMPORTABLE_FAVORITE_STATES.has(state);
}

/** Почему вещь нельзя забрать в гардероб — короткой плашкой на плитке.
 *
 * Слова взяты из бейджей `FavoriteCard`, которые человек уже видит на той же вещи: ничего
 * нового о чужой вещи мы не раскрываем (это отдельно проверялось — H-1 закрывали на бэке,
 * открыть её в UI было бы обидно). `undefined` = состояние вообще не показываем в импорте.
 */
export function favoriteBlockedLabel(state: string): string | undefined {
  switch (state) {
    case 'reserved':
      return 'Забронирована';
    case 'paused':
      return 'Обновляется';
    case 'gone':
      return 'Уже ушла';
    default:
      return undefined;
  }
}
