import type { PhotoFile } from './items';
import type { VisualAttrs } from './vision';
import { api, apiForm } from './client';
import { addProductToWardrobe } from './shop';
import type {
  DailySlate,
  Look,
  LookLayout,
  LookSlot,
  LookTryOnAccepted,
  WardrobeCustomCategory,
  WardrobeDisplayMode,
  WardrobeItem,
  WardrobeWarmth,
  TryOnModel,
  WardrobeHome,
  WardrobePage,
} from '../types/wardrobe';

/** D-66 wardrobe endpoints. All behind the server WARDROBE_ENABLED flag (404 when off). */

/**
 * D-106: просим энвелоп явно (`?envelope=1`) и переживаем ответ старого бэка.
 *
 * Ремень безопасности на окно выката, а не архитектура. Порядок деплоя не гарантирован, и
 * встретиться могут любые две половины: этот клиент со старым бэком (тот флаг не знает и вернёт
 * голый массив — сводим сами) и старый клиент с новым бэком (флага не пошлёт и получит массив,
 * который умеет читать). Убрать вместе с флагом на сервере, когда сборок без него не останется.
 */
export function getWardrobe(): Promise<WardrobePage> {
  return api<WardrobePage | WardrobeItem[]>('/wardrobe/items?envelope=1').then(toPage);
}

/**
 * D-142: страница шкафа. Пагинация включается КЛИЕНТОМ — попросил `limit`, получил страницу и
 * курсор; не попросил, как `getWardrobe` выше, получил весь шкаф, как было.
 *
 * `getWardrobe` не трогаем и не заменяем: её зовут сборщик образа и черновик публикации, и им
 * нужен полный набор, а не первая страница.
 *
 * Курсор приходит строкой (форма поля из D-106), а наружу отдаём как есть — склеивать его в
 * число незачем, единственный его потребитель передаёт его обратно.
 */
export function getWardrobePage(opts?: {
  limit?: number;
  cursor?: string | null;
}): Promise<WardrobePage> {
  const q = new URLSearchParams({ envelope: '1', limit: String(opts?.limit ?? 60) });
  if (opts?.cursor) q.set('cursor', opts.cursor);
  return api<WardrobePage | WardrobeItem[]>(`/wardrobe/items?${q.toString()}`).then(toPage);
}

/** D-142: одна вещь по id. До пагинации клиент искал её в полном списке — со страницами такой
 *  поиск находил бы вещь через раз. */
export function getWardrobeItem(id: number): Promise<WardrobeItem> {
  return api<WardrobeItem>(`/wardrobe/items/${id}`);
}

/**
 * «В шкаф» из избранного (`lib/wardrobe.FavoriteImportRow`): вещь Даром — `from-feed`, товар
 * магазина — `POST /shop/products/{id}/wardrobe` с `entry: 'favorites'`. Ручка товара отвечает
 * только id вещи гардероба, поэтому вещь дочитывается отдельно: экрану нужна она сама, чтобы
 * положить в сетку, не перечитывая шкаф. `null` — сервер вещь не назвал (старый бэк).
 */
export async function addFavoriteToWardrobe(row: {
  kind: 'item' | 'product';
  id: number;
}): Promise<WardrobeItem | null> {
  if (row.kind === 'item') return addFeedItemToWardrobe(row.id);
  const res = await addProductToWardrobe(row.id, 'favorites');
  return res.wardrobe_item_id == null ? null : getWardrobeItem(res.wardrobe_item_id);
}

/**
 * D-142: колода разбора с сервера. Раньше клиент тянул весь шкаф и отбирал её сам; с первой
 * страницей он собирал бы колоду из начала шкафа, а не из того, что реально ждёт разбора.
 *
 * Предикат живёт на сервере целиком: сроки решений — настройки, и вторая их копия в бандле
 * разъехалась бы с первой молча.
 */
export function getReviewDeck(limit?: number): Promise<WardrobeItem[]> {
  const q = limit != null ? `?limit=${limit}` : '';
  return api<WardrobeItem[]>(`/wardrobe/review-deck${q}`);
}

