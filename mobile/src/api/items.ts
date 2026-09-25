import type { FeedItem, Item, ItemCondition } from '../types/item';
import { api, apiForm, apiWithHeaders } from './client';

export interface PhotoFile {
  uri: string;
  name: string;
  type: string;
}

/** D-42 feed filters. The UI is single-select, but the endpoint takes repeated params
 * (category_ids / conditions) — we send a one-element list, keeping the multi-select contract. */
export interface FeedQuery {
  cursor?: number;
  limit?: number;
  group?: string | null; // D-44: тип-группа; с вариантом H осталась только за режимом Kids
  /** Вариант H (владелец 22.09): фильтр шторки — id атомиков, группа развёрнута в свои id.
   *  С `group` не комбинируется по смыслу: бэк складывает их через И (см. `lib/feedCategoryRows`),
   *  и в общем режиме экран шлёт только этот список. */
  categoryIds?: number[];
  condition?: ItemCondition | null;
  sizes?: string[]; // D-52: multi-select size filter (OR-matched)
  // §4: «Показывать и вещи с историей» — pull FAIR items into the deck. Шлём как есть: в
  // deck-режиме сервер параметр игнорирует и сообщает об этом через
  // `UserRead.feed_worn_filter_supported` (тогда тумблера в шторке просто нет).
  includeWorn?: boolean;
  /** Курсор решения (волна E): карточки, которые остаются на экране. Сервер тогда отдаёт замену
   *  буфера за ними (`replaced`), если может; иначе — обычную страницу по курсору. */
  keep?: number[];
}

function feedPath(opts?: FeedQuery): string {
  const p = new URLSearchParams();
  p.set('limit', String(opts?.limit ?? 20));
  if (opts?.cursor != null) p.set('cursor', String(opts.cursor));
  if (opts?.group != null) p.append('groups', opts.group);
  for (const id of opts?.categoryIds ?? []) p.append('category_ids', String(id));
  if (opts?.condition != null) p.append('conditions', opts.condition);
  for (const s of opts?.sizes ?? []) p.append('sizes', s);
  if (opts?.includeWorn) p.set('include_worn', 'true');
  for (const id of opts?.keep ?? []) p.append('keep', String(id));
  return `/items/feed?${p.toString()}`;
}

export function getFeed(opts?: FeedQuery): Promise<FeedItem[]> {
  return api<FeedItem[]>(feedPath(opts));
}

/** Страница ленты Даром с тем, что сервер сказал сверх неё (волна E):
 *  - `decision` — можно ли слать `keep` (заголовок X-Feed-Decision; нет заголовка — нельзя);
 *  - `replaced` — страница заменяет буфер за `keep`, а не продолжает его (X-Feed-Replace). */
export interface FeedPage {
  items: FeedItem[];
  decision: boolean;
  replaced: boolean;
}

export async function getFeedPage(opts?: FeedQuery): Promise<FeedPage> {
  const { data, headers } = await apiWithHeaders<FeedItem[]>(feedPath(opts));
  return {
    items: data,
    decision: headers?.get('x-feed-decision') === '1',
    replaced: headers?.get('x-feed-replace') === '1',
  };
}

export function getMyItems(): Promise<Item[]> {
  return api<Item[]>('/items/mine');
}

export function getItem(id: number): Promise<Item> {
  return api<Item>(`/items/${id}`);
}

/** D-150: снизить цену своей вещи до `price` баллов (1 … `system_price_points`). Только пока вещь
 *  в ленте и на неё нет заявок — иначе 409 `price_locked`. Прислать системную цену = вернуть шкалу. */
export function lowerItemPrice(id: number, price: number): Promise<Item> {
  return api<Item>(`/items/${id}/price`, { method: 'PATCH', body: JSON.stringify({ price_points: price }) });
}

export interface CreateItemInput {
  categoryId: number;
  title: string;
  description?: string;
  district?: string;
  declaredCondition: ItemCondition; // B-05: user-declared, neuro verifies
  conditionNote?: string; // B-05: optional «что стоит знать» (≤80)
  size?: string; // D-52: optional ItemSize code (server validates vs the category scale)
  photos: PhotoFile[];
  // B-55: optional precise pickup point (both or neither). Stored privately; others see only the
  // obfuscated circle. Backend 422s if the user lacks geo consent or the point is outside their city.
  pinLat?: number;
  pinLon?: number;
  /**
   * FR-2 (мост «шкаф → лента», wardrobe-home-variants.md §7): вещь из гардероба, из которой
   * собран этот черновик. При пустых `photos` сервер сам копирует ОРИГИНАЛ её кадра
   * (`original_photo_key`, не вырезку) — у клиента оригинала на диске нет вовсе, а скачивать
   * presigned на устройство ради мультипарта дорого и незачем.
   *
   * Досняла свои кадры — уезжают ОБА поля: фото человека важнее нашей копии, а провенанс всё
   * равно нужен (одна вещь — одна живая публикация, FR-3).
   */
  wardrobeItemId?: number;
  /**
   * D-142: ОТКУДА нажали «отдать даром» — из сессии разбора (`sort`) или из шторки вещи (`sheet`).
   *
   * Без этого конец воронки разбора неотличим от обычной отдачи из шкафа: признак «из гардероба»
   * истинен в обоих случаях, и шаг «стопка доехала до ленты» посчитать нечем. Сервер принимает
   * только эти два значения, всё остальное молча отбрасывает.
   */
  wardrobeGiveSource?: 'sort' | 'sheet';
}

