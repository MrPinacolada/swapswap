/**
 * Шкаф 2.0 (`11-wave2-spec.md` шаг 2, холст `Wardrobe*`): подписи, метки полки и чипы — чистые
 * функции под jest. Ступень и блоки решает сервер (`GET /wardrobe/home`), здесь только слова.
 */
import { bucketOf, BUCKET_LABEL, type WardrobeBucket } from './wardrobe';
import { pluralRu } from './format';
import type { Look, WardrobeItem } from '../types/wardrobe';

const MONTH_SHORT = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
const MONTH_GEN = [
  'января',
  'февраля',
  'марта',
  'апреля',
  'мая',
  'июня',
  'июля',
  'августа',
  'сентября',
  'октября',
  'ноября',
  'декабря',
];

function cap(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Подпись под «Шкаф»: «1 образ · своих вещей пока нет», «2 образа · 2 вещи», «4 образа · 12 вещей».
 *  «вещей» — только свои (README §17 п. 3). */
export function headerLine(looks: number, own: number): string {
  const looksPart =
    looks > 0 ? `${looks} ${pluralRu(looks, 'образ', 'образа', 'образов')}` : 'образов пока нет';
  const ownPart = own > 0 ? `${own} ${pluralRu(own, 'вещь', 'вещи', 'вещей')}` : 'своих вещей пока нет';
  return cap(`${looksPart} · ${ownPart}`);
}

function dayKey(d: Date): string {
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
}

/** Дата образа на полке: время «Нравится» у копии, создания — у собранного. */
export function lookDate(look: Pick<Look, 'liked_at' | 'created_at'>): Date | null {
  const raw = look.liked_at ?? look.created_at;
  if (!raw) return null;
  const d = new Date(raw);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** Метка карточки на полке (холст): образ входа — «Новый», «Нравится» сегодня — «Сегодня»,
 *  иначе дата «14 окт». */
export function shelfLabel(look: Pick<Look, 'kind' | 'liked_at' | 'created_at'>, now: Date): string | null {
  if (look.kind === 'onboarding') return 'Новый';
  const d = lookDate(look);
  if (!d) return null;
  if (dayKey(d) === dayKey(now)) return 'Сегодня';
  return `${d.getDate()} ${MONTH_SHORT[d.getMonth()]}`;
}

/** Низ кадра карточки образа (11г): «Понравился 21 октября» / «Собран 9 октября» / «Примерка
 *  21 октября» (фоновая примерка вещи, волна 3). */
export function originLine(look: Pick<Look, 'origin' | 'liked_at' | 'created_at'>): string | null {
  const d = lookDate(look);
  if (!d || !look.origin) return null;
  const date = `${d.getDate()} ${MONTH_GEN[d.getMonth()]}`;
  if (look.origin === 'tryon') return `Примерка ${date}`;
  return look.origin === 'liked' ? `Понравился ${date}` : `Собран ${date}`;
}

export interface Chip<K extends string> {
  key: K | 'ALL';
  label: string;
  count: number;
}

/** Порядок чипов «Мои» по холсту: Все · Верх · Низ · Платья · Верхняя одежда · Обувь (· Другое). */
const OWN_ORDER: WardrobeBucket[] = ['TOPS', 'BOTTOMS', 'DRESSES', 'OUTERWEAR', 'FOOTWEAR', 'OTHER'];

/** Чипы половины «Мои» с числами; пустые группы не показываем. `allCount` — число своих вещей
 *  с сервера (то же, что на вкладке), пока список загружен не целиком: «Все» не должно показывать
 *  размер страницы. Группы — по загруженным: серверные `counts` считают весь Шкаф вместе со
 *  снимками и товарами магазинов (tester 20.10). */
export function ownChips(items: Pick<WardrobeItem, 'group_key'>[], allCount?: number): Chip<WardrobeBucket>[] {
  const counts = new Map<WardrobeBucket, number>();
  for (const it of items) {
    const b = bucketOf(it);
    counts.set(b, (counts.get(b) ?? 0) + 1);
  }
  return [
    { key: 'ALL', label: 'Все', count: allCount ?? items.length },
    ...OWN_ORDER.filter((b) => (counts.get(b) ?? 0) > 0).map((b) => ({
      key: b,
      label: BUCKET_LABEL[b],
      count: counts.get(b) ?? 0,
    })),
  ];
}

export type ShopGroup = 'TOPS' | 'BOTTOMS' | 'DRESSES' | 'OUTERWEAR' | 'FOOTWEAR' | 'BAGS' | 'ACCESSORIES';
const SHOP_ORDER: ShopGroup[] = ['TOPS', 'BOTTOMS', 'DRESSES', 'OUTERWEAR', 'FOOTWEAR', 'BAGS', 'ACCESSORIES'];
const SHOP_LABEL: Record<ShopGroup, string> = {
  TOPS: 'Верх',
  BOTTOMS: 'Низ',
  DRESSES: 'Платья',
  OUTERWEAR: 'Верхняя одежда',
  FOOTWEAR: 'Обувь',
  BAGS: 'Сумки',
  ACCESSORIES: 'Аксессуары',
};

/** Чипы половины «Из магазинов» (11о): «Все 50 · Верх 18 · … · Сумки 5»; раскупленное не считается
 *  — оно внизу свёрнутой строкой. */
export function shopChips(products: { group_key: string | null; sold_out: boolean }[]): Chip<ShopGroup>[] {
  const live = products.filter((p) => !p.sold_out);
  const counts = new Map<string, number>();
  for (const p of live) counts.set(p.group_key ?? '', (counts.get(p.group_key ?? '') ?? 0) + 1);
  return [
    { key: 'ALL', label: 'Все', count: live.length },
    ...SHOP_ORDER.filter((g) => (counts.get(g) ?? 0) > 0).map((g) => ({
      key: g,
      label: SHOP_LABEL[g],
      count: counts.get(g) ?? 0,
    })),
  ];
}

/** «Ещё одна своя вещь» / места первого образа: на плитке подпись в две строки, как на холсте
 *  («Сними свой / свитер»): последнее слово — второй строкой. */
export function twoLineLabel(label: string): string {
  const i = label.lastIndexOf(' ');
  return i > 0 ? `${label.slice(0, i)}\n${label.slice(i + 1)}` : label;
}

/** Пэкшот ещё делается, и показывать надо лоадер, а не сырой снимок (владелец 29.10, 04.11). Сбой
 *  (FAILED) и выбранный вручную «Оригинал» показывают снимок как есть. */
export function isPackshotPending(item: Pick<WardrobeItem, 'bg_status' | 'display_mode'>): boolean {
  return item.bg_status === 'PENDING' && item.display_mode === 'AUTO';
}
