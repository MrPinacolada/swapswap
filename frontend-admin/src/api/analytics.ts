import { api } from './client'
import type {
  AnalyticsAudience,
  BotFunnel,
  AnalyticsEventRow,
  AnalyticsFunnels,
  AnalyticsSummary,
  AnalyticsTimeseriesRow,
  DailyLookRow,
  ExperimentOut,
  MoneyOut,
  PaidAnalytics,
  PaybackFacts,
  PayersOut,
} from '../types'

/** Платные функции (D-160): люди по журналу, касса и оплата по окнам, пакеты, нуджи бота. */
export function getPaid(): Promise<PaidAnalytics> {
  return api<PaidAnalytics>('/admin/analytics/paid')
}

export function getSummary(): Promise<AnalyticsSummary> {
  return api<AnalyticsSummary>('/admin/analytics/summary')
}

export function getAudience(): Promise<AnalyticsAudience> {
  return api<AnalyticsAudience>('/admin/analytics/audience')
}

export function getTimeseries(days = 14, eventType?: string): Promise<AnalyticsTimeseriesRow[]> {
  const q = eventType ? `&event_type=${encodeURIComponent(eventType)}` : ''
  return api<AnalyticsTimeseriesRow[]>(`/admin/analytics/timeseries?days=${days}${q}`)
}

export function getFunnels(days = 14): Promise<AnalyticsFunnels> {
  return api<AnalyticsFunnels>(`/admin/analytics/funnels?days=${days}`)
}

export function getBotFunnel(): Promise<BotFunnel> {
  return api<BotFunnel>('/admin/analytics/bot')
}

export function listEvents(
  page: number,
  eventType: string | null,
  limit = 50,
): Promise<AnalyticsEventRow[]> {
  const q = eventType ? `&event_type=${encodeURIComponent(eventType)}` : ''
  return api<AnalyticsEventRow[]>(`/admin/analytics/events?page=${page}&limit=${limit}${q}`)
}

export function listDailyLooks(
  days: number,
  page: number,
  limit = 30,
): Promise<DailyLookRow[]> {
  return api<DailyLookRow[]>(`/admin/analytics/daily-looks?days=${days}&page=${page}&limit=${limit}`)
}

export function getMoney(page: number, limit = 50, excludePhones = ''): Promise<MoneyOut> {
  const ex = excludePhones.trim() ? `&exclude_phones=${encodeURIComponent(excludePhones.trim())}` : ''
  return api<MoneyOut>(`/admin/analytics/money?page=${page}&limit=${limit}${ex}`)
}

/** Окупаемость (owner 2026-10-02): факт за окно — стартовые значения калькулятора. */
export function getPaybackFacts(days = 30): Promise<PaybackFacts> {
  return api<PaybackFacts>(`/admin/analytics/payback?days=${days}`)
}

/** Страница эксперимента (SPEC-2, шаг 10): семь чисел по недельным когортам. */
export function getExperiment(weeks: number): Promise<ExperimentOut> {
  return api<ExperimentOut>(`/admin/analytics/experiment?weeks=${weeks}`)
}

/** Платящие и выручка по источнику, кампании и поводу оплаты (SPEC-0-1, 1.2). */
export function getPayers(days = 30): Promise<PayersOut> {
  return api<PayersOut>(`/admin/analytics/payers?days=${days}`)
}
