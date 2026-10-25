/**
 * Wardrobe (D-66) client helpers: the OWN category mapping, try-on chain order, import rows.
 */
import type { FavoriteEntry } from '../types/favorite';
import type { LookSlot } from '../types/wardrobe';

/** The coarse buckets a user tags an OWN garment with + browses by (wardrobe.md §7.5). Order = row
 * order in the picker. The clothing buckets reuse real moderator group keys so the fit-gate / fashn
 * category already understand them; OTHER is a deliberate sentinel (grab-bag, never one of the 10
 * groups). «Платья» is split out of OTHER (owner) — for a female-skew audience dresses are an
 * emotionally-salient category and OTHER would otherwise become the largest bucket.
 *
 * OUTERWEAR добавлена 2026-08-25 (owner). До этого её тут не было, и верхняя одежда схлопывалась в
 * «Верх» — а вместе с ней схлопывался и `group_key` в БД. Погодная сортировка (D-116) ключуется на
 * `group_key`: кривая OUTERWEAR даёт при +35 пять баллов, кривая TOPS — 66. То есть пуховик,
 * отмеченный руками, оставался уместным в жару, и §5 п.1 («кардиган при +30») воспроизводился не
 * ошибкой фильтра, а дырой в таксономии ВВОДА. Никакой точностью таблицы порогов это не лечится. */
export const WARDROBE_BUCKETS = [
  'TOPS',
  'OUTERWEAR',
  'BOTTOMS',
  'DRESSES',
  'FOOTWEAR',
  'OTHER',
] as const;
export type WardrobeBucket = (typeof WARDROBE_BUCKETS)[number];

/** D-94: бакеты, которые предлагает ПИКЕР категории (owner 2026-08-15: «всего 4, без Другое») —
 * OTHER остаётся внутренним sentinel'ом: в него падает промах детекта, но выбрать его руками
 * нельзя; вместо него юзер заводит свою «полку». Фильтр-бирка «Другое» показывается только при
 * count > 0. */
export const WARDROBE_PICKER_BUCKETS = [
  'TOPS',
  // Сразу за «Верхом» намеренно: именно туда люди тянулись за пальто, пока своей строки не было.
  'OUTERWEAR',
  'BOTTOMS',
  'DRESSES',
  'FOOTWEAR',
] as const;
export type WardrobePickerBucket = (typeof WARDROBE_PICKER_BUCKETS)[number];

export const BUCKET_LABEL: Record<WardrobeBucket, string> = {
  TOPS: 'Верх',
  OUTERWEAR: 'Верхняя одежда',
  BOTTOMS: 'Низ',
  DRESSES: 'Платья',
  FOOTWEAR: 'Обувь',
  OTHER: 'Другое',
};

/**
 * Collapse a D-67 auto-detected group (one of the 10 moderator groups) to a browse/tag bucket, both
 * to PRE-SELECT the picker row AND to bin a garment into a wardrobe filter-tag. The stored group_key
 * keeps the fine 10-value when auto-detect is confident (so swimwear keeps its real identity for
 * look slots + try-on) — picking a row by hand overrides it down to the coarse bucket.
 * Unknown/absent → null (callers default to OTHER via `bucketOf`).
 *
 * ⚠️ Этот override и есть то место, где данные портятся АКТИВНО: зрение распознало пуховик как
 * OUTERWEAR, человек открыл список уточнить — и правильный ответ затирается выбранной строкой.
 * Пока строки «Верхняя одежда» не существовало, затиралось в TOPS всегда. Поэтому список обязан
 * покрывать все группы, которые двигают погодную оценку; новая группа без своей строки здесь =
 * тихая порча group_key (см. комментарий у WARDROBE_BUCKETS).
 */
export function collapseToBucket(group: string | null | undefined): WardrobeBucket | null {
  switch (group) {
    case 'TOPS':
      return 'TOPS';
    case 'OUTERWEAR':
      return 'OUTERWEAR';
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

/** Зеркало серверного `look_tryon._CHAIN_ORDER` — порядок шагов примерки «от тела наружу».
 * ДЕРЖАТЬ В СИНХРОНЕ с бэком: превью шагов в шторке примерки строится здесь, а исполняет их
 * воркер по своему списку; разъезд = юзеру показали не тот порядок (BA-гейт D-98).
 * D-98: DRESS ПОСЛЕ TOP — платье надевается поверх верха/низа.
 * SWAP 2.0, волна 0 (07-wave0-spec §2.1): обувь из цепочки вынесена — шаг обуви стоил вызов fashn
 * и почти не читался на кадре. Обувь в образе остаётся, просто не рисуется на ней. */
export const TRYON_CHAIN_ORDER: readonly LookSlot[] = ['BOTTOM', 'TOP', 'DRESS', 'OUTERWEAR'];

/** Зеркало серверного `wardrobe_tryon_chain_max_garments` (config.py) — сервер авторитетен
 * (422 look_tryon_too_many), клиент лишь предупреждает заранее, чтобы тап по «Примерить» не
 * упирался в отказ. Волна 0 SWAP 2.0: 4 → 3 вместе с выносом обуви из цепочки. */
export const TRYON_CHAIN_MAX = 3;

/** Надеваемые слоты конструктора образа: шкафы с ними идут рулетками, а не чипами (§4.1).
 * Не путать с цепочкой примерки: с волны 0 SWAP 2.0 обувь в ней не рисуется (CHAIN_ORDER в
 * LookComposerScreen), а в конструкторе остаётся надеваемой вещью образа. */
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
  // Была в цепочке с 2026-07-24 по волну 0 SWAP 2.0; имя держим для шагов, принятых до выката.
  FOOTWEAR: 'Обувь',
};

export function tryonSlotLabel(slot: string): string {
  return TRYON_SLOT_LABEL[slot] ?? slot;
}

// ── Что из сохранённых товаров можно положить в Шкаф ─────────────────────────────────────────

/**
 * Строка «из сохранённого» для Шкафа (владелец 28.09): товар попадает в список, только пока его
 * реально можно положить в шкаф — распроданный бэк не примет (422 `sold_out`), снятый или из
 * выключенного магазина — 404.
 */
export interface FavoriteImportRow {
  key: string;
  id: number;
  title: string;
  photos: string[];
  in_wardrobe?: boolean;
}

export function favoriteImportRows(entries: readonly FavoriteEntry[]): FavoriteImportRow[] {
  const rows: FavoriteImportRow[] = [];
  for (const { product: p } of entries) {
    if (p.sold_out || p.status !== 'ACTIVE') continue;
    rows.push({ key: `p:${p.id}`, id: p.id, title: p.title, photos: p.pictures, in_wardrobe: p.in_wardrobe });
  }
  return rows;
}

/**
 * B-89: что предлагается положить в Шкаф — с кадром и ЕЩЁ НЕ снятое в шкаф. `in_wardrobe !== true`,
 * а не `!in_wardrobe`: поле необязательное, и `undefined` значит «сервер не сказал», а не «нет».
 */
export function favoriteImportCandidates(rows: readonly FavoriteImportRow[]): FavoriteImportRow[] {
  return rows.filter((r) => r.photos.length > 0 && r.in_wardrobe !== true);
}
