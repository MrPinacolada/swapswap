import { api, apiForm } from './client'
import type {
  SeedCategoryCatalog,
  SeedChatMessage,
  SeedDeal,
  SeedIncoming,
  SeedItem,
  SeedProfile,
  SeedVisionHint,
} from '../types'

// D-86: внутри сессии CRM ходит ОБЫЧНЫМИ ручками приложения — теми же, что телефон. Отдельных
// «админских» копий нет намеренно: в `PATCH /users/me` живут склонение имени в падежи и
// валидация города, в загрузке аватара — EXIF-strip и ресайз. Вторая копия однажды разъедется,
// и первым симптомом будет «Написать Марина» вместо «Марине» на живом экране.

export function getSeedProfile(): Promise<SeedProfile> {
  return api<SeedProfile>('/users/me')
}

export function updateSeedProfile(body: {
  name?: string
  bio?: string
  district?: string
}): Promise<SeedProfile> {
  return api<SeedProfile>('/users/me', { method: 'PATCH', body: JSON.stringify(body) })
}

export function uploadSeedAvatar(file: File): Promise<SeedProfile> {
  const form = new FormData()
  form.append('file', file)
  return apiForm<SeedProfile>('/users/me/avatar', 'POST', form)
}

export function deleteSeedAvatar(): Promise<SeedProfile> {
  return api<SeedProfile>('/users/me/avatar', { method: 'DELETE' })
}

// ── Вещи ────────────────────────────────────────────────────────────────────────────────────

/** D-44: ручка отдаёт КАТАЛОГ (группы + атомарные категории), а не плоский список — так
 *  устроен и пикер в приложении. Здесь нужен только плоский срез для выпадающего списка. */
export function listCategories(): Promise<SeedCategoryCatalog> {
  return api<SeedCategoryCatalog>('/categories')
}

export function listMyItems(): Promise<SeedItem[]> {
  return api<SeedItem[]>('/items/mine')
}

/** D-67: подсказка по первому фото — группа и название. Тот же `POST /vision/detect`, который
 *  зовёт телефон, и тот же `flow=feed`: у ручки нет ни побочных эффектов, ни записи в базу.
 *
 *  Вызывающий обязан относиться к ответу как к ПОДСКАЗКЕ: подставлять только в пустое поле,
 *  которого не касался человек, и глотать любую ошибку. Сервер отвечает 200 с пустыми полями
 *  почти на всё (нет согласия, битый кадр, выключенный провайдер) — единственное, что реально
 *  прилетит ошибкой, это 429 на суточной квоте. */
export function detectVision(photo: File): Promise<SeedVisionHint> {
  const form = new FormData()
  form.append('flow', 'feed')
  form.append('photo', photo)
  return apiForm<SeedVisionHint>('/vision/detect', 'POST', form)
}

/** Публикация идёт РОВНО тем же `POST /items`, что и с телефона: та же суточная квота, тот же
 *  ресайз с EXIF-strip, та же постановка в нейромодерацию. Вещь появится в ленте только после
 *  вердикта — как у обычного человека, без привилегий (BA-гейт). */
export function createItem(body: {
  photos: File[]
  category_id: number
  title: string
  declared_condition: string
  condition_note?: string
  /** D-52: код из `size_scales`, НИКОГДА не собранный строкой. Не отправляем, если не выбран:
   *  размер на категории без шкалы — это 422 `size_not_applicable`. */
  size?: string
  description?: string
  /** B-55: точка передачи. Обе координаты или ни одной — половина уедет в 422. */
  pin_lat?: number
  pin_lon?: number
}): Promise<SeedItem> {
  const form = new FormData()
  for (const f of body.photos) form.append('photos', f)
  form.append('category_id', String(body.category_id))
  form.append('title', body.title)
  form.append('declared_condition', body.declared_condition)
  if (body.condition_note) form.append('condition_note', body.condition_note)
  if (body.size) form.append('size', body.size)
  if (body.description) form.append('description', body.description)
  if (body.pin_lat != null && body.pin_lon != null) {
    form.append('pin_lat', String(body.pin_lat))
    form.append('pin_lon', String(body.pin_lon))
  }
  return apiForm<SeedItem>('/items', 'POST', form)
}

/**
 * B-55: поставить, сдвинуть или снять точку передачи у УЖЕ опубликованной вещи.
 *
 * `null, null` = снять точку: вещь возвращается к грубым координатам аккаунта, а точный адрес
 * затирается в базе, а не остаётся лежать невидимым.
 *
 * Сервер валидирует ровно теми же правилами, что и публикация: обе координаты, согласие на гео и
 * «только свой город». Последнее заодно ловит перепутанный порядок пары — Казань с широтой 49
 * приземляется мимо города и возвращает `geo_pin_out_of_city`.
 */
export function setItemGeo(id: number, lat: number | null, lon: number | null): Promise<SeedItem> {
  return api<SeedItem>(`/items/${id}/geo`, {
    method: 'PATCH',
    body: JSON.stringify({ lat, lon }),
  })
}

export function deleteItem(id: number): Promise<unknown> {
  return api(`/items/${id}`, { method: 'DELETE' })
}

// ── Сделки и чат ────────────────────────────────────────────────────────────────────────────

export function listIncoming(): Promise<SeedIncoming[]> {
  return api<SeedIncoming[]>('/deals/incoming')
}

export function listDeals(): Promise<SeedDeal[]> {
  return api<SeedDeal[]>('/deals')
}

export function acceptDeal(id: number): Promise<SeedDeal> {
  return api<SeedDeal>(`/deals/${id}/accept`, { method: 'POST' })
}

export function declineDeal(id: number): Promise<SeedDeal> {
  return api<SeedDeal>(`/deals/${id}/decline`, { method: 'POST' })
}

/** «Я отдала» — половина двухфазного подтверждения передачи. Вторую половину жмёт получатель. */
export function giverConfirm(id: number): Promise<SeedDeal> {
  return api<SeedDeal>(`/deals/${id}/giver-confirm`, { method: 'POST' })
}

/**
 * Отмена живой сделки посевным аккаунтом.
 *
 * Без неё флоу обрывался на самом больном месте: человек принял вещь и пропал, а закрыть сделку
 * из админки нечем — вещь висит в RESERVED, у получателя ЗАМОРОЖЕНЫ баллы, и всё это стоит до
 * срабатывания воркера-таймаута. Отмена возвращает баллы (RELEASE) и вещь в ленту.
 */
export function cancelDeal(id: number): Promise<SeedDeal> {
  return api<SeedDeal>(`/deals/${id}/cancel`, { method: 'POST' })
}

/**
 * «Есть проблема» (T7) от лица посевного: замораживает таймеры и уводит сделку к модератору.
 * Нужна там, где отмена не годится — человек не пришёл, ведёт себя странно, спорит о состоянии.
 */
export function disputeDeal(id: number): Promise<SeedDeal> {
  return api<SeedDeal>(`/deals/${id}/dispute`, { method: 'POST' })
}

export function listChat(dealId: number): Promise<SeedChatMessage[]> {
  return api<SeedChatMessage[]>(`/deals/${dealId}/chat`)
}

export function sendChat(dealId: number, text: string): Promise<SeedChatMessage> {
  return api<SeedChatMessage>(`/deals/${dealId}/chat`, {
    method: 'POST',
    body: JSON.stringify({ text }),
  })
}
