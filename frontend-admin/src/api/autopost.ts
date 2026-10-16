import { saveBlob } from '../lib/download'
import { api, apiBlob, apiForm } from './client'

// D-175 / D-176: автопостинг в Telegram-канал. Контракт — docs/research/tg-autopost-2026-10-07
// §11 (источник правды для CRM; бэк реализует ровно так). Типы живут здесь, а не в общем
// types.ts: раздел самодостаточный, и ручки больше нигде не нужны.

/** §18 (D-184): `zodiac_look` — образ по знаку зодиака, тот же путь, что у образа дня. */
export type AutopostKind = 'daily_look' | 'deal_done' | 'zodiac_look'

/** §18.4: повод поста рубрики. `season` — день смены знака, `weekly` — «знак дня» по расписанию,
 *  `manual` — кнопка в карточке знака. У других видов null. */
export type AutopostOccasion = 'season' | 'weekly' | 'manual'

/** §18.8: у шаблона текста рубрики метка «для сезонного поста»; у остальных видов null. */
export type AutopostTemplateOccasion = 'season'

/** Знак на посте (§18.8). Полный профиль знака — `AutopostZodiacSign` в обзоре. */
export interface AutopostSign {
  key: string
  name: string
  glyph: string
}

export type AutopostStatus =
  | 'draft'
  | 'approved'
  | 'publishing'
  | 'published'
  | 'failed'
  | 'rejected'
  | 'expired'
  | 'removed'

export interface AutopostPlaceholder {
  name: string
  label: string
  description: string
  required: boolean
  example: string
}

export interface AutopostTextTemplate {
  id: number
  kind: AutopostKind
  name: string
  body: string
  is_active: boolean
  archived_at: string | null
  placeholders: string[]
  updated_at: string
  /** Кто правил последним. В §11 тип не уточнён: бэк может отдать имя или id. */
  updated_by: string | number | null
  /** §18.8: `season` — шаблон для поста в день смены знака (только у `zodiac_look`). */
  occasion: AutopostTemplateOccasion | null
}

export interface AutopostPreview {
  text: string
  length: number
  warnings: string[]
}

export interface AutopostCreativeTemplate {
  id: number
  kind: AutopostKind
  key: string
  png_url: string
  layouts: number[]
  is_active: boolean
}

/** §12.1: пэкшот вещи образа. `pending` — воркер делает; `failed` — причина в `packshot_error`. */
export type AutopostPackshotStatus = 'none' | 'pending' | 'done' | 'failed'

/** §14.5: автораскладка вещи на холсте — левый верх и размер неповёрнутого бокса в пикселях
 *  холста, наклон слота (по часовой, как CSS `rotate`) и семантический слой. */
export interface AutopostAutoPlacement {
  product_id: number
  x: number
  y: number
  w: number
  h: number
  deg: number
  z: number
}

export interface AutopostLookMember {
  product_id: number
  /** null — товар удалён из каталога после поста. */
  title: string | null
  store_name: string | null
  photo_url: string | null
  admin_url: string | null
  packshot_status: AutopostPackshotStatus
  packshot_url: string | null
  packshot_error: string | null
  /** §14.5: слот в образе; размер пэкшота и поза на холсте есть, когда пэкшоты всех вещей
   *  готовы и у шаблона есть холст. */
  slot: string
  packshot_w: number | null
  packshot_h: number | null
  auto: AutopostAutoPlacement | null
  /** §18.3: скор вещи под знак 0..1 (только у `zodiac_look`; у образа дня null). */
  sign_score: number | null
}

/** §14.2: дельта вещи поверх автораскладки — как раскладка образа в гардеробе: `dx`/`dy` в долях
 *  холста (−1…1), `scale` 0.5…2, `deg` поверх наклона слота, `z` — счётчик выноса наверх. */
export interface AutopostLayoutItem {
  product_id: number
  dx: number
  dy: number
  scale: number
  deg: number
  z: number | null
}

export interface AutopostLayout {
  auto: boolean
  items: AutopostLayoutItem[]
}

/** §14.5: холст шаблона на подложке креатива (пиксели подложки `canvas_w × canvas_h`). */
export interface AutopostScene {
  x: number
  y: number
  w: number
  h: number
  canvas_w: number
  canvas_h: number
}

/** §13.8: кто собрал образ. `ok` — Opus (бейдж «Стилист: Opus»), иначе подборщик по правилам,
 *  без настроения. `why` — фраза модели для модератора, почему вещи вместе. */
export interface AutopostLookStylist {
  ok: boolean
  why: string | null
}

/** §16: картинка образа дня от GPT. `pending` — воркер рисует (30–90 с); `done` — встала как
 *  своя картинка (§15, `image_custom: true`); `failed` — причина в `error`, автоповтора нет.
 *  Зависший `pending` старше 15 минут бэк отдаёт как `failed` при чтении. */
