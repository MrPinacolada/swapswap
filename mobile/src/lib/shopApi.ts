/**
 * Чистые помощники API SWAP Shop: сборка query-строки колоды и терпимый разбор ответов. Без RN
 * и без сети, чтобы запереть тестом (`lib/__tests__/shopApi.test.ts`). Сами вызовы — в
 * `api/shop.ts`.
 *
 * Зачем разбор, если у нас типы: мобилка ездит по OTA независимо от бэка, и поле, которого
 * сервер ещё (или уже) не шлёт, не должно ронять ленту `undefined is not an object`. Пустые
 * массивы и `null` — честные дефолты: карточка без `pictures_meta` рисует полосу сама, без
 * `photo_count` считает кадры по `pictures`.
 */
import type { ShopPicture, ShopProductCard, ShopProductStatus, ShopStoreBrief } from '../types/shop';
import type {
  ShopCardReason,
  ShopDetailAxis,
  ShopLookCard,
  ShopLookMember,
  PostLook,
  PostLookMember,
  ShopFeedPage,
  ShopFeedQuery,
  ShopFilters,
  ShopFilterWithout,
  ShopMissed,
  ShopProductAttrs,
  ShopProductDetail,
  ShopRelaxChip,
  ShopSearchParsed,
  ShopSku,
  ShopStoreDetailBrief,
  ShopStoreRead,
  ShopWardrobeResponse,
} from '../types/shopApi';

/** Страница колоды по умолчанию — как у `/items/feed`. */
export const SHOP_FEED_PAGE_SIZE = 20;

/** `GET /shop/feed?…`: повторяемые параметры списками (`categories=A&categories=B`), пустое не
 * шлём вовсе — сервер трактует отсутствие как «без фильтра», и строка остаётся короткой. */
export function buildShopFeedQuery(q: ShopFeedQuery): string {
  const p = new URLSearchParams();
  p.set('position', q.position);
  p.set('limit', String(q.limit ?? SHOP_FEED_PAGE_SIZE));
  if (q.cursor != null && q.cursor !== '') p.set('cursor', q.cursor);
  for (const c of q.categories ?? []) p.append('categories', c);
  for (const s of q.sizes ?? []) p.append('sizes', s);
  if (q.price_max != null) p.set('price_max', String(q.price_max));
  for (const id of q.stores ?? []) p.append('stores', String(id));
  for (const g of q.groups ?? []) p.append('groups', g);
  if (q.similar_to != null) p.set('similar_to', String(q.similar_to));
  if (q.style) p.set('style', 'true');
  if (q.sign) p.set('sign', 'true');
  appendScope(p, q);
  // Стадии ослабления (вариант Б) сервер включает только по этому параметру (гейты 04.10, блокер
  // B1). Это технический признак версии приложения, а не согласие человека: сборки до поиска
  // поле `boundary` не читают, и без параметра колода кончается на точном скоупе. Эта версия
  // разделитель рисует, поэтому шлёт параметр всегда.
  p.set('stages', 'true');
  return p.toString();
}

/** Оси поиска (02.10): те же параметры у ленты и у `GET /shop/filters?scoped=true`. Текста
 *  запроса здесь НЕТ: он едет заголовком (`searchHeaders`), не в URL. */
function appendScope(p: URLSearchParams, q: Pick<ShopFeedQuery, ScopeKey>): void {
  for (const c of q.colors ?? []) p.append('colors', c);
  for (const v of q.print ?? []) p.append('print', v);
  for (const v of q.fit ?? []) p.append('fit', v);
  for (const v of q.silhouette ?? []) p.append('silhouette', v);
  for (const v of q.length ?? []) p.append('length', v);
}

type ScopeKey = 'colors' | 'print' | 'fit' | 'silhouette' | 'length';

/** Заголовок с текстом запроса (`backend/app/api/shop.py: SEARCH_HEADER`). */
export const SEARCH_HEADER = 'X-Search-Query';

/**
 * Текст запроса едет ЗАГОЛОВКОМ, а не параметром URL (security 04.10, H-1): строку запроса
 * сервер и прокси пишут в access-лог целиком, а текст поиска построчно храниться не должен
 * (legal 02.10). Значение percent-encoded: заголовок обязан быть ASCII. Пустой текст — без
 * заголовка вовсе.
 */
