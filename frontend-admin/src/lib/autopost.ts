import { ApiError } from '../api/client'
import type { AutopostKind, AutopostPlaceholder, AutopostPost, AutopostStatus } from '../api/autopost'
import type { SubNavItem } from '../components/ui'
import { auth } from '../stores/auth'

// Общая грамматика раздела «Автопостинг» (D-175/D-176, спек tg-autopost-2026-10-07 §2, §7).
// Проверки здесь — ЗЕРКАЛО серверных (§2) для подсказки по ходу набора. Авторитет — ответ бэка:
// сохранение не блокируется клиентской проверкой, ошибка 422 показывается у поля как есть.

/** Лимит подписи к фото в Telegram. */
export const CAPTION_LIMIT = 1024

export const AUTOPOST_SUBNAV: SubNavItem[] = [
  { key: 'queue', label: 'Очередь', to: '/autopost' },
  { key: 'zodiac', label: 'Звёзды', to: '/autopost/zodiac' },
  { key: 'text', label: 'Шаблоны текста', to: '/autopost/text-templates' },
  { key: 'creative', label: 'Шаблоны креативов', to: '/autopost/creatives' },
]

/** Порядок видов во всех фильтрах и вкладках раздела: образы рядом, сделки последними. */
export const AUTOPOST_KINDS: AutopostKind[] = ['daily_look', 'zodiac_look', 'deal_done']

/** Волна 7 (4.2): при выключенном Даром вид «Сделка Даром» не предлагается (сервер его не создаёт). */
export function offeredKinds(): AutopostKind[] {
  return auth.daromOff ? AUTOPOST_KINDS.filter((k) => k !== 'deal_done') : AUTOPOST_KINDS
}

export function isAutopostKind(v: unknown): v is AutopostKind {
  return typeof v === 'string' && (AUTOPOST_KINDS as string[]).includes(v)
}

export const KIND_LABEL: Record<AutopostKind, string> = {
  daily_look: 'Образ дня',
  zodiac_look: 'Знак зодиака',
  deal_done: 'Сделка Даром',
}

/** Подпись кнопки под постом в канале (§5): в превью показываем ту же. */
export const KIND_BUTTON: Record<AutopostKind, string> = {
  daily_look: 'Примерить образ',
  zodiac_look: 'Примерить образ',
  deal_done: 'Отдать или забрать вещь',
}

/**
 * §18.1: «это образ» — один предикат на образ дня и образ по знаку. Пэкшоты, раскладка, картинка
 * GPT, подпись на картинке, опрос очереди и гейты публикации смотрят сюда, а не на `daily_look`
 * (UX-блокер 1: иначе пост рубрики выглядел бы как сделка, без пэкшотов и «Опубликовать» без гейта).
 */
export function isLookKind(kind: AutopostKind): boolean {
  return kind === 'daily_look' || kind === 'zodiac_look'
}

/** Глиф знака текстом, не эмодзи: у U+2648…U+2653 эмодзи-представление по умолчанию, и без
 *  селектора VS15 браузер на Mac рисует цветной квадратик вместо символа. */
export function glyphText(glyph: string): string {
  return glyph ? `${glyph}︎` : ''
}

/** Бейдж знака в шапке карточки поста: «♏ Скорпион», у сезонного «♏ Скорпион · сезон». */
export function signBadge(post: Pick<AutopostPost, 'sign' | 'occasion'>): string | null {
  if (!post.sign) return null
  const base = `${glyphText(post.sign.glyph)} ${post.sign.name}`
  return post.occasion === 'season' ? `${base} · сезон` : base
}

export const OCCASION_LABEL: Record<NonNullable<AutopostPost['occasion']>, string> = {
  season: 'день смены знака',
  weekly: 'знак дня по расписанию',
  manual: 'собран кнопкой',
}