function toPage(res: WardrobePage | WardrobeItem[]): WardrobePage {
  if (!Array.isArray(res)) return res;
  // Старый бэк. Считаем ровно по тому же правилу, что и сервер (D-94: полка приоритетнее
  // группы), чтобы форма ответа не зависела от того, кто его собрал.
  const by_group: Record<string, number> = {};
  const by_category: Record<string, number> = {};
  let own_total = 0;
  let shop_total = 0;
  for (const it of res) {
    if (it.source_type === 'OWN') own_total += 1;
    // D-0.47: считаем здесь же, чтобы «наполненность шкафа» разводилась с товарами одинаково на
    // обеих формах ответа. На голом массиве это точное число: он и есть весь шкаф.
    if (it.source_type === 'SHOP_PRODUCT') shop_total += 1;
    if (it.custom_category_id != null) {
      const k = String(it.custom_category_id);
      by_category[k] = (by_category[k] ?? 0) + 1;
    } else {
      const k = it.group_key ?? '';
      by_group[k] = (by_group[k] ?? 0) + 1;
    }
  }
  // `limits` не подставляем: старый бэк их не присылал, а выдумать число — значит соврать
  // клиенту о лимите (поле необязательное именно поэтому).
  return {
    items: res,
    total: res.length,
    own_total,
    shop_total,
    counts: { by_group, by_category },
    next_cursor: null,
  };
}

/** Add an OWN garment (multipart photo + optional 4-bucket group_key + title). Enqueues bg-removal
 * server-side. group_key is the stored value — the caller passes the fine D-67 group when confident,
 * else the coarse bucket key (see lib/wardrobe.collapseToBucket). */
export function addOwnWardrobeItem(
  photo: PhotoFile,
  opts: {
    groupKey?: string | null;
    title?: string | null;
    customCategoryId?: number | null;
    /** D-118: утепление из авто-детекта. Не передали — вещь считается по кривой группы, как до
     * D-118. Руками пользователь его пока не правит (см. wardrobe-core.md §3.2). */
    warmth?: WardrobeWarmth | null;
    /** B-77 этап 2: атомик из авто-детекта — на нём стоят штраф открытости и дефолт тепла.
     * Сервер сверяет его с итоговой группой сам (ручная правка группы поверх детекта легальна и
     * просто роняет атомик), так что клиент шлёт как есть. */
    categoryKey?: string | null;
    /** §12.2: визуальные оси из того же детекта — эхом, JSON-строкой в form-поле `visual_attrs`.
     * Сервер перевалидирует блок сам (`parse_visual_attrs` — эхо клиента недоверенно, прецедент
     * category_key), так что шлём как приехало; пустой блок не шлём вовсе. */
    visualAttrs?: VisualAttrs | null;
    /** D-115: откуда кадр. Уходит только в аналитику, на вещи не хранится. */
    source?: 'camera' | 'gallery_single' | 'batch';
  },
): Promise<WardrobeItem> {
  const form = new FormData();
  // RN FormData accepts a {uri,name,type} file object; TS only knows Blob (same as items.ts).
  form.append('photo', { uri: photo.uri, name: photo.name, type: photo.type } as unknown as Blob);
  if (opts.groupKey) form.append('group_key', opts.groupKey);
  if (opts.title) form.append('title', opts.title);
  if (opts.customCategoryId != null) form.append('custom_category_id', String(opts.customCategoryId));
  if (opts.warmth) form.append('warmth', opts.warmth);
  if (opts.categoryKey) form.append('category_key', opts.categoryKey);
  if (opts.visualAttrs && Object.keys(opts.visualAttrs).length > 0) {
    form.append('visual_attrs', JSON.stringify(opts.visualAttrs));
  }
  if (opts.source) form.append('source', opts.source);
  return apiForm<WardrobeItem>('/wardrobe/items', form);
}

/** Snapshot a feed item into the wardrobe. Idempotent — re-adding returns the existing row (201). */
export function addFeedItemToWardrobe(itemId: number): Promise<WardrobeItem> {
  return api<WardrobeItem>('/wardrobe/items/from-feed', {
    method: 'POST',
    body: JSON.stringify({ item_id: itemId }),
  });
}

export function setWardrobeDisplayMode(
  id: number,
  mode: WardrobeDisplayMode,
): Promise<WardrobeItem> {
  return api<WardrobeItem>(`/wardrobe/items/${id}/display-mode`, {
    method: 'PATCH',
    body: JSON.stringify({ display_mode: mode }),
  });
}