export function searchHeaders(q: string | null | undefined): Record<string, string> {
  const text = (q ?? '').trim();
  return text ? { [SEARCH_HEADER]: encodeURIComponent(text) } : {};
}

/** `GET /shop/filters?position&scoped=true&…`: словарь ленты плюс «нашлось N», «без одного
 *  чипа» и фасеты по скоупу. Без `scope` — прежний словарь. */
export function buildShopFiltersQuery(
  position: ShopFeedQuery['position'],
  scope?: Omit<ShopFeedQuery, 'position' | 'cursor' | 'limit'> | null,
): string {
  const p = new URLSearchParams();
  p.set('position', position);
  if (!scope) return p.toString();
  p.set('scoped', 'true');
  for (const c of scope.categories ?? []) p.append('categories', c);
  for (const s of scope.sizes ?? []) p.append('sizes', s);
  if (scope.price_max != null) p.set('price_max', String(scope.price_max));
  for (const id of scope.stores ?? []) p.append('stores', String(id));
  appendScope(p, scope);
  return p.toString();
}

type Raw = Record<string, unknown>;

const obj = (v: unknown): Raw => (v != null && typeof v === 'object' ? (v as Raw) : {});
const str = (v: unknown): string | null => (typeof v === 'string' ? v : null);
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const int = (v: unknown, fallback = 0): number => {
  const n = num(v);
  return n == null ? fallback : Math.round(n);
};
const strList = (v: unknown): string[] =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [];

/** PG-enum `ShopProductStatus` бэка, ВЕРХНИЙ регистр (`types/shop.ts`). Регистр приводим на
 * всякий случай, незнакомое значение читаем как `ACTIVE`: колода отдаёт только активные. */
const STATUSES: readonly ShopProductStatus[] = ['ACTIVE', 'UNMAPPED', 'HIDDEN', 'SOLD_OUT'];
function parseStatus(v: unknown): ShopProductStatus {
  const s = typeof v === 'string' ? v.toUpperCase() : '';
  return (STATUSES as readonly string[]).includes(s) ? (s as ShopProductStatus) : 'ACTIVE';
}

export function parseStoreBrief(raw: unknown): ShopStoreBrief {
  const r = obj(raw);
  return { id: int(r.id), name: str(r.name) ?? '' };
}

export function parseStoreDetailBrief(raw: unknown): ShopStoreDetailBrief {
  const r = obj(raw);
  return {
    ...parseStoreBrief(r),
    legal_name: str(r.legal_name),
    inn: str(r.inn),
    site_url: str(r.site_url),
    conditions_text: str(r.conditions_text),
  };
}

/** Кроп до вещи (23.09): ровно четыре числа в 0..1, левый край левее правого, верх выше низа;
 *  всё остальное — «рамки нет». Бэк уже отфильтровал, но контракт зеркалим руками. */
function parseCrop(v: unknown): [number, number, number, number] | null {
  if (!Array.isArray(v) || v.length !== 4) return null;
  const [a, b, c, d] = v.map((x) => (typeof x === 'number' && Number.isFinite(x) ? x : NaN));
  if (a === undefined || b === undefined || c === undefined || d === undefined) return null;
  if ([a, b, c, d].some((x) => Number.isNaN(x) || x < 0 || x > 1)) return null;
  if (!(a < c && b < d)) return null;
  return [a, b, c, d];
}

export function parsePictureMeta(raw: unknown): ShopPicture | null {
  const r = obj(raw);
  const url = str(r.url);
  if (url == null) return null;
  return {
    url,
    band_url: str(r.band_url),
    blurhash: str(r.blurhash),
    w: num(r.w),
    h: num(r.h),
    band_h: num(r.band_h),
    crop: parseCrop(r.crop),
    wardrobe: r.wardrobe === true,
  };
}

/** Пустая мета кадра: воркер до него не дошёл (или бэк меты не прислал) — полоса по blurhash'у. */
const emptyPicture = (url: string): ShopPicture => ({
  url,
  band_url: null,
  blurhash: null,
  w: null,
  h: null,
  band_h: null,
  crop: null,
  wardrobe: false,
});

