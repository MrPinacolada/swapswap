/**
 * Гардероб «Образы · Вещи» (D-170): чистая часть — какой сегмент открыть и как подписать карточку
 * образа. Без RN, чтобы запереть тестом. Экран: `screens/wardrobe/WardrobeScreen`.
 *
 * Разбор и гейты: `docs/research/wardrobe-looks-first-2026-09-30/`.
 */
import type {
  LookItem,
  LookSlot,
  WardrobeCustomCategory,
  WardrobeItem,
} from '../types/wardrobe';
import { bucketOf, derivedSlot, WEARABLE_SLOTS } from './wardrobe';

export type WardrobeSegment = 'looks' | 'items';

/** Со скольких вещей в шкафу можно собрать образ руками: платье и туфли — уже образ. Вещи любого
 *  происхождения — свои, из Shop, из ленты: в конструкторе они равны. */
export const LOOK_MIN_ITEMS = 2;

/** Порядок надевания — тот же, что у колонны `LookStage` (D-98): платье, верх, низ, верхняя
 * одежда, обувь, мелочь. По нему подпись называет главные вещи первыми. */
export const LOOK_SLOT_ORDER: readonly LookSlot[] = [
  'DRESS',
  'TOP',
  'BOTTOM',
  'OUTERWEAR',
  'FOOTWEAR',
  'BAG',
  'ACCESSORY',
];

/** Слово на случай, когда у вещи нет названия или в нём одни прилагательные и бренды. */
const SLOT_NOUN: Record<LookSlot, string> = {
  TOP: 'верх',
  BOTTOM: 'низ',
  DRESS: 'платье',
  OUTERWEAR: 'верхняя одежда',
  FOOTWEAR: 'обувь',
  BAG: 'сумка',
  ACCESSORY: 'аксессуар',
};

/** Окончания прилагательных. Автоопределение называет вещь «Синие джинсы» (D-67), товары магазина
 * приходят «Футболка оверсайз с принтом»: существительное стоит где угодно, но не за прилагательным
 * оно почти всегда первое кириллическое слово. */
const ADJECTIVE_END = /(ый|ий|ой|ая|яя|ое|ее|ые|ие|ого|его)$/i;
const CYRILLIC_WORD = /^[а-яё]+(-[а-яё]+)*$/i;

/** Как назвать вещь в подписи образа одним словом, со строчной буквы. */
export function lookItemNoun(li: Pick<LookItem, 'slot'> & { item: { title: string | null } }): string {
  const words = (li.item.title ?? '')
    .split(/[\s,.;:()«»"/]+/)
    .filter((w) => CYRILLIC_WORD.test(w));
  const noun = words.find((w) => !ADJECTIVE_END.test(w));
  return (noun ?? SLOT_NOUN[li.slot]).toLowerCase();
}

/** Вещи образа в порядке надевания; внутри слота — как пришли. */
export function sortLookItems<T extends Pick<LookItem, 'slot'>>(items: readonly T[]): T[] {
  return LOOK_SLOT_ORDER.flatMap((slot) => items.filter((li) => li.slot === slot));
}

// ── Конструктор: вещи образа по шкафам комода (D-96) ───────────────────────────────────────────

/** Чем вещь определяет свой шкаф в конструкторе: полка важнее группы. */
export type DrawerItem = Pick<WardrobeItem, 'id' | 'group_key' | 'custom_category_id'>;

/** Шкаф вещи = полка ?? бакет — та же «видимая категория», что и в комоде (D-94). */
export function drawerKeyOf(it: DrawerItem): string {
  return it.custom_category_id != null ? `c${it.custom_category_id}` : bucketOf(it);
}

/** Шкафы, которые рендерятся чипами-мультиселектом (ни одной надеваемой вещи): «Другое» всегда
 * (его содержимое — SWIMWEAR/бельё/детское/нераспознанное → ACCESSORY) и полки без body-вещей. */
export function chipDrawerKeys(
  wardrobe: readonly DrawerItem[],
  customs: readonly Pick<WardrobeCustomCategory, 'id'>[],
): Set<string> {
  const wearableShelves = new Set<number>();
  for (const it of wardrobe) {
    if (it.custom_category_id != null && WEARABLE_SLOTS.has(derivedSlot(it.group_key)))
      wearableShelves.add(it.custom_category_id);
  }
  const keys = new Set<string>(['OTHER']);
  for (const c of customs) if (!wearableShelves.has(c.id)) keys.add(`c${c.id}`);
  return keys;
}

export interface LookItemsByDrawer<T extends DrawerItem> {
  /** Рулетки: одна вещь на шкаф, первая по порядку образа. */
  picks: Map<string, T>;
  /** Порядок свежести выбора (конфликт-резолв): как шкафы встретились в образе. */
  order: string[];
  /** Чип-шкафы: мультиселект. */
  acc: T[];
  /** Вторая и дальше вещь того же рулеточного шкафа (легаси-луки со стопкой): carryover. */
  carryover: T[];
}

/**
 * Восстановление выбора конструктора по вещам образа: чип-шкаф → мультиселект, рулетка → первая
 * вещь шкафа становится позицией, остальные — carryover.
 *
 * Чистая и повторяемая: конструктор зовёт её и при открытии образа, и каждый раз, когда шкаф
 * перечитан, пока вещи готовятся после «Примерить в гардеробе» (владелец 08.10): у вещи к тому
 * моменту меняются и кадр (вырезка, пэкшот), и может смениться шкаф, а выбор, снятый один раз при
 * открытии, держал бы на доске старые копии с сырыми кадрами.
 */
export function groupLookItems<T extends DrawerItem>(
  items: readonly T[],
  chipKeys: ReadonlySet<string>,
): LookItemsByDrawer<T> {
  const picks = new Map<string, T>();
  const order: string[] = [];
  const acc: T[] = [];
  const carryover: T[] = [];
  for (const it of items) {
    const key = drawerKeyOf(it);
    if (chipKeys.has(key)) acc.push(it);
    else if (!picks.has(key)) {
      picks.set(key, it);
      order.push(key);
    } else carryover.push(it);
  }
  return { picks, order, acc, carryover };
}
