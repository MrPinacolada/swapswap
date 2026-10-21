/**
 * SWAP Shop (D-0.36, спек 08-ui-final §1.5): лента товаров магазинов-партнёров, карточка,
 * магазин, фильтры, сохранить/скрыть, уход к магазину, счётчик непросмотренного.
 *
 * Все ручки за `SHOP_FEED_ENABLED` на бэке (выключен → 404) и за `SHOP_FEED` в мобилке: пока
 * флаг выключен, этот модуль никто не вызывает (`lib/shopFeed.ts`). Ответы проходят через
 * терпимый разбор `lib/shopApi` — OTA и деплой бэка едут независимо.
 */
import {
  buildShopFeedQuery,
  buildShopFiltersQuery,
  parseFeedExplore,
  parseFeedReasons,
  parseFeedPage,
  parseFilters,
  parseProductDetail,
  parseSearchParsed,
  parseShopLookCard,
  parsePostLook,
  parseShopMissed,
  parseStoreRead,
  parseUnseenCount,
  parseWardrobeToggle,
  searchHeaders,
} from '../lib/shopApi';
import type {
  PostLook,
  ShopCardReason,
  ShopFeedPage,
  ShopFeedQuery,
  ShopFilters,
  ShopOutResponse,
  ShopPosition,
  ShopProductDetail,
  ShopLookCard,
  ShopMissed,
  ShopSearchParsed,
  ShopStoreRead,
  ShopOutEntry,
  ShopWardrobeEntry,
  ShopWardrobeResponse,
} from '../types/shopApi';
import { postLookApplyBody } from '../lib/postLook';
import { SHOP_FEED } from '../lib/shopFeed';
import { api } from './client';
import type { SwipeSignals } from './swipes';

/**
 * S-LOG (план ленты 25.09): довесок к решению по карточке Shop — сердце, снятие сердца, скип,
 * «в гардероб». Имена и границы — ровно как у свайпа Даром (`SwipeSignals`, серверная
 * `SwipeSignalIn`), плюс `explore`: карточка была ε-пином. Всё необязательное: старый бэк тело
 * этих ручек не читает, новый пишет строку журнала только при включённом сборе сигналов.
 * Ухода к магазину здесь нет и не будет (M-1/D-60): уход живёт в `shop_out_intents`.
 */
export interface ShopDecisionSignals extends SwipeSignals {
  explore?: boolean | null;
  // Вертикальная лента 2.0 (волна 2, 5.1 п. 1): у всех решений, у сердца тоже.
  ui?: 'deck' | 'vertical';
  // Волна 3: `style` — «В твоём направлении», `tryon` — готовая примерка вставкой (13е′).
  source?: 'feed' | 'search' | 'similar' | 'missing' | 'look' | 'saved' | 'style' | 'tryon';
  gesture?: 'scroll' | 'dismiss' | 'button' | 'double_tap';
  view_ms_total?: number | null;
  returns?: number | null;
  exit?: 'drag' | 'flick' | 'inertia' | null;
  exit_v?: number | null;
  reason_kind?: 'look_gap' | 'anchor' | null;
  /** Поиск (02.10): какие признаки зафиксировал активный запрос в момент решения (`atom`,
   *  `color1`, `print`, …, `lib/shopSearch.fixedFeatures`). Профиль такому решению эти признаки
   *  не кредитует: их несёт сам запрос, один раз (правило против петли). */
  fixed?: string[];
}

/** Тело POST/DELETE решения: без сигналов тела нет вовсе, как у прежнего клиента. */
function decisionBody(
  signals?: ShopDecisionSignals & { filtered?: boolean },
): { body?: string } {
  return signals ? { body: JSON.stringify(signals) } : {};
}