/** Карточка колоды / сетки / избранного. `photo_count` без поля = число кадров; `pictures_meta`
 * без поля = по одному пустому мета на кадр, чтобы индексы всегда совпадали с `pictures`. */
export function parseProductCard(raw: unknown): ShopProductCard {
  const r = obj(raw);
  const pictures = strList(r.pictures);
  const metaRaw = Array.isArray(r.pictures_meta) ? r.pictures_meta : [];
  const meta = metaRaw.map(parsePictureMeta).filter((m): m is ShopPicture => m != null);
  const pictures_meta =
    meta.length === pictures.length ? meta : pictures.map((url, i) => meta[i] ?? emptyPicture(url));
  return {
    id: int(r.id),
    title: str(r.title) ?? '',
    price: int(r.price),
    pictures,
    pictures_meta,
    band_blur_url: str(r.band_blur_url) ?? pictures_meta[0]?.band_url ?? null,
    store: parseStoreBrief(r.store),
    has_sizes: r.has_sizes === true,
    sizes_in_stock: strList(r.sizes_in_stock),
    photo_count: Math.max(int(r.photo_count, pictures.length), 0),
    status: parseStatus(r.status),
    group_key: str(r.group_key),
    // D-0.47: поля может не быть (бэк старее OTA) — читаем как «не в гардеробе». Соврать в эту
    // сторону безопасно: человеку предложат добавить то, что уже добавлено, а ручка идемпотентна.
    // Обратное враньё спрятало бы действие насовсем (разбор из `wardrobe/wardrobeRow.ts`).
    in_wardrobe: r.in_wardrobe === true,
    // 05.10: поля нет на бэке старее OTA. Там товар не примеряется вовсе, поэтому «нет» здесь
    // правда, а не осторожность: пилюля не обещает того, чего сервер не умеет.
    tryon_available: r.tryon_available === true,
  };
}

/**
 * S-LOG: флаг ε-пина по карточкам страницы (`explore` у товара в ответе колоды). Клиент его не
 * показывает, только возвращает серверу вместе с решением. Живёт отдельно от `ShopProductCard`:
 * карточка — зеркало серверной схемы (`qaShopContract.test`), а флаг — служебная пометка
 * выдачи. В карту попадает только настоящий булев; бэк без поля даёт пустую карту, и решение
 * уходит без ключа `explore`.
 */
export function parseFeedExplore(raw: unknown): Map<number, boolean> {
  const r = obj(raw);
  const out = new Map<number, boolean>();
  for (const it of Array.isArray(r.items) ? r.items : []) {
    const c = obj(it);
    const id = num(c.id);
    if (id != null && typeof c.explore === 'boolean') out.set(Math.round(id), c.explore);
  }
  return out;
}

/** Строка «почему» по карточкам (волна 2, 6.2): нет поля — нет строки. */
/** Заголовок «Похожих» (13ж); пустой или не строка — null, шапка скажет просто «Похожие». */
export function parseFeedTitle(raw: unknown): string | null {
  const t = str(obj(raw).title);
  return t ? t : null;
}

export function parseFeedReasons(raw: unknown): Map<number, ShopCardReason> {
  const r = obj(raw);
  const out = new Map<number, ShopCardReason>();
  for (const it of Array.isArray(r.items) ? r.items : []) {
    const c = obj(it);
    const id = num(c.id);
    const reason = c.reason != null ? obj(c.reason) : null;
    const title = reason ? str(reason.title) : null;
    if (id != null && reason && title) {
      const thumbs = (Array.isArray(reason.thumbs) ? reason.thumbs : [])
        .map((t) => obj(t))
        .flatMap((t) => {
          const url = str(t.url);
          return url ? [{ url, own: t.own === true }] : [];
        })
        .slice(0, 3);
      out.set(Math.round(id), { look_id: int(reason.look_id), title, sub: str(reason.sub) ?? '', thumbs });
    }
  }
  return out;
}

