import type { DealStatus, EventStatus } from '../types'

const MONTHS = [
  'янв',
  'фев',
  'мар',
  'апр',
  'мая',
  'июн',
  'июл',
  'авг',
  'сен',
  'окт',
  'ноя',
  'дек',
] as const

function hhmm(d: Date): string {
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

export function fmtWhen(startsAt: string, endsAt: string): string {
  const s = new Date(startsAt)
  const e = new Date(endsAt)
  return `${s.getDate()} ${MONTHS[s.getMonth()]}, ${hhmm(s)}–${hhmm(e)}`
}

export function fmtDate(iso: string): string {
  const d = new Date(iso)
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${hhmm(d)}`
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
