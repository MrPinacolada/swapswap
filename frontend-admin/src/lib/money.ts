// Форматирование и справочники раздела «Деньги» (D-138). Вынесено из AnalyticsMoneyPage.vue,
// чтобы «Себестоимость» и «Деньги» печатали рубли одинаково, а не каждая по-своему.

import { apiBlob } from '../api/client'
import { fmtDay, fmtMonth, int as fmtInt, pct as fmtPct, rub as fmtRub } from './format'
import type { AcquisitionChannel, FixedCostPeriod, HoursActivity } from '../types'

export { plural, NBSP } from './format'

/** Прочерк на «нечего показать». Не ноль: ноль — это факт, прочерк — его отсутствие (BA 02 §1). */
export const DASH = '—'

// Грамматика чисел и месяцев — одна на всю CRM (lib/format.ts, FE-D). Здесь — те же функции,
// но терпимые к `null`: в «Деньгах» пустое значение встречается в каждом втором поле и означает
// «делить не на что», а не ноль. Своих массивов месяцев тут нет (15 M4).

/** Рубли: копейки нужны только на мелких суммах, на крупных они шум. `null` → прочерк. */
export function rub(v: number | null | undefined): string {
  return v == null || Number.isNaN(v) ? DASH : fmtRub(v)
}

/** Целое с разделителями тысяч. */
export function int(v: number | null | undefined): string {
  return v == null || Number.isNaN(v) ? DASH : fmtInt(v)
}

/** Проценты. */
export function pct(v: number | null | undefined): string {
  return v == null || Number.isNaN(v) ? DASH : fmtPct(v)
}

/** Число с фиксированным числом знаков (часы 6,0 · коэффициенты 0,67). */
export function num(v: number | null | undefined, digits = 1): string {
  if (v == null || Number.isNaN(v)) return DASH
  return v.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

/** «2026-08» → «август 2026» (название месяца, именительный). */
export function monthLabel(ym: string): string {
  return fmtMonth(ym, 'full')
}

/** «2026-08» → «авг ’26» — заголовок колонки сетки, как в Excel. Тот же вид, что у MonthGrid. */
export function monthShort(ym: string): string {
  return fmtMonth(ym, 'short')
}

/** «2026-08-30» → «30.08.2026» — так дату видит владелец в Excel. `null` → прочерк. */
export function dateRu(iso: string | null | undefined): string {
  return iso ? fmtDay(iso) : DASH
}

function pad(n: number): string {
  return String(n).padStart(2, '0')
}

/** Сегодня по часам устройства как YYYY-MM-DD — дефолт даты в формах ввода. */
export function todayIso(): string {
  const d = new Date()
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

// Месяцы по часам устройства — ТОЛЬКО стартовое значение до первого ответа (15 M6): бэк
// считает по Москве и отдаёт `current_month` / `last_completed_month` / `months` сам; после
// ответа страницы берут их оттуда (см. SummaryTab, FeaturesTab).

export function currentMonth(): string {
  const d = new Date()
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`
}

/** Последний ЗАВЕРШЁННЫЙ календарный месяц (07: текущий — только по явному выбору). */
export function lastCompletedMonth(): string {
  return monthsBack(currentMonth(), 2)[0]!
}

/** `n` месяцев по возрастанию, заканчивая `endYm` включительно: «12 месяцев до текущего по
 *  Москве». Чистая арифметика над YYYY-MM, без Date и без часового пояса устройства. */
export function monthsBack(endYm: string, n = 12): string[] {
  const [ys, ms] = endYm.split('-')
  let y = Number(ys)
  let m = Number(ms)
  if (!Number.isFinite(y) || !Number.isFinite(m) || m < 1 || m > 12) return []
  const out: string[] = []
  for (let i = 0; i < n; i += 1) {
    out.unshift(`${y}-${pad(m)}`)
    m -= 1
    if (m === 0) {
      m = 12
      y -= 1
    }
  }
  return out
}

/** Последние `n` месяцев включая текущий по часам устройства, по возрастанию. Стартовое
 *  значение селектора месяца в Сводке до ответа бэка. */
export function recentMonths(n = 12): string[] {
  return monthsBack(currentMonth(), n)
}

/** Полных дней с момента `iso` до сейчас (для «ключа нет N дней»). */
export function daysSince(iso: string): number {
  return Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000))
}

// ── Справочники enum → подпись. Порядок = порядок в Excel (BA 02 §A2: VK → Telegram → Другая → Офлайн)

export const CHANNELS: { key: AcquisitionChannel; label: string }[] = [
  { key: 'vk_ads', label: 'VK таргет' },
  { key: 'telegram_seeding', label: 'Telegram посев' },
  { key: 'other_ads', label: 'Другая реклама' },
  { key: 'offline_event', label: 'Офлайн-событие' },
]
export const PERIODS: { key: FixedCostPeriod; label: string }[] = [
  { key: 'monthly', label: 'ежемесячно' },
  { key: 'yearly', label: 'ежегодно' },
]

export const ACTIVITIES: { key: HoursActivity; label: string }[] = [
  { key: 'pickup_trip', label: 'Выезд за вещами' },
  { key: 'swap_event', label: 'Своп / событие' },
  { key: 'shoot_publish', label: 'Съёмка и выкладка' },
  { key: 'moderation', label: 'Модерация' },
  { key: 'handover_chat', label: 'Передачи и переписка' },
  { key: 'other', label: 'Другое' },
]

export function channelLabel(key: string): string {
  return CHANNELS.find((c) => c.key === key)?.label ?? key
}
export function periodLabel(key: string): string {
  return PERIODS.find((p) => p.key === key)?.label ?? key
}
export function activityLabel(key: string): string {
  return ACTIVITIES.find((a) => a.key === key)?.label ?? key
}

/** Скачать CSV под сессией (fetch + bearer + blob). Имя файла — наше: бэк отдаёт
 *  Content-Disposition, но читать его из blob-ответа лишняя работа. */
export async function downloadCsv(path: string, filename: string): Promise<void> {
  const blob = await apiBlob(path)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  // Отложенно: Safari иногда не успевает начать загрузку до revoke.
  window.setTimeout(() => URL.revokeObjectURL(url), 2000)
}