export function parseFeedPage(raw: unknown): ShopFeedPage {
  const r = obj(raw);
  const items = Array.isArray(r.items) ? r.items.map(parseProductCard) : [];
  const b = r.boundary != null ? obj(r.boundary) : null;
  const dropped = b ? strList(b.dropped).filter(isRelaxChip) : [];
  return {
    items,
    next_cursor: str(r.next_cursor),
    // Старый бэк полей поиска не шлёт: «нашлось» неизвестно, стадия точная, границы нет.
    total: num(r.total) != null ? int(r.total) : null,
    stage: int(r.stage),
    boundary: b && dropped.length > 0 ? { dropped, next_count: int(b.next_count) } : null,
    title: parseFeedTitle(raw),
  };
}

/** Чипы, которые сервер снимает стадиями, в порядке `_RELAX_ORDER` бэка (сверяется тестом
 *  `lib/__tests__/shopSearch.test.ts` через `RELAX_ORDER`). */
export const RELAX_CHIPS: readonly ShopRelaxChip[] = ['print', 'fit', 'silhouette', 'length', 'colors', 'price'];
function isRelaxChip(v: string): v is ShopRelaxChip {
  return (RELAX_CHIPS as readonly string[]).includes(v);
}
const DETAIL_AXES: readonly ShopDetailAxis[] = ['print', 'fit', 'silhouette', 'length'];
function isDetailAxis(v: unknown): v is ShopDetailAxis {
  return typeof v === 'string' && (DETAIL_AXES as readonly string[]).includes(v);
}
const WITHOUT_CHIPS: readonly ShopFilterWithout['chip'][] = [
  ...RELAX_CHIPS,
  'categories',
  'sizes',
  'stores',
  'q',
];
function isWithoutChip(v: unknown): v is ShopFilterWithout['chip'] {
  return typeof v === 'string' && (WITHOUT_CHIPS as readonly string[]).includes(v);
}

/** `GET /shop/search/parse`: терпимо, как всё здесь; незнакомые значения осей не отбрасываем —
 *  лента их проверит сама (422 на чужое значение), а словарь подписей покажет код как есть. */
export function parseSearchParsed(raw: unknown): ShopSearchParsed {
  const r = obj(raw);
  const neg = obj(r.negated);
  const negated: Record<string, string[]> = {};
  for (const [k, v] of Object.entries(neg)) {
    const list = strList(v);
    if (list.length > 0) negated[k] = list;
  }
  return {
    category_keys: strList(r.category_keys),
    colors: strList(r.colors),
    print: strList(r.print),
    fit: strList(r.fit),
    silhouette: strList(r.silhouette),
    length: strList(r.length),
    price_max: num(r.price_max) != null ? int(r.price_max) : null,
    sizes: strList(r.sizes),
    rest: strList(r.rest),
    negated,
    result_count: int(r.result_count),
  };
}

function parseSku(raw: unknown): ShopSku | null {
  const r = obj(raw);
  const id = num(r.id);
  if (id == null) return null;
  return {
    id: Math.round(id),
    size_label: str(r.size_label) ?? '',
    size: str(r.size),
    stock: num(r.stock),
    price: num(r.price),
  };
}

function parseAttrs(raw: unknown): ShopProductAttrs {
  const r = obj(raw);
  return {
    materials: strList(r.materials),
    season: str(r.season),
    color: str(r.color),
    colors: strList(r.colors),
  };
}

export function parseProductDetail(raw: unknown): ShopProductDetail {
  const r = obj(raw);
  const card = parseProductCard(r);
  const skus = Array.isArray(r.skus) ? r.skus.map(parseSku).filter((s): s is ShopSku => s != null) : [];
  return {
    ...card,
    skus,
    vendor: str(r.vendor),
    attrs: parseAttrs(r.attrs),
    description: str(r.description),
    ad_mark_text: str(r.ad_mark_text),
    erid: str(r.erid),
    store: parseStoreDetailBrief(r.store),
    destination_host: str(r.destination_host),
    my_size: (() => {
      const label = str(obj(r.my_size).label);
      return label ? { label } : null;
    })(),
    saved: r.saved === true,
  };
}

export function parseStoreRead(raw: unknown): ShopStoreRead {
  const r = obj(raw);
  const items = Array.isArray(r.items) ? r.items.map(parseProductCard) : [];
  return {
    id: int(r.id),
    name: str(r.name) ?? '',
    legal_name: str(r.legal_name),
    inn: str(r.inn),
    site_url: str(r.site_url),
    logo_wide_url: str(r.logo_wide_url),
    conditions_text: str(r.conditions_text),
    ad_mark_text: str(r.ad_mark_text),
    cities: strList(r.cities),
    products_count: Math.max(int(r.products_count, items.length), 0),
    items,
    next_cursor: str(r.next_cursor),
  };
}