export type AutopostGptImageStatus = 'pending' | 'done' | 'failed'

export interface AutopostGptImage {
  status: AutopostGptImageStatus
  error: string | null
  started_at: string | null
  /** Текущая своя картинка поста нарисована GPT (бейдж «картинка GPT»); повтор поверх неё
   *  флаг не снимает, ручная загрузка снимает запись целиком. */
  applied: boolean
}

export interface AutopostDealInfo {
  id: number
  /** null — у несобравшегося поста значений нет. */
  city: string | null
  category: string | null
  settled_by: string | null
  settled_at: string | null
}

export interface AutopostPost {
  id: number
  kind: AutopostKind
  status: AutopostStatus
  text: string
  image_url: string | null
  data: Record<string, unknown> | null
  for_date: string | null
  deal_id: number | null
  post_look_public_id: string | null
  text_template_id: number | null
  creative_template_id: number | null
  version: number
  scheduled_for: string | null
  published_at: string | null
  tg_message_url: string | null
  fail_reason: string | null
  decided_by: string | number | null
  decided_at: string | null
  created_at: string
  /** `stylist` — null у постов, собранных до §13. `hero_product_id` — вещь, по которой узнаётся
   *  знак (§18.4, только у `zodiac_look`). */
  look: {
    members: AutopostLookMember[]
    stylist?: AutopostLookStylist | null
    hero_product_id: number | null
  } | null
  deal: AutopostDealInfo | null
  /** §18.8: знак и повод поста рубрики; у других видов null. */
  sign: AutopostSign | null
  occasion: AutopostOccasion | null
  flags: { account_deleted: boolean }
  /** §12.2: внеочередной образ — одобренный уходит сразу, не сгорает в конце дня. */
  out_of_turn: boolean
  /** §12.1: пэкшоты всех вещей готовы и креатив из них — образ можно публиковать. */
  packshot_ready: boolean
  /** §14.2: раскладка холста (null — руками не двигали), холст шаблона (null у шаблона со
   *  слотами и у сделки) и «креатив нарисован из текущих пэкшотов и текущей раскладки» — только
   *  тогда образ дня публикуется (включает `packshot_ready`). */
  layout: AutopostLayout | null
  scene: AutopostScene | null
  layout_ready: boolean
  /** §15: вместо собранного креатива в канал уйдёт картинка модератора. Тогда `image_url` — она,
   *  а `packshot_ready` и `layout_ready` приходят `true` (гейты §12 и §14 не действуют);
   *  собранный креатив лежит под ней, «Вернуть собранный» снимает её без перерисовки. */
  image_custom: boolean
  /** §16.6: состояние картинки GPT (null — не запускали). «Своя картинка» руками и «Вернуть
   *  собранный» сбрасывают в null; при `done` `image_custom === true` и `image_url` — она. */
  gpt_image: AutopostGptImage | null
  /** §16.6: почему «Нарисовать GPT» недоступна (выключено, нет ключа); null — доступна. */
  gpt_image_reason: string | null
  /** Подпись под вещами для картинки GPT (владелец 12.10): правка модератора или фраза стилиста;
   *  null — строки на картинке не будет. Только у образа дня. */
  image_subtitle: string | null
  /** Подпись правили руками (иначе это фраза стилиста как есть). */
  image_subtitle_edited: boolean
}

export interface AutopostPostPage {
  items: AutopostPost[]
  total: number
}

// ── §18: обзор рубрики «образы по знакам зодиака» ─────────────────────────────────────────────

export type AutopostZodiacVerdict = 'ok' | 'thin' | 'none'

/** Группы покрытия каталога (§18.8): верх, низ, платья, верхняя одежда, обувь. */
export type AutopostCoverageGroup = 'TOPS' | 'BOTTOMS' | 'DRESSES' | 'OUTERWEAR' | 'FOOTWEAR'

/** Покрытие каталога под знак: сильные вещи (скор ≥ 0.5) по группам, доля размеченных в пуле,
 *  кандидаты в hero (скор ≥ 0.7), число магазинов-источников, вердикт BA (§18.8) и заметки
 *  словами («нет обуви»). Кэш 5 минут на бэке. */
export interface AutopostCoverage {
  groups: Record<AutopostCoverageGroup, { strong: number; total: number }>
  tagged_share: number
  hero_candidates: number
  connectors: number
  verdict: AutopostZodiacVerdict
  notes: string[]
}

export interface AutopostZodiacPostRef {
  id: number
  status: AutopostStatus
  for_date: string | null
  occasion: AutopostOccasion | null
}

export interface AutopostZodiacLastPost extends AutopostZodiacPostRef {
  published_at: string | null
  fail_reason: string | null
}

