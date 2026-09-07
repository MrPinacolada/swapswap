import { api } from './client'
import type {
  AcquisitionListOut,
  AcquisitionRowIn,
  AcquisitionRowOut,
  FeaturesMonthlyOut,
  FixedCostIn,
  FixedCostOut,
  FixedCostsListOut,
  HoursListOut,
  HoursRowIn,
  HoursRowOut,
  MoneySettingsOut,
  MoneySummaryOut,
} from '../types'

// D-138: раздел «Деньги». Три таблицы ввода (то, что в Excel было синим) + две вычисляемые
// поверхности (Сводка, Фичи). Контракт — 06-tech-plan §1.4/§2.4 с поправками 07.

const P = '/admin/money'

function qs(params: Record<string, string | number | boolean | undefined>): string {
  const u = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== '') u.set(k, String(v))
  const s = u.toString()
  return s ? `?${s}` : ''
}

// ── Реклама и офлайн

export function listAcquisition(from?: string, to?: string): Promise<AcquisitionListOut> {
  return api<AcquisitionListOut>(`${P}/acquisition${qs({ from, to })}`)
}
export function createAcquisition(body: AcquisitionRowIn): Promise<AcquisitionRowOut> {
  return api<AcquisitionRowOut>(`${P}/acquisition`, { method: 'POST', body: JSON.stringify(body) })
}
export function updateAcquisition(
  id: number,
  body: Partial<AcquisitionRowIn>,
): Promise<AcquisitionRowOut> {
  return api<AcquisitionRowOut>(`${P}/acquisition/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  })
}
export function deleteAcquisition(id: number): Promise<unknown> {
  return api(`${P}/acquisition/${id}`, { method: 'DELETE' })
}
export const ACQUISITION_CSV = `${P}/acquisition/export.csv`

// ── Постоянные

export function listFixedCosts(): Promise<FixedCostsListOut> {
  return api<FixedCostsListOut>(`${P}/fixed-costs`)
}
export function createFixedCost(body: FixedCostIn): Promise<FixedCostOut> {
  return api<FixedCostOut>(`${P}/fixed-costs`, { method: 'POST', body: JSON.stringify(body) })
}
export function updateFixedCost(id: number, body: Partial<FixedCostIn>): Promise<FixedCostOut> {
  return api<FixedCostOut>(`${P}/fixed-costs/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
}
export function deleteFixedCost(id: number): Promise<unknown> {
  return api(`${P}/fixed-costs/${id}`, { method: 'DELETE' })
}
export const FIXED_COSTS_CSV = `${P}/fixed-costs/export.csv`

// ── Часы

export function listHours(from?: string, to?: string): Promise<HoursListOut> {
  return api<HoursListOut>(`${P}/hours${qs({ from, to })}`)
}
export function createHours(body: HoursRowIn): Promise<HoursRowOut> {
  return api<HoursRowOut>(`${P}/hours`, { method: 'POST', body: JSON.stringify(body) })
}
export function updateHours(id: number, body: Partial<HoursRowIn>): Promise<HoursRowOut> {
  return api<HoursRowOut>(`${P}/hours/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
}
export function deleteHours(id: number): Promise<unknown> {
  return api(`${P}/hours/${id}`, { method: 'DELETE' })
}
export const HOURS_CSV = `${P}/hours/export.csv`

// ── Настройки (единственное поле — «Готовы вложить всего, ₽»)

export function getMoneySettings(): Promise<MoneySettingsOut> {
  return api<MoneySettingsOut>(`${P}/settings`)
}
export function putMoneySettings(capital_rub: number | null): Promise<MoneySettingsOut> {
  return api<MoneySettingsOut>(`${P}/settings`, {
    method: 'PUT',
    body: JSON.stringify({ capital_rub }),
  })
}

// ── Вычисляемое

/** `month` — YYYY-MM; без него бэк берёт последний завершённый месяц (07). */
export function getMoneySummary(month?: string, seed = false): Promise<MoneySummaryOut> {
  return api<MoneySummaryOut>(`${P}/summary${qs({ month, seed: seed || undefined })}`)
}

export function getMoneyFeatures(months = 12, seed = false): Promise<FeaturesMonthlyOut> {
  return api<FeaturesMonthlyOut>(`${P}/features${qs({ months, seed: seed || undefined })}`)
}