/** Пресеты цены по умолчанию (спек §2.3): сервер их тоже шлёт, но старый ответ без поля не должен
 * оставить секцию «Цена» пустой. */
export const DEFAULT_PRICE_PRESETS: readonly number[] = [2000, 5000, 10000];

export function parseFilters(raw: unknown): ShopFilters {
  const r = obj(raw);
  const only = obj(r.only);
  const presets = Array.isArray(r.price_presets)
    ? r.price_presets.map((v) => num(v)).filter((v): v is number => v != null && v > 0)
    : [];
  return {
    categories: (Array.isArray(r.categories) ? r.categories : [])
      .map((c) => obj(c))
      .filter((c) => typeof c.key === 'string')
      .map((c) => ({
        key: c.key as string,
        name: str(c.name) ?? (c.key as string),
        count: int(c.count),
        // Бэк без этого поля (OTA доезжает раньше деплоя) — null: шторка покажет атомики
        // плоским списком строк вместо групп, и фильтровать всё равно можно.
        group_key: str(c.group_key),
      })),
    sizes: (Array.isArray(r.sizes) ? r.sizes : [])
      .map((s) => obj(s))
      .filter((s) => typeof s.key === 'string')
      .map((s) => ({ key: s.key as string, label: str(s.label) ?? (s.key as string), count: int(s.count) })),
    price_presets: presets.length > 0 ? presets : [...DEFAULT_PRICE_PRESETS],
    stores: (Array.isArray(r.stores) ? r.stores : [])
      .map((s) => obj(s))
      .filter((s) => num(s.id) != null)
      .map((s) => ({ id: int(s.id), name: str(s.name) ?? '', count: int(s.count) })),
    only: { my_size: only.my_size === true },
    // Старый бэк поля не шлёт: поиска нет, клиент работает одними чипами (категория, размер,
    // цена, магазины).
    search: r.search === true,
    total: num(r.total) != null ? int(r.total) : null,
    colors: (Array.isArray(r.colors) ? r.colors : [])
      .map((c) => obj(c))
      .filter((c) => typeof c.key === 'string')
      .map((c) => ({ key: c.key as string, count: int(c.count) })),
    details: (Array.isArray(r.details) ? r.details : [])
      .map((d) => obj(d))
      .filter((d) => isDetailAxis(d.axis) && typeof d.key === 'string')
      .map((d) => ({ axis: d.axis as ShopDetailAxis, key: d.key as string, count: int(d.count) })),
    without: (Array.isArray(r.without) ? r.without : [])
      .map((w) => obj(w))
      .filter((w) => isWithoutChip(w.chip))
      .map((w) => ({ chip: w.chip as ShopFilterWithout['chip'], count: int(w.count) })),
  };
}

/**
 * D-0.47: ответ ручек «в гардероб» / «убрать из гардероба».
 *
 * Разбираем терпимо по той же причине, что и карточку: OTA доезжает раньше деплоя бэка, а тут
 * ещё и обратный перекос — сборка со старым бэком получит 404 роутера, и до разбора дело не
 * дойдёт вовсе. Пустое тело читается как «не в гардеробе»: соврать в эту сторону безопасно
 * (повтор идемпотентен), в обратную — значит спрятать действие.
 */
export function parseWardrobeToggle(raw: unknown): ShopWardrobeResponse {
  const r = obj(raw);
  return { in_wardrobe: r.in_wardrobe === true, wardrobe_item_id: num(r.wardrobe_item_id) };
}

const LOOK_KINDS = new Set(['own', 'saved', 'shop']);

/** Карточка образа (05.10). Вещь без фото или незнакомого вида выпадает; меньше двух вещей —
 * карточки нет: образ из одной вещи не образ. */
