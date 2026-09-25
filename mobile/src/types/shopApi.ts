/**
 * SWAP Shop (D-0.36): TS-зеркало `backend/app/schemas/shop.py` + ручек избранного и позиции
 * ленты из `schemas/favorite.py` / `schemas/user.py`. Бэк — источник правды контракта, здесь
 * только копия. Инварианты те же, что в схемах:
 * - только финальная цена, `old_price` наружу не выходит (D-0.25);
 * - у товаров нет ни `price_points`, ни `state`: баллы и сделки их не касаются;
 * - деньги — целые рубли.
 *
 * Карточка товара, её фото, магазин и статус живут в `types/shop.ts` (единственное место типа
 * `ShopProductCard`); здесь они реэкспортированы, чтобы типы API ниже наследовали от того же.
 */

import type { ShopProductCard, ShopStoreBrief } from './shop';

export type { ShopPicture, ShopProductCard, ShopProductStatus, ShopStoreBrief } from './shop';

export type ShopPosition = 'main' | 'kids';

export interface ShopSku {
  id: number;
  size_label: string;
  /** Наша шкала (D-52); null = метка не распознана, показываем `size_label` как есть. */
  size: string | null;
  /** Остаток по фиду; null = сеть не отдаёт, считаем «в наличии». */
  stock: number | null;
  price: number | null;
}

export interface ShopProductAttrs {
  materials: string[];
  season: string | null;
  color: string | null;
  /** Все цвета склеенной карточки (D-0.38): у Ostin вариант цвета это отдельный оффер, и одна
   *  футболка в семи цветах — одна карточка. Один цвет или пусто — строки «Цвета» на экране нет. */
  colors: string[];
}

export interface ShopStoreDetailBrief extends ShopStoreBrief {
  legal_name: string | null;
  inn: string | null;
  site_url: string | null;
  conditions_text: string | null;
}

export interface ShopProductDetail extends Omit<ShopProductCard, 'store'> {
  skus: ShopSku[];
  vendor: string | null;
  attrs: ShopProductAttrs;
  /** Описание товара из фида. Есть только у магазинов, которые его отдают (Love Republic);
   *  у остальных null, и блока на экране нет. */
  description: string | null;
  /** Готовая строка «Реклама · <рекламодатель>» от магазина; иначе собираем сами (D-0.31). */
  ad_mark_text: string | null;
  erid: string | null;
  store: ShopStoreDetailBrief;
  /** Хост сайта магазина («finn-flare.ru») — подпись под кнопкой, куда уйдёт человек. */
  destination_host: string | null;
}

export interface ShopStoreRead {
  id: number;
  name: string;
  legal_name: string | null;
  inn: string | null;
  site_url: string | null;
  /** Широкий логотип из сети (240×80 pt, поля срезаны, D-0.45) для шапки экрана магазина; null,
   *  пока не сделан → буква имени. Единственный логотип магазина в приложении. */
  logo_wide_url: string | null;
  conditions_text: string | null;
  ad_mark_text: string | null;
  cities: string[];
  products_count: number;
  items: ShopProductCard[];
  next_cursor: string | null;
}

export interface ShopFilterCategory {
  key: string;
  name: string;
  count: number;
  /** D-44: тип-группа атомика (BOTTOMS, FOOTWEAR…) — по ней шторка складывает строки групп.
   *  Русское имя группы берётся из `GET /categories`, второй копии словаря тут нет.
   *  null = группы нет (легаси-строка каталога) или отвечает бэк до этой правки. */
  group_key: string | null;
}

export interface ShopFilterSize {
  key: string;
  label: string;
  count: number;
}

export interface ShopFilterStore {
  id: number;
  name: string;
  count: number;
}

export interface ShopFilters {
  categories: ShopFilterCategory[];
  sizes: ShopFilterSize[];
  /** Пресеты «до N ₽»; «любая» = без ограничения. */
  price_presets: number[];
  stores: ShopFilterStore[];
  /** Есть ли смысл показывать тумблер: false — ни одного товара под ним. */
  only: { discount: boolean; my_size: boolean };
}

export interface ShopFeedPage {
  items: ShopProductCard[];
  /** Непрозрачная строка; null = колода кончилась. */
  next_cursor: string | null;
}

export interface ShopOutResponse {
  url: string;
}

export interface ShopFavoriteResponse {
  /** Сколько сохранённых ещё не просмотрено во вкладке — счётчик на сердце (D-0.21). */
  unseen_count: number;
}

/**
 * D-0.47: ответ `POST`/`DELETE /shop/products/{id}/wardrobe` — СОСТОЯНИЕ, а не событие. Обе ручки
 * идемпотентны, повтор обязан вернуть ту же картинку, что первый вызов.
 *
 * `wardrobe_item_id` нужен, чтобы открыть вещь в шкафу сразу; карточки вещи здесь нет намеренно —
 * её форма живёт в контракте гардероба, и вторая копия разъехалась бы с первой.
 */
export interface ShopWardrobeResponse {
  in_wardrobe: boolean;
  wardrobe_item_id: number | null;
}

/**
 * Откуда человек пришёл на экран товара, когда нажал «В гардероб» (владелец 22.09: «откуда
 * нажали — лента / избранное / экран товара»). Едет телом `POST /shop/products/{id}/wardrobe`
 * (`ShopWardrobeIn.entry` на бэке, закрытый набор) и дальше в событие `wardrobe_item_added`.
 * Само добавление живёт только на экране товара, поэтому «откуда нажали» = откуда экран открыт.
 */
export type ShopWardrobeEntry = 'feed' | 'favorites' | 'store' | 'wardrobe';

export interface FavoritesUnseen {
  count: number;
}

/** Параметры колоды `GET /shop/feed` — то, что выбирает шторка фильтров (15). */
export interface ShopFeedQuery {
  position: ShopPosition;
  cursor?: string | null;
  limit?: number;
  categories?: string[];
  sizes?: string[];
  price_max?: number | null;
  stores?: number[];
  discount?: boolean;
}

/** `FeedPositionRead` / `FeedPositionIn` бэка. */
export type ServerFeedPosition = 'main' | 'kids' | 'free';

/** Разовые подсказки (`POST /users/me/hints/{hint}/seen`). */
export type UserHint = 'shop_switcher' | 'free_disc';