function appendPhotos(form: FormData, photos: PhotoFile[]): void {
  for (const p of photos) {
    // RN FormData accepts a {uri,name,type} file object; TS only knows Blob.
    form.append('photos', { uri: p.uri, name: p.name, type: p.type } as unknown as Blob);
  }
}

export function createItem(input: CreateItemInput): Promise<Item> {
  const form = new FormData();
  form.append('category_id', String(input.categoryId));
  form.append('title', input.title);
  form.append('declared_condition', input.declaredCondition);
  if (input.description) form.append('description', input.description);
  if (input.conditionNote) form.append('condition_note', input.conditionNote);
  if (input.size) form.append('size', input.size); // D-52
  if (input.district) form.append('district', input.district);
  // B-55: send the pickup pin only when both coords are present (backend requires both-or-neither).
  if (input.pinLat != null && input.pinLon != null) {
    form.append('pin_lat', String(input.pinLat));
    form.append('pin_lon', String(input.pinLon));
  }
  // FR-2: провенанс уезжает всегда, когда он есть.
  if (input.wardrobeItemId != null) form.append('wardrobe_item_id', String(input.wardrobeItemId));
  if (input.wardrobeGiveSource != null) {
    form.append('wardrobe_give_source', input.wardrobeGiveSource);
  }
  // Ни одного кадра И есть вещь из шкафа — фото подставит сервер. Пустой `appendPhotos` и так
  // ничего не добавил бы; условие стоит явно, чтобы правка «а давайте всегда слать placeholder»
  // упёрлась в комментарий, а не в тихо сломанный мультипарт.
  if (input.photos.length > 0 || input.wardrobeItemId == null) appendPhotos(form, input.photos);
  return apiForm<Item>('/items', form);
}

/** B-53: photos are optional now — the AMBIGUOUS_MULTIPLE clarify flow fixes TEXT, not photos.
 * `clarifyLabel` (a tapped chip or the «Другая вещь…» input) is validated server-side; the
 * backend appends «Отдаю: …» to the description itself and re-runs moderation focused on it. */
export function resubmitItem(
  id: number,
  opts: {
    photos?: PhotoFile[];
    title?: string;
    description?: string;
    conditionNote?: string; // D-114: заметка о состоянии — такой же правимый текст, как название
    clarifyLabel?: string;
    categoryId?: number; // D-44: category-mismatch recovery
    size?: string; // D-52: re-declare size on a category-recovery (scale may change)
    // D-114: ПОЗИЦИИ уже загруженных кадров, которые остаются, в нужном порядке (первый —
    // обложка). Позиции, а не ключи: ключей у клиента нет вовсе, в `Item.photos` лежат URL'ы.
    // `undefined` — набор не трогаем; `[]` вместе с новыми фото — полная замена.
    keepPhotoIdx?: number[];
  },
): Promise<Item> {
  const form = new FormData();
  if (opts.photos?.length) appendPhotos(form, opts.photos);
  if (opts.title != null) form.append('title', opts.title);
  if (opts.description != null) form.append('description', opts.description);
  if (opts.conditionNote != null) form.append('condition_note', opts.conditionNote);
  if (opts.clarifyLabel != null) form.append('clarify_label', opts.clarifyLabel);
  if (opts.categoryId != null) form.append('category_id', String(opts.categoryId));
  if (opts.size != null) form.append('size', opts.size);
  // Повторяющееся поле — так же, как фильтры ленты шлют category_ids/conditions. Пустой список
  // осмыслен («не оставляем ни одного старого кадра»), но пустое поле FormData не отправит и
  // бэкенд прочитает молчание как «набор не трогаем». Поэтому шлём заведомо несуществующую
  // позицию: она отфильтруется по границам массива, а поле в запросе окажется.
  if (opts.keepPhotoIdx != null) {
    if (opts.keepPhotoIdx.length === 0) form.append('keep_photo_idx', '-1');
    for (const i of opts.keepPhotoIdx) form.append('keep_photo_idx', String(i));
  }
  return apiForm<Item>(`/items/${id}/resubmit`, form);
}

/** B-39: delete one of my items. Backend cascade-releases any live request/deal (no penalty) and
 * 423-blocks only on DISPUTED. Returns 204 → void. */
export function deleteItem(id: number): Promise<void> {
  return api<void>(`/items/${id}`, { method: 'DELETE' });
}
