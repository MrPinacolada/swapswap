import type { PhotoFile } from './items';
import { api, apiForm } from './client';
import type {
  Look,
  LookSlot,
  LookTryOnAccepted,
  WardrobeCustomCategory,
  WardrobeDisplayMode,
  WardrobeItem,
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

function toPage(res: WardrobePage | WardrobeItem[]): WardrobePage {
  if (!Array.isArray(res)) return res;
  // Старый бэк. Считаем ровно по тому же правилу, что и сервер (D-94: полка приоритетнее
  // группы), чтобы форма ответа не зависела от того, кто его собрал.
  const by_group: Record<string, number> = {};
  const by_category: Record<string, number> = {};
  let own_total = 0;
  for (const it of res) {
    if (it.source_type === 'OWN') own_total += 1;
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

/** Re-queue background removal — only valid when bg_status is FAILED (409 otherwise). */
export function retryWardrobeBgRemoval(id: number): Promise<WardrobeItem> {
  return api<WardrobeItem>(`/wardrobe/items/${id}/retry-bg-removal`, { method: 'POST' });
}

/** Looks (D-66): compose garments into slotted outfits. Every mutation returns the full Look — the
 * client replaces its in-memory copy wholesale (no partial patching). Try-on is a separate slice. */

export function getLooks(): Promise<Look[]> {
  return api<Look[]>('/wardrobe/looks');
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

/** §4.1: start the look try-on chain (multipart body photo). 202 → progress and the result arrive
 * over WS; the body shot is stored RF-first and deleted server-side right after the chain (ст.18
 * ч.5). 403 consent · 429 quota (pre-flight, ноль foreign-вызовов) · 422 план (пусто/больше капа). */
export function tryOnLook(lookId: number, file: PhotoFile): Promise<LookTryOnAccepted> {
  const form = new FormData();
  // RN FormData accepts a {uri,name,type} file object; TS only knows Blob.
  form.append('file', { uri: file.uri, name: file.name, type: file.type } as unknown as Blob);
  return apiForm<LookTryOnAccepted>(`/wardrobe/looks/${lookId}/tryon`, form);
}