/** Вкладка очереди, где лежит пост этого статуса (null — «Ждут», без `tab` в адресе). */
export function queueTabFor(status: AutopostStatus): 'approved' | 'published' | 'closed' | null {
  if (status === 'draft') return null
  if (status === 'approved' || status === 'publishing') return 'approved'
  if (status === 'published') return 'published'
  return 'closed'
}

/** Ссылка в очередь на посты рубрики: `/autopost?kind=zodiac_look[&tab=…]`. */
export function zodiacQueueLink(status?: AutopostStatus): { path: string; query: Record<string, string> } {
  const query: Record<string, string> = { kind: 'zodiac_look' }
  const tab = status ? queueTabFor(status) : null
  if (tab) query.tab = tab
  return { path: '/autopost', query }
}

const WEEKDAY_PL = ['понедельникам', 'вторникам', 'средам', 'четвергам', 'пятницам', 'субботам', 'воскресеньям']

/** ISO-дни недели → «по пятницам», «по вторникам и пятницам», «по понедельникам, средам и пятницам». */
export function weekdaysText(days: number[]): string {
  const words = [...new Set(days)]
    .filter((d) => d >= 1 && d <= 7)
    .sort((a, b) => a - b)
    .map((d) => WEEKDAY_PL[d - 1]!)
  if (!words.length) return ''
  if (words.length === 1) return `по ${words[0]}`
  return `по ${words.slice(0, -1).join(', ')} и ${words[words.length - 1]}`
}

export const STATUS_BADGE: Record<AutopostStatus, { label: string; cls: string }> = {
  draft: { label: 'Ждёт решения', cls: 'warn' },
  approved: { label: 'Запланирован', cls: 'rose' },
  publishing: { label: 'Уходит в канал', cls: 'rose' },
  published: { label: 'В канале', cls: 'green' },
  failed: { label: 'Ошибка отправки', cls: 'danger' },
  rejected: { label: 'Отклонён', cls: 'grey' },
  expired: { label: 'Сгорел', cls: 'grey' },
  removed: { label: 'Снят из канала', cls: 'grey' },
}

// ── Время: всё расписание канала живёт по Москве (§4–§5), показываем его так же ──────────────

const MSK_DT = new Intl.DateTimeFormat('ru-RU', {
  timeZone: 'Europe/Moscow',
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
})
const MSK_DAY = new Intl.DateTimeFormat('ru-RU', { timeZone: 'UTC', day: 'numeric', month: 'long', weekday: 'short' })

/** «9 окт., 11:00 МСК». */
export function fmtMsk(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return `${MSK_DT.format(d).replace(' в ', ', ')} МСК`
}

/** DATE «2026-10-09» → «чт, 9 октября». Дата без времени: разбираем как UTC-полночь. */
export function fmtForDate(day: string | null | undefined): string {
  if (!day) return ''
  const d = new Date(`${day.slice(0, 10)}T00:00:00Z`)
  return Number.isNaN(d.getTime()) ? day : MSK_DAY.format(d)
}

// Короткие даты рубрики (§18.7): «12 окт», «пт, 24 окт», «23 окт – 21 ноя». Intl для ru ставит
// точку после сокращённого месяца («окт.»), в строке состояния она читается как конец фразы —
// снимаем. Тире между датами короткое: длинное в CRM запрещено той же проверкой, что и в постах.
const DAY_SHORT = new Intl.DateTimeFormat('ru-RU', { timeZone: 'UTC', day: 'numeric', month: 'short' })
const DAY_SHORT_WD = new Intl.DateTimeFormat('ru-RU', {
  timeZone: 'UTC',
  weekday: 'short',
  day: 'numeric',
  month: 'short',
})

function utcDay(day: string): Date | null {
  const d = new Date(`${day.slice(0, 10)}T00:00:00Z`)
  return Number.isNaN(d.getTime()) ? null : d
}

/** DATE → «12 окт». */
export function fmtDayShort(day: string | null | undefined): string {
  if (!day) return ''
  const d = utcDay(day)
  return d ? DAY_SHORT.format(d).replace(/\./g, '') : day
}