export function setWardrobeGroup(id: number, groupKey: string): Promise<WardrobeItem> {
  return api<WardrobeItem>(`/wardrobe/items/${id}/group`, {
    method: 'PATCH',
    body: JSON.stringify({ group_key: groupKey }),
  });
}

/** Ручная правка названия (авто-детект не всегда попадает). null = стереть. */
export function setWardrobeTitle(id: number, title: string | null): Promise<WardrobeItem> {
  return api<WardrobeItem>(`/wardrobe/items/${id}/title`, {
    method: 'PATCH',
    body: JSON.stringify({ title }),
  });
}

// ---- D-94: пользовательские «полки» ----

export function getWardrobeCategories(): Promise<WardrobeCustomCategory[]> {
  return api<WardrobeCustomCategory[]>('/wardrobe/categories');
}

/** Создание идемпотентно: дубль имени (без регистра) возвращает существующую полку. */
export function createWardrobeCategory(name: string): Promise<WardrobeCustomCategory> {
  return api<WardrobeCustomCategory>('/wardrobe/categories', {
    method: 'POST',
    body: JSON.stringify({ name }),
  });
}

/** D-95 edit mode: удалить полку — её вещи падают обратно в базовые ящики (SET NULL на бэке). */
export function deleteWardrobeCategory(id: number): Promise<void> {
  return api<void>(`/wardrobe/categories/${id}`, { method: 'DELETE' });
}

/** D-95: сохранённый юзером порядок ящиков комода (ключи бакетов и `c<id>` полок). */
export function getDrawerOrder(): Promise<{ order: string[] }> {
  return api<{ order: string[] }>('/wardrobe/drawer-order');
}

export function setDrawerOrder(order: string[]): Promise<{ order: string[] }> {
  return api<{ order: string[] }>('/wardrobe/drawer-order', {
    method: 'PUT',
    body: JSON.stringify({ order }),
  });
}

/** D-99 «Цвет шкафа»: расцветки ящиков комода — {ключ ящика: ключ расцветки}. Словарь целиком,
 * как и порядок; неизвестный ключ расцветки клиент рисует дефолтом (палитра живёт в мобилке,
 * поэтому новый цвет добавляется одним OTA). */
export function getDrawerColors(): Promise<{ colors: Record<string, string> }> {
  return api<{ colors: Record<string, string> }>('/wardrobe/drawer-colors');
}

export function setDrawerColors(
  colors: Record<string, string>,
): Promise<{ colors: Record<string, string> }> {
  return api<{ colors: Record<string, string> }>('/wardrobe/drawer-colors', {
    method: 'PUT',
    body: JSON.stringify({ colors }),
  });
}

/** D-95: ручной порядок вещей открытого шкафа — id в новом порядке. */
export function setWardrobeItemsOrder(ids: number[]): Promise<void> {
  return api<void>('/wardrobe/items-order', {
    method: 'PUT',
    body: JSON.stringify({ ids }),
  });
}

/** Положить вещь на полку (group_key не трогается — тонкая группа живёт для примерки). */
export function setWardrobeCustomCategory(
  id: number,
  customCategoryId: number,
): Promise<WardrobeItem> {
  return api<WardrobeItem>(`/wardrobe/items/${id}/custom-category`, {
    method: 'PATCH',
    body: JSON.stringify({ custom_category_id: customCategoryId }),
  });
}

export function deleteWardrobeItem(id: number): Promise<void> {
  return api<void>(`/wardrobe/items/${id}`, { method: 'DELETE' });
}

/**
 * FR-5 (вариант A «Витрина»): отметка разбора. Возвращает свежую строку — колода и сетка меняют
 * свою копию целиком, как и на всех прочих мутациях гардероба.
 *
 * `reset` существует РАДИ UNDO и только ради него: тост «Отменить» обязан вернуть вещь ровно в то
 * состояние, в котором она была до свайпа, а не «отметить ещё раз наоборот».
 *
 * Решения «отдаю» здесь нет намеренно. Оно не отметка о разборе, а стопка на публикацию: вещь
 * ложится в локальный список сессии и уезжает в черновик `POST /items`. Отметить её как KEEP
 * значило бы соврать — человек как раз решил её НЕ оставлять.
 */
export function reviewWardrobeItem(
  id: number,
  decision: 'keep' | 'later' | 'reset',
): Promise<WardrobeItem> {
  return api<WardrobeItem>(`/wardrobe/items/${id}/review`, {
    method: 'POST',
    body: JSON.stringify({ decision }),
  });
}

