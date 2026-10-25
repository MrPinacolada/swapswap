import type { ShopProductCard } from './shop';

// ── D-0.36: сохранённые товары (08-ui-final §2.3) ──────────────────────────────────────────────

/**
 * Сохранённый товар: зеркало `FavoriteProductRead` бэка (`schemas/favorite.py`). Карточка та же,
 * что в ленте (`ShopProductCard`), плюс цена на момент сохранения.
 *
 * `price_drop` = `saved_price − current_price`, и только когда он положительный: чип «Дешевле на
 * N ₽» без зачёркнутой цены (D-0.25 — зачёркнутой цене на экране взяться неоткуда). `sold_out` —
 * товара нет в фиде два снятия подряд или магазин выключен: строка остаётся со штампом
 * «РАСПРОДАНО», кнопка «Смотреть» гаснет, мусорка работает. `seen = false` — товар ещё входил в
 * счётчик на сердце до `POST /favorites/seen`.
 */
export interface FavoriteProduct extends ShopProductCard {
  saved_price: number;
  current_price: number;
  price_drop: number | null;
  sold_out: boolean;
  seen: boolean;
  /** Шкаф 2.0, «Из магазинов» (волна 2): атомик для чипов и «В образах · N». Старый бэк не шлёт. */
  category_key?: string | null;
  looks_count?: number;
}

/** Элемент `GET /favorites/all` (`FavoriteEntryRead`): сохранённый товар. Порядок — по `saved_at`,
 *  новые первыми. */
export interface FavoriteEntry {
  kind: 'product';
  /** ISO-8601 от бэка. */
  saved_at: string;
  product: FavoriteProduct;
}