export interface AutopostZodiacSign extends AutopostSign {
  name_gen: string
  name_dat: string
  /** `MM-DD`. Готовая строка дат — `dates_text` («23 октября – 21 ноября»). */
  starts: string
  ends: string
  dates_text: string
  archetype: string
  /** 5 hex для свотчей. */
  palette: string[]
  words: { colors: string; materials: string; style: string; avoid: string }
  hero_rule: string
  is_season: boolean
  coverage: AutopostCoverage
  /** Живой пост знака (`draft|approved|publishing`): один на знак, пока он есть — «Собрать» закрыта. */
  live_post: AutopostZodiacPostRef | null
  last_post: AutopostZodiacLastPost | null
  posts_total: number
}

export interface AutopostZodiacOverview {
  today: string
  season: { key: string; name: string; glyph: string; starts: string; ends: string }
  next: { key: string; name: string; glyph: string; starts: string }
  schedule: {
    /** `AUTOPOST_ZODIAC_ENABLED`: крон рубрики. */
    enabled: boolean
    /** `AUTOPOST_ENABLED`: весь автопостинг; крон рубрики требует оба. */
    autopost_enabled: boolean
    /** ISO-дни недели «знака дня», 1 = понедельник. Пусто — только сезонные посты. */
    weekdays: number[]
    next_auto: string | null
  }
  signs: AutopostZodiacSign[]
}

const BASE = '/admin/autopost'

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') q.set(k, String(v))
  const s = q.toString()
  return s ? `?${s}` : ''
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return api<T>(`${BASE}${path}`, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
}

// ── Плейсхолдеры и шаблоны текста ──────────────────────────────────────────────────────────────

export function listPlaceholders(kind: AutopostKind): Promise<AutopostPlaceholder[]> {
  return api<AutopostPlaceholder[]>(`${BASE}/placeholders${qs({ kind })}`)
}

export function listTextTemplates(opts: { kind?: AutopostKind; archived?: boolean } = {}): Promise<AutopostTextTemplate[]> {
  return api<AutopostTextTemplate[]>(`${BASE}/text-templates${qs({ kind: opts.kind, archived: opts.archived ?? false })}`)
}

/** `occasion` принимается только у `zodiac_look` (§18.8); у остальных видов не передаём. */
export function createTextTemplate(body: {
  kind: AutopostKind
  name: string
  body: string
  is_active: boolean
  occasion?: AutopostTemplateOccasion | null
}): Promise<AutopostTextTemplate> {
  return post<AutopostTextTemplate>('/text-templates', body)
}

export function updateTextTemplate(
  id: number,
  patch: {
    name?: string
    body?: string
    is_active?: boolean
    archived?: boolean
    occasion?: AutopostTemplateOccasion | null
  },
): Promise<AutopostTextTemplate> {
  return api<AutopostTextTemplate>(`${BASE}/text-templates/${id}`, { method: 'PATCH', body: JSON.stringify(patch) })
}

export function previewTextTemplate(kind: AutopostKind, body: string): Promise<AutopostPreview> {
  return post<AutopostPreview>('/text-templates/preview', { kind, body })
}

// ── Креативы ───────────────────────────────────────────────────────────────────────────────────

export function listCreativeTemplates(kind?: AutopostKind): Promise<AutopostCreativeTemplate[]> {
  return api<AutopostCreativeTemplate[]>(`${BASE}/creative-templates${qs({ kind })}`)
}

// ── Посты ──────────────────────────────────────────────────────────────────────────────────────

/** `status` — один статус или несколько через запятую (вкладка «Отклонённые и ошибки»). */
export function listPosts(opts: {
  status?: AutopostStatus | AutopostStatus[]
  kind?: AutopostKind
  page?: number
  limit?: number
}): Promise<AutopostPostPage> {
  const status = Array.isArray(opts.status) ? opts.status.join(',') : opts.status
  return api<AutopostPostPage>(
    `${BASE}/posts${qs({ status, kind: opts.kind, page: opts.page ?? 1, limit: opts.limit ?? 20 })}`,
  )
}

export function getPost(id: number): Promise<AutopostPost> {
  return api<AutopostPost>(`${BASE}/posts/${id}`)
}

export function editPostText(id: number, text: string, version: number): Promise<AutopostPost> {
  return api<AutopostPost>(`${BASE}/posts/${id}`, { method: 'PATCH', body: JSON.stringify({ text, version }) })
}

/** Подпись под вещами для следующей генерации GPT. `reset` — вернуть фразу стилиста. */
export function setPostImageSubtitle(
  id: number,
  body: { subtitle?: string; reset?: boolean; version: number },
): Promise<AutopostPost> {
  return api<AutopostPost>(`${BASE}/posts/${id}/image-subtitle`, { method: 'PUT', body: JSON.stringify(body) })
}