export function parseShopLookCard(raw: unknown): ShopLookCard | null {
  if (typeof raw !== 'object' || raw === null) return null;
  const r = raw as Record<string, unknown>;
  if (!Array.isArray(r.members) || typeof r.title !== 'string' || typeof r.signature !== 'string') {
    return null;
  }
  const members: ShopLookMember[] = [];
  for (const m of r.members as unknown[]) {
    if (typeof m !== 'object' || m === null) continue;
    const x = m as Record<string, unknown>;
    if (typeof x.slot !== 'string' || typeof x.kind !== 'string' || !LOOK_KINDS.has(x.kind)) continue;
    if (typeof x.photo_url !== 'string' || !x.photo_url) continue;
    members.push({
      slot: x.slot as ShopLookMember['slot'],
      kind: x.kind as ShopLookMember['kind'],
      wardrobe_item_id: typeof x.wardrobe_item_id === 'number' ? x.wardrobe_item_id : null,
      product: typeof x.product === 'object' && x.product !== null ? parseProductCard(x.product) : null,
      photo_url: x.photo_url,
      title: typeof x.title === 'string' ? x.title : '',
    });
  }
  if (members.length < 2) return null;
  return {
    members,
    title: r.title,
    kicker: typeof r.kicker === 'string' ? r.kicker : '',
    temp: typeof r.temp === 'number' ? r.temp : null,
    signature: r.signature,
  };
}

const LOOK_SLOTS = new Set(['TOP', 'BOTTOM', 'DRESS', 'OUTERWEAR', 'FOOTWEAR', 'BAG', 'ACCESSORY']);

const temp = (v: unknown): number | null => {
  const n = num(v);
  return n == null ? null : Math.round(n);
};

/**
 * Образ из Telegram-канала (D-175, спек tg-autopost §6.3): `GET /post-looks/{public_id}` и
 * `GET /post-looks/latest`. `null` — ответа нет (у `latest` это штатное «образа нет»), либо он
 * без `public_id`. Вещь с незнакомым слотом выпадает; снятый с продажи товар остаётся с
 * `product: null` (экран показывает его без перехода). Товар без id читается как снятый.
 */
export function parsePostLook(raw: unknown): PostLook | null {
  if (typeof raw !== 'object' || raw === null) return null;
  const r = raw as Raw;
  const publicId = str(r.public_id);
  if (!publicId) return null;
  const t = obj(r.temps);
  const members: PostLookMember[] = [];
  for (const m of Array.isArray(r.members) ? r.members : []) {
    const x = obj(m);
    if (typeof x.slot !== 'string' || !LOOK_SLOTS.has(x.slot)) continue;
    const product =
      typeof x.product === 'object' && x.product !== null ? parseProductCard(x.product) : null;
    const packshot = str(x.packshot_url);
    members.push({
      slot: x.slot as PostLookMember['slot'],
      product: product && product.id > 0 ? product : null,
      // Старый бэк поля не знает — null; пустая строка тоже не ссылка.
      packshot_url: packshot ? packshot : null,
    });
  }
  const sceneUrl = str(r.scene_url);
  const sc = obj(r.scene);
  const sceneW = num(sc.w);
  const sceneH = num(sc.h);
  return {
    public_id: publicId,
    title: str(r.title) ?? '',
    for_date: str(r.for_date) ?? '',
    temps: { msk: temp(t.msk), kzn: temp(t.kzn), spb: temp(t.spb) },
    members,
    // §14.4: старый бэк поля не знает — null; пустая строка тоже не ссылка.
    scene_url: sceneUrl ? sceneUrl : null,
    // Размер холста — только вместе со ссылкой и только положительный: иначе пропорция 2:3.
    scene:
      sceneUrl && sceneW != null && sceneH != null && sceneW > 0 && sceneH > 0
        ? { w: sceneW, h: sceneH }
        : null,
  };
}

export function parseShopMissed(raw: unknown): ShopMissed[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .map((x) => obj(x))
    .filter((r) => r.product != null && typeof r.swiped_left_at === 'string')
    .map((r) => ({ product: parseProductCard(r.product), swiped_left_at: r.swiped_left_at as string }))
    .filter((m) => m.product.id > 0);
}

export function parseUnseenCount(raw: unknown): number {
  const r = obj(raw);
  // Ручки избранного отвечают `{count}`, ручки товара — `{unseen_count}`; читаем обе формы.
  const n = num(r.unseen_count) ?? num(r.count) ?? 0;
  return Math.max(Math.round(n), 0);
}