/** Re-queue background removal — only valid when bg_status is FAILED (409 otherwise). */
export function retryWardrobeBgRemoval(id: number): Promise<WardrobeItem> {
  return api<WardrobeItem>(`/wardrobe/items/${id}/retry-bg-removal`, { method: 'POST' });
}

/** Looks (D-66): compose garments into slotted outfits. Every mutation returns the full Look — the
 * client replaces its in-memory copy wholesale (no partial patching). Try-on is a separate slice. */

/** §3.3: слейт на сегодня. Сервер считает его один раз за день, поэтому повторный вызов
 * возвращает те же образы — экран можно перерисовывать без страха, что комплект «перекрутится». */
export function getDailySlate(): Promise<DailySlate> {
  return api<DailySlate>('/wardrobe/daily');
}

/** D-120: полноэкранный показ образа дня состоялся. Зовём ПОСЛЕ того, как экран появился: на
 *  выдаче слейта отметку ставить нельзя, иначе единственный за сутки показ сгорал бы от простого
 *  захода в гардероб. */
export function markDailyLookRevealed(): Promise<void> {
  return api<void>('/wardrobe/daily/revealed', { method: 'POST' });
}

/** §3.3: каталог готовых фигур + что выбрано сейчас. */
export function getTryOnModel(): Promise<TryOnModel> {
  return api<TryOnModel>('/wardrobe/model');
}

/** Выбрать готовую фигуру. Прежнее СВОЁ фото сервер при этом удаляет. */
export function setTryOnModelPreset(presetId: string): Promise<TryOnModel> {
  return api<TryOnModel>('/wardrobe/model', {
    method: 'PUT',
    body: JSON.stringify({ preset_id: presetId }),
  });
}

/** Загрузить СВОЁ фото как постоянную модель. */
export function setTryOnModelPhoto(photo: PhotoFile): Promise<TryOnModel> {
  const form = new FormData();
  // RN FormData принимает {uri,name,type}; TS знает только Blob (тот же приём, что выше).
  form.append('photo', { uri: photo.uri, name: photo.name, type: photo.type } as unknown as Blob);
  // ⚠️ Только apiForm. Через api() запрос умирал ещё НА КЛИЕНТЕ («Нет связи», до сервера не
  // долетал): api() жёстко ставит Content-Type: application/json, а RN-fetch для FormData обязан
  // выставить multipart-boundary сам (B-75). apiForm и заголовок не трогает, и держит аплоадный
  // потолок 120s вместо 15s. Это единственный обязательный маршрут для FormData — остальные
  // восемь мест приложения уже ходят так.
  return apiForm<TryOnModel>('/wardrobe/model/photo', form);
}

export function getLooks(): Promise<Look[]> {
  return api<Look[]>('/wardrobe/looks');
}

/** Шкаф 2.0 (волна 2): полка страницей, новые сверху. `cursor` — id последнего образа прошлой
 *  страницы. Без `limit` сервер отдаёт не больше 100. */
export function getLooksPage(opts?: { limit?: number; cursor?: number | null }): Promise<Look[]> {
  const q = new URLSearchParams();
  if (opts?.limit) q.set('limit', String(opts.limit));
  if (opts?.cursor) q.set('cursor', String(opts.cursor));
  const qs = q.toString();
  return api<Look[]>(`/wardrobe/looks${qs ? `?${qs}` : ''}`);
}

/** Шкаф 2.0: состояние экрана одной ручкой (ступень, лесенка, «не хватает», места образа входа). */
export function getWardrobeHome(): Promise<WardrobeHome> {
  return api<WardrobeHome>('/wardrobe/home');
}

/** Шкаф 2.0, половина «Мои»: только снятые ею и не отданные (`?source=own`), страницей. */
export function getOwnWardrobePage(opts?: {
  limit?: number;
  cursor?: string | null;
}): Promise<WardrobePage> {
  const q = new URLSearchParams({ envelope: '1', source: 'own', limit: String(opts?.limit ?? 60) });
  if (opts?.cursor) q.set('cursor', opts.cursor);
  return api<WardrobePage | WardrobeItem[]>(`/wardrobe/items?${q.toString()}`).then(toPage);
}

export function getLook(id: number): Promise<Look> {
  return api<Look>(`/wardrobe/looks/${id}`);
}