/** Страница колоды плюс служебные пометки выдачи (S-LOG: ε-пины), которых нет в карточке. */
export interface ShopFeedPageRead extends ShopFeedPage {
  explore: ReadonlyMap<number, boolean>;
  /** Волна 2: строка «почему» по карточкам. */
  reasons: ReadonlyMap<number, ShopCardReason>;
}

/** Строка `shop_views` (волна 2, 5.1 п. 6): показ без строки решения. */
export interface ShopViewRow {
  product_id: number;
  session_seq?: number | null;
  visible_ms?: number | null;
  gesture?: 'scroll' | null;
  returns?: number | null;
  ui: 'vertical';
  explore?: boolean | null;
  page?: number | null;
  source?: ShopDecisionSignals['source'];
  reason_kind?: ShopDecisionSignals['reason_kind'];
  exit_v?: number | null;
}

/** Пакет просмотров раз в страницу, не больше 50 строк (сервер режет больше 422). */
export function postShopViews(views: ShopViewRow[]): Promise<void> {
  return api<unknown>('/shop/views', {
    method: 'POST',
    body: JSON.stringify({ views: views.slice(0, 50) }),
  }).then(() => undefined);
}

/** Колода `GET /shop/feed`: только `active` товары ветки по позиции, без скрытых и сохранённых,
 * cursor-пагинация (`next_cursor: null` = колода кончилась). */
export function getShopFeed(q: ShopFeedQuery): Promise<ShopFeedPageRead> {
  return api<unknown>(`/shop/feed?${buildShopFeedQuery(q)}`, { headers: searchHeaders(q.q) }).then((raw) => ({
    ...parseFeedPage(raw),
    explore: parseFeedExplore(raw),
    reasons: parseFeedReasons(raw),
  }));
}

/** Экран товара (12): карточка + SKU + магазин + пометка рекламы (D-0.31). */
export function getShopProduct(id: number): Promise<ShopProductDetail> {
  return api<unknown>(`/shop/products/${id}`).then(parseProductDetail);
}

/** Свайп вправо / сердце на экране товара: бесплатно и без корешка (D-0.21), идемпотентно.
 * Возвращает счётчик непросмотренного для сердца в баре. */
export function favoriteProduct(id: number, signals?: ShopDecisionSignals): Promise<number> {
  return api<unknown>(`/shop/products/${id}/favorite`, {
    method: 'POST',
    ...decisionBody(signals),
  }).then(parseUnseenCount);
}

export function unfavoriteProduct(id: number, signals?: ShopDecisionSignals): Promise<number> {
  return api<unknown>(`/shop/products/${id}/favorite`, {
    method: 'DELETE',
    ...decisionBody(signals),
  }).then(parseUnseenCount);
}

/**
 * D-0.47 (владелец 22.09): товар магазина в гардероб ДО покупки — «смотришь, как вещь
 * вписывается». Идемпотентно: повтор возвращает ту же вещь и ничего заново не ставит в очередь.
 *
 * Отказы, которые обязан различать вызывающий: 422 `sold_out` (распроданное добавлять некуда),
 * 404 (товар снят или магазин отключён), квота суток — общим форматом ошибки с текстом от бэка.
 *
 * `entry` — откуда открыт экран товара (`ShopWardrobeEntry`); без него тело не шлём вовсе, как
 * слал старый клиент: бэк принимает и пустое тело, а «всегда null» в потоке событий хуже, чем
 * честное отсутствие ключа.
 */
export function addProductToWardrobe(
  id: number,
  entry?: ShopWardrobeEntry,
  signals?: ShopDecisionSignals,
): Promise<ShopWardrobeResponse> {
  const body = { ...(entry ? { entry } : {}), ...signals };
  return api<unknown>(`/shop/products/${id}/wardrobe`, {
    method: 'POST',
    ...(Object.keys(body).length > 0 ? { body: JSON.stringify(body) } : {}),
  }).then(parseWardrobeToggle);
}

