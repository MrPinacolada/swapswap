import type { DealStatus, EventStatus } from '../types'

// ── Месяцы: одна грамматика на всю CRM (15 M4). Два падежа, два размера:
//  · именительный — заголовки колонок и месяц как название («май ’26», «сентябрь 2026»);
//  · родительный — после числа или предлога («5 мая», «до сентября ’26»).
// Раньше короткий массив был «смешанным» («мая» среди «янв»/«фев»), и заголовок колонки в мае
// выходил «мая ’26». lib/money.ts только реэкспортирует отсюда, своих массивов не держит.

const SHORT_NOM = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'] as const
const SHORT_GEN = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'] as const
const FULL_NOM = [
  'январь',
  'февраль',
  'март',
  'апрель',
  'май',
  'июнь',
  'июль',
  'август',
  'сентябрь',
  'октябрь',
  'ноябрь',
  'декабрь',
] as const
const FULL_GEN = [
  'января',
  'февраля',
  'марта',
  'апреля',
  'мая',
  'июня',
  'июля',
  'августа',
  'сентября',
  'октября',
  'ноября',
  'декабря',
] as const

/** Неразрывный пробел: между числом и единицей («12 345 ₽», «3 строки») перенос строки
 *  разрывает смысл. `toLocaleString('ru-RU')` между разрядами ставит U+202F сам. */
export const NBSP = ' '

function hhmm(d: Date): string {
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

export function fmtWhen(startsAt: string, endsAt: string): string {
  const s = new Date(startsAt)
  const e = new Date(endsAt)
  return `${s.getDate()} ${SHORT_GEN[s.getMonth()]}, ${hhmm(s)}–${hhmm(e)}`
}

export function fmtDate(iso: string): string {
  const d = new Date(iso)
  return `${d.getDate()} ${SHORT_GEN[d.getMonth()]} ${hhmm(d)}`
}

/** «07.09.2026»: только для ПОЛНОЙ даты YYYY-MM-DD. Для `YYYY-MM` дня нет, и подставлять
 *  «01» нельзя (15 H3: «нет данных с 01.09.2026» при счётчике, включённом 8-го) — для
 *  месяца есть `fmtMonth(ym, 'gen')`. */
export function fmtDay(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split('-')
  if (!d) return fmtMonth(iso, 'full')
  return `${d}.${m}.${y}`
}

/**
 * «2026-09» → «сен ’26» (short, заголовок колонки) · «сентябрь 2026» (full, название месяца) ·
 * «сентября ’26» (gen: после предлога, «нет данных до сентября ’26»).
 */
export function fmtMonth(ym: string, style: 'short' | 'full' | 'gen' = 'short'): string {
  const [y = '', m] = ym.split('-')
  const i = Math.max(0, Math.min(11, Number(m) - 1))
  if (!m || Number.isNaN(Number(m))) return ym
  if (style === 'full') return `${FULL_NOM[i]} ${y}`
  if (style === 'gen') return `${FULL_GEN[i]} ’${y.slice(2)}`
  return `${SHORT_NOM[i]} ’${y.slice(2)}`
}

// ── Числа (общая грамматика отчётов; денежный слой FE-M — lib/money.ts — реэкспортирует) ──

/** Целое с пробелами-разрядами: 12 345. */
export function int(v: number): string {
  return Math.round(v).toLocaleString('ru-RU')
}

/** Рубли: копейки нужны только на мелких суммах, на крупных они шум. Перед «₽» — неразрывный
 *  пробел (15 M5): иначе в плашке строка переносится «12 345 / ₽». */
export function rub(v: number): string {
  const digits = Math.abs(v) < 100 ? 2 : 0
  return `${v.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits })}${NBSP}₽`
}

/** Проценты: 0–9.9 с одним знаком, дальше целые — «7,5 %» читается, «57,3 %» уже нет. */
export function pct(v: number): string {
  const digits = Math.abs(v) < 10 ? 1 : 0
  return `${v.toLocaleString('ru-RU', { minimumFractionDigits: 0, maximumFractionDigits: digits })}%`
}

/** Русское склонение по числу: «1 проверка», «2 проверки», «5 проверок». Без него в отчёте
 *  появляются сокращения вроде «29 прох.», которые владелец справедливо не понял. Число и
 *  слово связаны неразрывным пробелом. */
export function plural(n: number, one: string, few: string, many: string): string {
  const mod10 = n % 10
  const mod100 = n % 100
  let word = many
  if (mod10 === 1 && mod100 !== 11) word = one
  else if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) word = few
  return `${int(n)}${NBSP}${word}`
}

/** For a datetime-local input: local wall-clock «YYYY-MM-DDTHH:mm». */
export function toLocalInput(iso: string): string {
  const d = new Date(iso)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}

/** datetime-local value (local) → ISO with the device offset, so the backend stores true UTC. */
export function fromLocalInput(local: string): string {
  return new Date(local).toISOString()
}

export const EVENT_STATUS: Record<EventStatus, { label: string; cls: string }> = {
  DRAFT: { label: 'Черновик', cls: 'grey' },
  PUBLISHED: { label: 'Опубликован', cls: 'green' },
  ENDED: { label: 'Завершён', cls: 'grey' },
  CANCELLED: { label: 'Отменён', cls: 'danger' },
}

export const DEAL_STATUS: Record<DealStatus, string> = {
  REQUESTED: 'Заявка',
  AGREED: 'Договорились',
  GIVER_CONFIRMED: 'Отдал',
  DISPUTED: 'Спор',
  COMPLETED: 'Завершена',
  CANCELLED: 'Отменена',
}