/** DATE → «пт, 24 окт». */
export function fmtDayShortWd(day: string | null | undefined): string {
  if (!day) return ''
  const d = utcDay(day)
  return d ? DAY_SHORT_WD.format(d).replace(/\./g, '') : day
}

/** Две DATE → «23 окт – 21 ноя». */
export function fmtDayRange(from: string, to: string): string {
  return `${fmtDayShort(from)} – ${fmtDayShort(to)}`
}

// ── Подпись в формате Telegram HTML ─────────────────────────────────────────────────────────────

const ALLOWED_TAGS = new Set(['b', 'i', 'u', 's'])
const TAG_RE = /<\/?([a-zA-Z][a-zA-Z0-9-]*)(\s[^<>]*)?\/?>/g

/** Код вне Unicode (`&#0;`, больше 0x10FFFF) — `fromCodePoint` бросил бы RangeError. */
function safeCodePoint(n: number): string {
  return n >= 1 && n <= 0x10ffff ? String.fromCodePoint(n) : '\ufffd'
}

function decodeEntities(s: string): string {
  return s
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#0*39;|&#x0*27;|&apos;/gi, "'")
    .replace(/&#(\d+);/g, (_, n: string) => safeCodePoint(Number(n)))
    .replace(/&#x([0-9a-f]+);/gi, (_, n: string) => safeCodePoint(parseInt(n, 16)))
    .replace(/&amp;/g, '&')
}

export interface CaptionSegment {
  text: string
  b: boolean
  i: boolean
  u: boolean
  s: boolean
}

/**
 * Разбор подписи для превью БЕЗ v-html: текст идёт текстовыми узлами, из разметки понимаем
 * только `<b> <i> <u> <s>`. Любой другой тег остаётся видимым текстом — так модератор увидит
 * ровно то, на что ругнётся сервер (`autopost_bad_markup`).
 */
export function parseCaption(html: string): CaptionSegment[] {
  const out: CaptionSegment[] = []
  const st = { b: 0, i: 0, u: 0, s: 0 }
  let last = 0
  const push = (raw: string) => {
    if (!raw) return
    out.push({ text: decodeEntities(raw), b: st.b > 0, i: st.i > 0, u: st.u > 0, s: st.s > 0 })
  }
  for (const m of html.matchAll(TAG_RE)) {
    const name = m[1]!.toLowerCase()
    const idx = m.index ?? 0
    if (!ALLOWED_TAGS.has(name) || m[2]) continue // чужой тег или с атрибутами — оставляем текстом
    push(html.slice(last, idx))
    const key = name as keyof typeof st
    st[key] = Math.max(0, st[key] + (m[0].startsWith('</') ? -1 : 1))
    last = idx + m[0].length
  }
  push(html.slice(last))
  return out
}

/** Длина подписи так, как её считает Telegram: без тегов, с раскрытыми сущностями, в UTF-16. */
export function captionLength(html: string): number {
  return parseCaption(html).reduce((n, seg) => n + seg.text.length, 0)
}

// ── Проверки §2 ───────────────────────────────────────────────────────────────────────────────

export type CheckCode =
  | 'autopost_placeholder_unknown'
  | 'autopost_placeholder_missing'
  | 'autopost_too_long'
  | 'autopost_banned_word'
  | 'autopost_bad_markup'

export interface CheckIssue {
  code: CheckCode | string
  text: string
}

const BANNED: { re: RegExp; word: string }[] = [
  { re: /сосед/i, word: 'сосед' },
  { re: /рядом/i, word: 'рядом' },
  { re: /в\s+тво[её]м\s+районе/i, word: 'в твоём районе' },
  { re: /матч/i, word: 'матч' },
  { re: /обмен/i, word: 'обмен' },
]
const EM_DASH = '—'

const PH_RE = /\{\{\s*([^{}\s]*)\s*\}\}/g

/**
 * Обязательный плейсхолдер на месте, если стоит любая его форма — как `REQUIRED_ALIASES` на
 * сервере: город в середине фразы пишут «{{city_in}}» / «{{city_from}}», это тот же город.
 */
const REQUIRED_ALIASES: Record<string, string[]> = { city: ['city_in', 'city_from'] }

/** `&` не в составе сущности и `<`, с которого не начинается разрешённый тег — Telegram их не разбирает. */
const RAW_AMP_RE = /&(?!(?:amp|lt|gt|quot|#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6});)/
const NUM_ENTITY_RE = /&#(?:([0-9]{1,7})|[xX]([0-9a-fA-F]{1,6}));/g

/** Числовые сущности вне Unicode (`&#0;`, больше 0x10FFFF, суррогаты) — сервер их не пустит. */
function hasBadEntity(text: string): boolean {
  for (const m of text.matchAll(NUM_ENTITY_RE)) {
    const code = m[1] !== undefined ? Number(m[1]) : parseInt(m[2]!, 16)
    if (code < 1 || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff)) return true
  }
  return false
}

/** Разрешённые теги закрыты и вложены правильно — как `_unbalanced_tags` на сервере. */
function tagsUnbalanced(text: string): boolean {
  const stack: string[] = []
  for (const m of text.matchAll(/<(\/?)(b|i|u|s)>/g)) {
    if (!m[1]) stack.push(m[2]!)
    else if (stack.pop() !== m[2]) return true
  }
  return stack.length > 0
}
const BARE_LT_RE = /<(?!\/?(?:b|i|u|s)>)/

/** Текст для поиска запрещённых слов, как на сервере: без тегов, с раскрытыми сущностями, любые
 * пробелы (неразрывный, несколько подряд, перевод строки) — один пробел. */
function normalizedForWords(text: string): string {
  return decodeEntities(text.replace(/<\/?(?:b|i|u|s)>/g, '')).replace(/\s+/g, ' ')
}

/** Имена плейсхолдеров в теле шаблона, по порядку и без повторов. */
export function placeholdersIn(body: string): string[] {
  const seen = new Set<string>()
  for (const m of body.matchAll(PH_RE)) seen.add(m[1] ?? '')
  return [...seen]
}

function q(s: string): string {
  return `«${s}»`
}

/** Слова, длинное тире и разметка: общее для шаблона и для готового текста поста. */
export function checkCommon(text: string): CheckIssue[] {
  const issues: CheckIssue[] = []
  const plain = normalizedForWords(text)
  const words = BANNED.filter((b) => b.re.test(plain)).map((b) => q(b.word))
  if (plain.includes(EM_DASH)) words.push('длинное тире') // и `&#8212;` тоже
  if (words.length) issues.push({ code: 'autopost_banned_word', text: `Нельзя: ${words.join(', ')}.` })
  const bad = new Set<string>()
  for (const m of text.matchAll(TAG_RE)) {
    if (!ALLOWED_TAGS.has(m[1]!.toLowerCase()) || m[2]) bad.add(m[0])
  }
  if (bad.size) {
    issues.push({
      code: 'autopost_bad_markup',
      text: `Из разметки можно только <b>, <i>, <u>, <s>. Лишнее: ${[...bad].slice(0, 3).join(' ')}`,
    })
  }
  if (!bad.size && tagsUnbalanced(text)) {
    issues.push({
      code: 'autopost_bad_markup',
      text: 'Каждый тег закрой, вложенные закрывай в обратном порядке: <b><i>…</i></b>.',
    })
  }
  if (hasBadEntity(text)) {
    issues.push({ code: 'autopost_bad_markup', text: 'Числовой код символа вне диапазона.' })
  }
  const chars = [RAW_AMP_RE.test(text) ? '&' : '', BARE_LT_RE.test(text) ? '<' : ''].filter(Boolean)
  if (chars.length) {
    issues.push({
      code: 'autopost_bad_markup',
      text: `Одиночные ${chars.join(' и ')} Telegram не примет: пиши &amp; вместо & и &lt; вместо <.`,
    })
  }
  return issues
}

/** Проверка тела шаблона по реестру плейсхолдеров вида (длину считает превью сервера). */
export function checkTemplateBody(body: string, registry: AutopostPlaceholder[]): CheckIssue[] {
  const issues: CheckIssue[] = []
  if (registry.length) {
    const known = new Set(registry.map((p) => p.name))
    const used = placeholdersIn(body)
    const unknown = used.filter((n) => !known.has(n))
    if (unknown.length) {
      issues.push({
        code: 'autopost_placeholder_unknown',
        text: `Таких плейсхолдеров нет: ${unknown.map((n) => `{{${n}}}`).join(', ')}.`,
      })
    }
    const missing = registry
      .filter((p) => p.required && ![p.name, ...(REQUIRED_ALIASES[p.name] ?? [])].some((n) => used.includes(n)))
      .map((p) => `{{${p.name}}}`)
    if (missing.length) {
      issues.push({ code: 'autopost_placeholder_missing', text: `Не хватает обязательных: ${missing.join(', ')}.` })
    }
  }
  return [...issues, ...checkCommon(body)]
}

/** Проверка готового текста поста перед сохранением (длина считается здесь же). */
export function checkPostText(text: string): CheckIssue[] {
  const issues = checkCommon(text)
  const len = captionLength(text)
  if (len > CAPTION_LIMIT) {
    issues.push({ code: 'autopost_too_long', text: `${len} символов, а в подпись к фото влезает ${CAPTION_LIMIT}.` })
  }
  if (/\{\{[^{}]*\}\}/.test(text)) {
    issues.push({ code: 'autopost_placeholder_unknown', text: 'В готовом тексте остался плейсхолдер в {{ }}.' })
  }
  return issues
}

const CODE_TITLE: Record<CheckCode, string> = {
  autopost_placeholder_unknown: 'Неизвестный плейсхолдер',
  autopost_placeholder_missing: 'Не хватает обязательного плейсхолдера',
  autopost_too_long: 'Длиннее 1024 символов',
  autopost_banned_word: 'Запрещённое слово',
  autopost_bad_markup: 'Лишняя разметка',
}

export function isCheckError(e: unknown): e is ApiError {
  return e instanceof ApiError && e.status === 422 && e.code in CODE_TITLE
}

/**
 * Ошибка проверки от сервера → строка под полем. Текст сервера главнее (он знает точное
 * слово и длину); заголовок по коду — на случай, если `message` пустой или технический.
 */
export function checkErrorText(e: ApiError): string {
  const title = CODE_TITLE[e.code as CheckCode] ?? 'Текст не прошёл проверку'
  const msg = (e.message ?? '').trim()
  const extra = detailsText(e.details)
  const parts = [msg && msg !== e.code ? msg : title]
  if (extra && !parts[0]!.includes(extra)) parts.push(extra)
  return parts.join(' ')
}

/** `details` в §11 не описан: понимаем частые формы (список строк, {names|words|placeholders}, {length}). */
function detailsText(details: unknown): string {
  if (!details) return ''
  if (Array.isArray(details)) return details.filter((x) => typeof x === 'string').join(', ')
  if (typeof details === 'object') {
    const d = details as Record<string, unknown>
    for (const k of ['placeholders', 'names', 'words', 'tags', 'chars', 'missing', 'unknown']) {
      const v = d[k]
      if (Array.isArray(v) && v.length) return v.map(String).join(', ')
    }
    if (typeof d.length === 'number') return `(${d.length} из ${CAPTION_LIMIT})`
  }
  return ''
}

/** 409 оптимистичной блокировки: пост уже поменял кто-то другой (или эта же вкладка раньше). */
export function isVersionConflict(e: unknown): boolean {
  return e instanceof ApiError && e.status === 409
}

// ── §12.1: пэкшоты вещей образа ───────────────────────────────────────────────────────────────

/** Сколько вещей образа с готовым пэкшотом и сколько всего («2 из 3»). */
export function packshotProgress(post: AutopostPost): { done: number; total: number; pending: number; failed: number } {
  const members = post.look?.members ?? []
  return {
    done: members.filter((m) => m.packshot_status === 'done').length,
    pending: members.filter((m) => m.packshot_status === 'pending').length,
    failed: members.filter((m) => m.packshot_status === 'failed').length,
    total: members.length,
  }
}

/** Все пэкшоты образа готовы, а креатив ещё не из них (§12.4). При своей картинке (§15) не
 *  считается: в канал уйдёт она, перерисовывать собранный креатив незачем (бэк и так отдаёт
 *  `packshot_ready: true`, проверка здесь — на случай, если флаг отстал). Картинка GPT (§16)
 *  приходит тем же `image_custom`, так что блоки пэкшотов и раскладки прячутся и для неё. */
export function packshotUnrendered(post: AutopostPost): boolean {
  const members = post.look?.members ?? []
  return (
    isLookKind(post.kind) &&
    post.status === 'draft' &&
    !post.image_custom &&
    !post.packshot_ready &&
    members.length > 0 &&
    members.every((m) => m.packshot_status === 'done')
  )
}

/** Пост ждёт воркера пэкшотов — страница опрашивает его, пока так. Сюда же — «все готовы, креатив
 *  перерисовывается» (последние вещи закончили разом, §12.4), пока сбой рендера не записан. */
export function packshotPending(post: AutopostPost): boolean {
  if (!isLookKind(post.kind)) return false
  if ((post.look?.members ?? []).some((m) => m.packshot_status === 'pending')) return true
  return packshotUnrendered(post) && !post.fail_reason
}

/** 409 пэкшотов — понятной фразой (у `disabled` бэк сам говорит причину). */
export function packshotErrorText(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null
  if (e.code === 'autopost_packshot_in_progress') return 'Пэкшот уже делается — дождись результата.'
  if (e.code === 'autopost_packshot_disabled') return e.message || 'Пэкшоты сейчас выключены.'
  if (e.code === 'autopost_packshot_required') return 'Сначала пэкшоты всех вещей образа.'
  // §12.4: суточный потолок платных пэкшотов на всю CRM — бэк говорит, сколько осталось.
  if (e.code === 'autopost_quota') return e.message || 'Дневной лимит пэкшотов исчерпан.'
  // §14.2: креатив ещё не из текущей раскладки.
  if (e.code === 'autopost_layout_required') return 'Сначала сохрани раскладку в «Разложить».'
  if (e.code === 'autopost_layout_unsupported') return e.message || 'У этого креатива нет холста.'
  if (e.code === 'autopost_layout_invalid') return e.message || 'Раскладка не прошла проверку.'
  return null
}

// ── §16: картинка образа дня от GPT ───────────────────────────────────────────────────────────

/** Пост ждёт воркера картинки GPT — страница опрашивает его раз в 5 с, пока так (как пэкшоты).
 *  Только там, где итог вообще может записаться: воркер пишет его лишь в `draft|approved`. */
export function gptImagePending(post: AutopostPost): boolean {
  return (
    isLookKind(post.kind) &&
    (post.status === 'draft' || post.status === 'approved') &&
    post.gpt_image?.status === 'pending'
  )
}

/** 409/429 «Нарисовать GPT» — тостом с `message` бэка как есть; запас на случай пустого.
 *  Проверять ДО `isVersionConflict`: оба отказа 409, но это не чужая версия поста. */
export function gptImageErrorText(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null
  if (e.code === 'autopost_gpt_image_unavailable') return e.message || 'Картинки GPT сейчас выключены.'
  if (e.code === 'autopost_gpt_image_busy') return e.message || 'GPT уже рисует картинку, дождись результата.'
  if (e.code === 'autopost_quota') return e.message || 'Дневной лимит картинок GPT исчерпан.'
  return null
}

// ── §14.2: раскладка на холсте — те же формулы, что `scene.apply_deltas` на сервере ───────────

/** Границы дельт — зеркало `scene.py` (и `LookLayout` гардероба). */
export const LAYOUT_BOUNDS = { shift: 1, scaleMin: 0.5, scaleMax: 2, deg: 180, zMax: 64 } as const
/** Вынесенная вещь встаёт выше семантической шкалы слоёв (`scene.RAISED_Z`). */
export const RAISED_Z = 10

export interface SceneDelta {
  dx: number
  dy: number
  scale: number
  deg: number
  z: number | null
}

export const ZERO_DELTA: SceneDelta = { dx: 0, dy: 0, scale: 1, deg: 0, z: null }

/** Где вещь лежит на холсте после дельт: левый верх и размер неповёрнутого бокса (пиксели
 *  холста), поворот по часовой, слой. */
export interface ScenePlacement {
  x: number
  y: number
  w: number
  h: number
  deg: number
  z: number
}

function clampNum(v: number, lo: number, hi: number, fallback: number): number {
  if (!Number.isFinite(v)) return fallback
  return v < lo ? lo : v > hi ? hi : v
}

/** Дельта в границах серверной схемы (на сервере набор проверяется целиком, 422 на всё). */
export function clampDelta(d: SceneDelta): SceneDelta {
  const B = LAYOUT_BOUNDS
  return {
    dx: clampNum(d.dx, -B.shift, B.shift, 0),
    dy: clampNum(d.dy, -B.shift, B.shift, 0),
    scale: clampNum(d.scale, B.scaleMin, B.scaleMax, 1),
    deg: clampNum(d.deg, -B.deg, B.deg, 0),
    z: d.z == null || !Number.isFinite(d.z) ? null : Math.round(clampNum(d.z, 0, B.zMax, 0)),
  }
}

/**
 * Поза + дельта с прижатием к краю, формула в формулу как `scene.apply_deltas`: центр сдвигается
 * на доли холста, размер умножается, поворот складывается; повёрнутый бокс не выходит за холст,
 * вещь шире холста ставится по центру оси.
 */
export function placeWithDelta(
  auto: { x: number; y: number; w: number; h: number; deg: number; z: number },
  d: SceneDelta,
  sceneW: number,
  sceneH: number,
): ScenePlacement {
  const w = auto.w * d.scale
  const h = auto.h * d.scale
  const deg = auto.deg + d.deg
  let cx = auto.x + auto.w / 2 + d.dx * sceneW
  let cy = auto.y + auto.h / 2 + d.dy * sceneH
  const rad = (deg * Math.PI) / 180
  const bw = Math.abs(w * Math.cos(rad)) + Math.abs(h * Math.sin(rad))
  const bh = Math.abs(w * Math.sin(rad)) + Math.abs(h * Math.cos(rad))
  cx = bw >= sceneW ? sceneW / 2 : Math.min(Math.max(cx, bw / 2), sceneW - bw / 2)
  cy = bh >= sceneH ? sceneH / 2 : Math.min(Math.max(cy, bh / 2), sceneH - bh / 2)
  return { x: cx - w / 2, y: cy - h / 2, w, h, deg, z: d.z == null ? auto.z : RAISED_Z + d.z }
}

/** Дельта — не нулевая (есть что сохранять поверх автораскладки). */
export function deltaIsSet(d: SceneDelta): boolean {
  return d.dx !== 0 || d.dy !== 0 || d.scale !== 1 || d.deg !== 0 || d.z != null
}

/** Редактор раскладки открывается, когда у шаблона есть холст и пэкшоты всех вещей готовы с позой. */
export function sceneEditable(post: AutopostPost): boolean {
  const members = post.look?.members ?? []
  return (
    isLookKind(post.kind) &&
    (post.status === 'draft' || post.status === 'approved') &&
    post.scene != null &&
    post.packshot_ready &&
    members.length > 0 &&
    members.every((m) => m.auto != null && m.packshot_url != null)
  )
}