/** Убрать товар из гардероба. Идемпотентно: вещи нет — не ошибка, а то же состояние. */
export function removeProductFromWardrobe(id: number): Promise<ShopWardrobeResponse> {
  return api<unknown>(`/shop/products/${id}/wardrobe`, { method: 'DELETE' }).then(
    parseWardrobeToggle,
  );
}

/**
 * «Я листаю фото этой карточки — доготовь остальные кадры» (владелец 21.09).
 *
 * Снятие фида обрабатывает только первые кадры; за остальными идёт этот сигнал, когда человек
 * тапнул за вторым фото. Ответ 202 значит «принято», а не «готово: ждать клиенту нечего, пока
 * полосы нет, он рисует её сам (`glassBandMode` → `blur`). Отказ глотаем: это подсказка
 * серверу, а не действие пользователя.
 */
export function prepareProductPhotos(id: number): Promise<void> {
  if (askedPhotos.has(id)) return Promise.resolve();
  askedPhotos.add(id);
  return api<unknown>(`/shop/products/${id}/photos`, { method: 'POST' })
    .then(() => undefined)
    .catch(() => undefined);
}

/** Карточки, по которым сигнал уже ушёл. Дедуп живёт здесь, а не в деке: карточка в колоде
 *  пересоздаётся при ресайкле, а просить дважды за запуск приложения незачем (у бэка свой дедуп
 *  по `_job_id`, это просто вежливость). Сотня-другая чисел на сессию. */
const askedPhotos = new Set<number>();

/** Свайп влево: скрыть на 7 дней (D-0.9). 204, идемпотентно.
 * `filtered` — скип сделан под активным фильтром ленты (M14): во вкус бэк берёт его с пониженным
 * весом, чтобы «Низ» под фильтром «Низ» не учил, что низ не нравится. Не передан — ключа нет. */
export function skipProduct(
  id: number,
  signals?: ShopDecisionSignals,
  filtered?: boolean,
): Promise<void> {
  const body = filtered == null ? signals : { ...signals, filtered };
  return api<unknown>(`/shop/products/${id}/skip`, {
    method: 'POST',
    ...decisionBody(body),
  }).then(() => undefined);
}

/** Полка «Мимо» (05.10): свежие свайпы влево в ленте Shop. Без флага Shop ручки нет, и запрос не
 * шлём: полка остаётся из одних вещей, как была. */
export function getShopMissed(): Promise<ShopMissed[]> {
  if (!SHOP_FEED) return Promise.resolve([]);
  return api<unknown>('/shop/missed').then(parseShopMissed);
}

/** Карточка образа для колоды (05.10). `null` — собрать нечего. Без гардероба ручки нет (404),
 * и вызывающий карточку просто не ставит. */
export function getShopLookCard(): Promise<ShopLookCard | null> {
  if (!SHOP_FEED) return Promise.resolve(null);
  return api<unknown>('/shop/look-card').then(parseShopLookCard);
}

/** «Примерить в гардеробе»: товары образа в шкаф, образ сохранён, в ответе его id. */
export function applyShopLookCard(card: ShopLookCard): Promise<{ look_id: number; added: number }> {
  return api<{ look_id: number; added: number }>('/shop/look-card/apply', {
    method: 'POST',
    body: JSON.stringify({
      title: card.title.slice(0, 80),
      members: card.members.map((m) =>
        m.product != null
          ? { slot: m.slot, product_id: m.product.id }
          : { slot: m.slot, wardrobe_item_id: m.wardrobe_item_id },
      ),
    }),
  });
}

/** Образ из поста в Telegram-канале (D-175, спек tg-autopost §6.3). 404 — образа с таким id нет. */
export function getPostLook(publicId: string): Promise<PostLook | null> {
  return api<unknown>(`/post-looks/${encodeURIComponent(publicId)}`).then(parsePostLook);
}

