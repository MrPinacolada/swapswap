/**
 * Единое избранное «вещи + товары» (D-0.36, спек 08-ui-final §2.3, экран 17): терпимый разбор
 * `GET /favorites/all`, конверт для старого `GET /favorites` и подписи строк товара. Без RN и
 * без сети, чтобы запереть тестом (`lib/__tests__/favoriteEntries.test.ts`); сами вызовы — в
 * `api/favorites.ts`.
 *
 * Зачем разбор, если есть типы: мобилка ездит по OTA независимо от бэка (`lib/shopApi`, та же
 * причина). Элемент без `kind`, с пустым `item`/`product` или с чужой формой выпадает из списка
 * целиком — пустая строка в избранном хуже, чем её отсутствие.
 */
import { formatRub } from './shopScreen';
import { parseProductCard } from './shopApi';
import type { FavoriteEntry, FavoriteItem, FavoriteProduct } from '../types/favorite';

type Raw = Record<string, unknown>;

const obj = (v: unknown): Raw => (v != null && typeof v === 'object' ? (v as Raw) : {});
const str = (v: unknown): string | null => (typeof v === 'string' ? v : null);
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const int = (v: unknown, fallback = 0): number => {
  const n = num(v);
  return n == null ? fallback : Math.round(n);
};

/** Сохранённый товар: карточка тем же разбором, что в ленте, плюс цена на момент сохранения.
 *  `price_drop` берём у сервера, но держим инвариант «только положительный» и здесь: он рисует
 *  чип, и отрицательное число превратилось бы в «Дешевле на −300 ₽». */
export function parseFavoriteProduct(raw: unknown): FavoriteProduct {
  const r = obj(raw);
  const card = parseProductCard(r);
  const currentPrice = num(r.current_price) == null ? card.price : int(r.current_price);
  const savedPrice = num(r.saved_price) == null ? currentPrice : int(r.saved_price);
  const drop = int(r.price_drop, 0);
  return {
    ...card,
    saved_price: savedPrice,
    current_price: currentPrice,
    price_drop: drop > 0 ? drop : null,
    sold_out: r.sold_out === true,
    // `seen` у старого бэка нет; «просмотрен» — безопасный дефолт: он ничего не зажигает.
    seen: r.seen !== false,
    // Шкаф 2.0, «Из магазинов» (волна 2): чипы категорий и «В образах · N».
    category_key: str(r.category_key) ?? null,
    looks_count: int(r.looks_count, 0),
  };
}

/**
 * `GET /favorites/all` → строки списка. Вещь пропускаем как есть (её форму читает тот же экран,
 * что и раньше: у `/favorites` парсера нет и не было), товар — через `parseFavoriteProduct`.
 * Порядок сервера сохраняем: он уже отсортирован по времени сохранения, новые первыми.
 */
export function parseFavoriteEntries(raw: unknown): FavoriteEntry[] {
  if (!Array.isArray(raw)) return [];
  const out: FavoriteEntry[] = [];
  for (const row of raw) {
    const r = obj(row);
    const kind = str(r.kind);
    const savedAt = str(r.saved_at) ?? '';
    if (kind === 'product') {
      if (r.product == null || typeof r.product !== 'object') continue;
      out.push({ kind: 'product', saved_at: savedAt, item: null, product: parseFavoriteProduct(r.product) });
      continue;
    }
    if (kind !== 'item') continue; // незнакомый вид строки: рисовать нечего
    const item = r.item;
    if (item == null || typeof item !== 'object' || num((item as Raw).item_id) == null) continue;
    out.push({ kind: 'item', saved_at: savedAt, item: item as unknown as FavoriteItem, product: null });
  }
  return out;
}

/** Конверт старого `GET /favorites` (флаг `SHOP_FEED` выключен): те же строки, только вещи.
 *  `saved_at` пустой — поля в старом ответе нет, а порядок уже серверный. */
export function itemEntries(items: readonly FavoriteItem[]): FavoriteEntry[] {
  return items.map((item) => ({ kind: 'item' as const, saved_at: '', item, product: null }));
}

/** Вещи из списка строк, в том же порядке: заявки, корешки и «в гардероб» работают с ними. */
export function entryItems(entries: readonly FavoriteEntry[] | null): FavoriteItem[] {
  return (entries ?? []).flatMap((e) => (e.kind === 'item' && e.item ? [e.item] : []));
}

/** Чип «Дешевле на 500 ₽» (D-0.25, без зачёркнутой цены); `null` — чипа нет. */
export function priceDropLabel(product: Pick<FavoriteProduct, 'price_drop'>): string | null {
  const drop = product.price_drop;
  return drop != null && drop > 0 ? `Дешевле на ${formatRub(drop)}` : null;
}

/** Штамп поверх кадра распроданного товара (грамматика штампов D-147). */
export const SOLD_OUT_STAMP = 'РАСПРОДАНО';