export function regeneratePost(
  id: number,
  body: { text_template_id?: number; creative_template_id?: number; version: number },
): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/regenerate`, body)
}

export function approvePost(id: number, version: number): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/approve`, { version })
}

export function unapprovePost(id: number, version: number): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/unapprove`, { version })
}

export function rejectPost(id: number, reason: string, version: number): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/reject`, { reason, version })
}

export function testSendPost(id: number): Promise<{ ok: boolean; error?: string | null }> {
  return post<{ ok: boolean; error?: string | null }>(`/posts/${id}/test-send`)
}

export function retryPost(id: number): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/retry`)
}

export function markPostPublished(id: number, tgMessageUrl?: string): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/mark-published`, tgMessageUrl ? { tg_message_url: tgMessageUrl } : {})
}

export function removePost(id: number): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/remove`)
}

export function generateDailyLook(opts: { outOfTurn?: boolean } = {}): Promise<AutopostPost> {
  return post<AutopostPost>('/generate', { kind: 'daily_look', out_of_turn: opts.outOfTurn ?? false })
}

// ── §18: рубрика «образы по знакам зодиака» ───────────────────────────────────────────────────

/** Обзор вкладки «Звёзды»: сезон, расписание, 12 знаков с покрытием каталога и постами. */
export function getZodiacOverview(): Promise<AutopostZodiacOverview> {
  return api<AutopostZodiacOverview>(`${BASE}/zodiac`)
}

/** «Собрать образ» в карточке знака (модератор, `occasion='manual'`). 409 `autopost_sign_busy` —
 *  у знака уже живой пост; 422 — неизвестный знак; не собрался — пост `failed` с `fail_reason`. */
export function generateZodiacLook(sign: string): Promise<AutopostPost> {
  return post<AutopostPost>('/generate', { kind: 'zodiac_look', sign })
}

/** §12.1: «Пэкшотить» (без `productId` — все вещи без готового пэкшота) или «Пэкшотить заново»
 *  одну вещь (платно). 409: `autopost_packshot_disabled` / `_in_progress`. */
export function packshotPost(id: number, version: number, productId?: number): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/packshot`, productId == null ? { version } : { version, product_id: productId })
}

/** §14.3: «Сохранить и перерисовать» — раскладка целиком; сервер перерисовывает креатив и сцену
 *  синхронно. 422 `autopost_layout_invalid`, 409 `autopost_packshot_required` / версия. */
export function setPostLayout(id: number, version: number, items: AutopostLayoutItem[]): Promise<AutopostPost> {
  return api<AutopostPost>(`${BASE}/posts/${id}/layout`, { method: 'PATCH', body: JSON.stringify({ version, items }) })
}

/** §14.3: «Сбросить» — к автораскладке, с перерисовкой. */
export function resetPostLayout(id: number, version: number): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/layout/reset`, { version })
}

// ── §15: своя картинка вместо собранного креатива ─────────────────────────────────────────────

/** «Своя картинка»: JPEG или PNG до 8 МБ, только `draft|approved`. 422 `autopost_image_invalid`
 *  с человеческим `message` (не картинка, сторона меньше 300 px, пропорции больше 1:20);
 *  409 — чужая версия или не тот статус, как у остальных действий. Повтор заменяет прежнюю. */
export function uploadPostImage(id: number, version: number, file: File): Promise<AutopostPost> {
  const form = new FormData()
  form.append('file', file)
  form.append('version', String(version))
  return apiForm<AutopostPost>(`${BASE}/posts/${id}/image`, 'POST', form)
}

/** «Вернуть собранный»: снимает свою картинку, собранный креатив показывается снова без перерисовки. */
export function clearPostImage(id: number, version: number): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/image/clear`, { version })
}

/** §16.6: «Нарисовать GPT» — только образы (`isLookKind`) в `draft|approved`, платно, повтор заменяет
 *  прежнюю. Ответ — пост с `gpt_image.status === 'pending'`; итог приходит опросом. 409 версии и
 *  статуса как у остальных; 409 `autopost_gpt_image_unavailable` (message почему) и
 *  `autopost_gpt_image_busy`, 429 `autopost_quota` — потолок дня. */
export function requestGptImage(id: number, version: number): Promise<AutopostPost> {
  return post<AutopostPost>(`/posts/${id}/gpt-image`, { version })
}

/** §15.6: «Скачать фото» — один ZIP с фото вещей образа и готовыми пэкшотами (у сделки одно
 *  фото), любой статус поста. Под сессией, как CSV «Денег»: fetch + blob + ссылка с `download`.
 *  Пустой состав — 404 от бэка, уходит в тост. */
export async function downloadPostPhotos(id: number): Promise<void> {
  saveBlob(await apiBlob(`${BASE}/posts/${id}/photos.zip`), `post-${id}.zip`)
}