/** Последний опубликованный образ не старше 3 дней или `null` (запасной показ новой, §6.2 п. 4). */
export function getLatestPostLook(): Promise<PostLook | null> {
  return api<unknown>('/post-looks/latest').then(parsePostLook);
}

/** «Примерить в гардеробе» для образа из канала: тот же `POST /shop/look-card/apply`, снятые с
 *  продажи вещи не передаются (§6.4). */
export function applyPostLook(look: PostLook): Promise<{ look_id: number; added: number }> {
  return api<{ look_id: number; added: number }>('/shop/look-card/apply', {
    method: 'POST',
    body: JSON.stringify(postLookApplyBody(look)),
  });
}

/** Вернуть смахнутый товар в ленту (204). 404 `missed_swipe_not_found` — уже вернули или окно
 * прошло; 409 `item_not_available` — товар больше не в продаже. */
export function reclaimShopMissed(productId: number): Promise<void> {
  return api<void>(`/shop/products/${productId}/reclaim`, { method: 'POST' });
}

/** Уход к магазину: партнёрская ссылка с подставленным subid (хэш сессии, не `user_id`).
 * Открывать во внешнем браузере одним тапом, без шторки (D-0.22). `skuId` — тап по размеру. */
export function productOut(
  id: number,
  skuId?: number | null,
  entry?: ShopOutEntry,
  explore?: boolean,
): Promise<ShopOutResponse> {
  // `entry` — откуда нажата кнопка: метка в событии ухода (05.10). Бэк старее поля его не знает
  // и просто пропускает; без значения ключ не шлём вовсе. `explore` (волна 2) — уход с ε-показа.
  const body: { sku_id: number | null; entry?: ShopOutEntry; explore?: boolean } = {
    sku_id: skuId ?? null,
  };
  if (entry) body.entry = entry;
  if (explore != null) body.explore = explore;
  return api<ShopOutResponse>(`/shop/products/${id}/out`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** Экран магазина (14): шапка в грамматике публичного профиля + сетка товаров по курсору. */
export function getShopStore(id: number, cursor?: string | null): Promise<ShopStoreRead> {
  const p = new URLSearchParams();
  if (cursor != null && cursor !== '') p.set('cursor', cursor);
  const qs = p.toString();
  return api<unknown>(`/shop/stores/${id}${qs ? `?${qs}` : ''}`).then(parseStoreRead);
}

/** Источники чипов фильтров по позиции ленты; со `scope` (поиск 02.10) ещё и «нашлось N»,
 *  «без одного чипа» и фасеты цвета и деталей по текущему выбору. */
export function getShopFilters(
  position: ShopPosition,
  scope?: Omit<ShopFeedQuery, 'position' | 'cursor' | 'limit'> | null,
): Promise<ShopFilters> {
  return api<unknown>(`/shop/filters?${buildShopFiltersQuery(position, scope)}`, {
    headers: searchHeaders(scope?.q),
  }).then(parseFilters);
}

/** Разбор запроса словами (`GET /shop/search/parse`): категория, цвет, оси, цена, размер,
 *  остаток слов и сколько под этим нашлось. Зовётся по мере набора (с дебаунсом на экране). */
export function parseShopSearch(q: string, position: ShopPosition): Promise<ShopSearchParsed> {
  const p = new URLSearchParams();
  p.set('position', position);
  return api<unknown>(`/shop/search/parse?${p.toString()}`, { headers: searchHeaders(q) }).then(
    parseSearchParsed,
  );
}

/** Счётчик на сердце в баре (D-0.21): сохранённые товары, не просмотренные во вкладке. */
export function getFavoritesUnseen(): Promise<number> {
  return api<unknown>('/favorites/unseen').then(parseUnseenCount);
}

/** Вход на вкладку «Избранное» гасит счётчик (D-0.21). 204, идемпотентно. */
export function markFavoritesSeen(): Promise<void> {
  return api<unknown>('/favorites/seen', { method: 'POST' }).then(() => undefined);
}