export function createLook(title?: string | null): Promise<Look> {
  return api<Look>('/wardrobe/looks', {
    method: 'POST',
    body: JSON.stringify({ title: title ?? null }),
  });
}

export function renameLook(id: number, title: string | null): Promise<Look> {
  return api<Look>(`/wardrobe/looks/${id}`, {
    method: 'PATCH',
    body: JSON.stringify({ title }),
  });
}

export function deleteLook(id: number): Promise<void> {
  return api<void>(`/wardrobe/looks/${id}`, { method: 'DELETE' });
}

/** Place a garment into a slot (idempotent move; single slot evicts its occupant; ACCESSORY appends
 * up to the cap). D-98: платье и верх/низ уживаются в одном образе — единственное структурное
 * правило сервера — одна вещь на одиночный слот. */
export function setLookItem(lookId: number, wardrobeItemId: number, slot: LookSlot): Promise<Look> {
  return api<Look>(`/wardrobe/looks/${lookId}/items`, {
    method: 'PUT',
    body: JSON.stringify({ wardrobe_item_id: wardrobeItemId, slot }),
  });
}

export function removeLookItem(lookId: number, wardrobeItemId: number): Promise<Look> {
  return api<Look>(`/wardrobe/looks/${lookId}/items/${wardrobeItemId}`, { method: 'DELETE' });
}

/** D-119: положить образ дня в «Мои образы».
 *
 * КОПИЯ на сервере: строка образа дня остаётся нетронутой. Обнулить у неё пометку дня было бы
 * дешевле, но тогда слейт на сегодня перестал бы находиться и следующее открытие гардероба
 * заказало бы второй платный рендер. Кадр примерки копируется под новым ключом. */
export function saveDailyLook(lookId: number): Promise<Look> {
  return api<Look>(`/wardrobe/looks/${lookId}/save`, { method: 'POST' });
}

/** D-121: убрать сегодняшнее предложение из ленты.
 *
 * Не удаление: строка образа дня — память подбора (по ней он не повторяет составы), и стереть её
 * значит разрешить предложить отвергнутое заново. Нового образа взамен сервер не собирает —
 * отрисовка платная, и «скрыл → нарисуй другой» было бы кнопкой без счётчика. */
export function hideDailyLook(lookId: number): Promise<void> {
  return api<void>(`/wardrobe/looks/${lookId}/hide`, { method: 'POST' });
}

/** Отмена скрытия — «Отменить» в тосте. */
export function unhideDailyLook(lookId: number): Promise<void> {
  return api<void>(`/wardrobe/looks/${lookId}/unhide`, { method: 'POST' });
}

/** D-119: показывать ли силуэт формы под вещами этого образа. */
export function setLookMannequin(lookId: number, on: boolean): Promise<Look> {
  return api<Look>(`/wardrobe/looks/${lookId}/mannequin`, {
    method: 'PUT',
    body: JSON.stringify({ on }),
  });
}

/** D-119: сохранить ручную раскладку сцены — ВСЮ разом, одним запросом по «Готово».
 *
 * Не по вещи на жест: пока палец возит вещь, это были бы десятки запросов в секунду. Вещь, которой
 * нет в списке, теряет раскладку, поэтому «Сложить как было» — это пустой массив, а не отдельная
 * ручка. */
export function setLookLayout(
  lookId: number,
  items: { wardrobe_item_id: number; layout: LookLayout }[],
): Promise<Look> {
  return api<Look>(`/wardrobe/looks/${lookId}/layout`, {
    method: 'PUT',
    body: JSON.stringify({ items }),
  });
}

/** §4.1: start the look try-on chain (multipart body photo). 202 → progress and the result arrive
 * over WS; the body shot is stored RF-first and deleted server-side right after the chain (ст.18
 * ч.5). 403 consent · 429 quota (pre-flight, ноль foreign-вызовов) · 422 план (пусто/больше капа). */
export function tryOnLook(lookId: number, file: PhotoFile): Promise<LookTryOnAccepted> {
  const form = new FormData();
  // RN FormData accepts a {uri,name,type} file object; TS only knows Blob.
  form.append('file', { uri: file.uri, name: file.name, type: file.type } as unknown as Blob);
  return apiForm<LookTryOnAccepted>(`/wardrobe/looks/${lookId}/tryon`, form);
}
