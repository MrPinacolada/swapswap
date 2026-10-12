// Окупаемость (owner 2026-10-02): сценарий «что если», а не отчёт. Пока люди не платят, факт
// окупаемости посчитать не из чего — зато можно подставить допущения (сколько купят примерки и
// образы, сколько магазин платит за покупку) и увидеть, сколько людей и действий нужно, чтобы
// выйти в ноль.
//
// Всё в рублях ЗА ВЫБРАННЫЙ ПЕРИОД (неделя, месяц, квартал, полгода, год). Факт с сервера
// (`PaybackFacts`) берётся за то же окно и служит только стартовыми значениями полей.

import type { PaybackFacts, PaybackPack } from '../types'

export const PERIODS = [
  { days: 7, label: 'неделю' },
  { days: 30, label: 'месяц' },
  { days: 90, label: 'квартал' },
  { days: 182, label: 'полгода' },
  { days: 365, label: 'год' },
] as const

/** «за месяц», «за год»… */
export function periodLabel(days: number): string {
  const p = PERIODS.find((x) => x.days === days)
  return p ? `за ${p.label}` : `за ${days} дн.`
}

export interface PaybackInputs {
  /** Активных за период: сделали хотя бы одно действие (`PaybackFacts.active_users`, шаг 3а
   *  аналитики v2). Не «открывали приложение»: открыть приложение не действие. */
  active: number
  // ── Касса: общая у примерок и образов ──────────────────────────────────────────────────────
  /** Комиссия кассы (ЮKassa), %. */
  feePct: number
  /** Налог с оплат физлиц (НПД 4 %), %. */
  taxPct: number
  // ── Примерки ────────────────────────────────────────────────────────────────────────────
  /** Доля активных, купивших пакет примерок за период, %. */
  tryBuyPct: number
  /** Ключ типичного пакета (`tryon_10`). */
  tryPack: string
  /** Покупок пакета на покупателя за период. */
  tryBuysPerBuyer: number
  /** Какая доля купленных примерок реально тратится, % — fashn платится только за них. */
  tryUsePct: number
  // ── Образы ──────────────────────────────────────────────────────────────────────────────
  lookBuyPct: number
  lookPack: string
  lookBuysPerBuyer: number
  lookUsePct: number
  /** Вызовов fashn на один образ: шаг на каждую вещь в нём. */
  lookCalls: number
  // ── Магазины ────────────────────────────────────────────────────────────────────────────
  /** Переходов в магазин на одного активного за период. */
  clicksPerUser: number
  /** Конверсия перехода в заказ, %. */
  crPct: number
  /** Средний чек заказа, ₽. */
  order: number
  /** Комиссия сети с заказа, %. */
  commissionPct: number
  /** Доля заказов, которые магазин подтвердит (возвраты и отмены не оплачиваются), %. */
  approvePct: number
  /** Оплата за переход, ₽ (если магазин платит за клик; обычно 0). */
  cpc: number
  /** Налог с выплат сети (юрлицо, НПД 6 %), %. */
  shopTaxPct: number
  // ── Расходы ─────────────────────────────────────────────────────────────────────────────
  /** Постоянные В МЕСЯЦ (сервер, VDS): на период пересчитываются по числу дней. */
  infraMonthly: number
  /** Реклама за период. */
  ads: number
  /** Переменные на активного за период: коды входа, нейромодерация, бесплатные примерки. */
  varPerUser: number
  /** Себестоимость одного вызова fashn. */
  fashnCall: number
}

export interface PaidLine {
  buyers: number
  revenue: number
  net: number
  /** Чистыми с одного покупателя — для «сколько нужно покупателей». */
  netPerBuyer: number
}

export interface PaybackResult {
  try: PaidLine
  look: PaidLine
  shop: {
    clicks: number
    orders: number
    paidOrders: number
    revenue: number
    net: number
    netPerOrder: number
  }
  costs: { fixed: number; infra: number; variable: number; total: number }
  income: number
  profit: number
  /** Чистый доход на активного (все линии). */
  arpu: number
  /** Сколько активных нужно для нуля при тех же долях; null — не окупается ни при каком росте. */
  breakEvenActive: number | null
  /** Только магазином: сколько заказов за период нужно (при тех же платных функциях). */
  needOrders: number
  needClicks: number | null
  needBuyersShopPct: number
  /** Только примерками / только образами: сколько покупателей пакета нужно. */
  needTryBuyers: number | null
  needTryPct: number | null
  needLookBuyers: number | null
  needLookPct: number | null
}

// v3 (шаг 3а аналитики v2): база калькулятора — активные по действиям (`active_users`), а не
// «открывали приложение» (`mau`). В v2 лежат `mau` и доли, посчитанные от него: их не переносим,
// иначе сохранённый сценарий молча считал бы от старой базы. Остальные правки переезжают как есть.
const KEY = (days: number) => `payback:inputs:v3:${days}`
const KEY_V2 = (days: number) => `payback:inputs:v2:${days}`
/** Поля v2, посчитанные от «открывали приложение»: при переезде берутся из факта заново. */
const PER_OPENER_V2 = ['mau', 'tryBuyPct', 'lookBuyPct', 'clicksPerUser', 'varPerUser'] as const

function round(v: number, step = 1): number {
  return Math.round(v / step) * step
}

/** Стартовые значения: факт там, где он есть, и честная заглушка там, где факта ещё нет. */
export function defaultsFromFacts(f: PaybackFacts): PaybackInputs {
  const active = Math.max(f.active_users, 1)
  const tryPack = f.tryon_packs.find((p) => p.key === 'tryon_10') ?? f.tryon_packs[0]
  const lookPack = f.look_packs.find((p) => p.key === 'look_5') ?? f.look_packs[0]
  return {
    active: f.active_users || 100,
    feePct: 3.5,
    taxPct: 4,
    tryBuyPct: f.tryon_payers > 0 ? round((f.tryon_payers / active) * 100, 0.1) : 2,
    tryPack: tryPack?.key ?? '',
    tryBuysPerBuyer: 1,
    tryUsePct: 70,
    lookBuyPct: f.look_payers > 0 ? round((f.look_payers / active) * 100, 0.1) : 1,
    lookPack: lookPack?.key ?? '',
    lookBuysPerBuyer: 1,
    lookUsePct: 70,
    lookCalls: f.looks_rendered > 0 ? round(f.look_fashn_calls / f.looks_rendered, 0.1) : 3,
    clicksPerUser: f.shop_out_clicks > 0 ? round(f.shop_out_clicks / active, 0.1) : 1,
    crPct: 2,
    order: f.shop_price_median_rub ?? 3000,
    commissionPct: 7,
    approvePct: 70,
    cpc: 0,
    shopTaxPct: 6,
    infraMonthly: Math.round(f.infra_monthly_rub),
    ads: f.ads_spend_rub,
    varPerUser: round(f.variable_spend_rub / active, 0.1),
    fashnCall: f.fashn_call_rub,
  }
}

/** Правки владельца живут по периоду: «за год» и «за неделю» — разные сценарии. */
export function loadInputs(days: number): Partial<PaybackInputs> | null {
  try {
    const raw = localStorage.getItem(KEY(days))
    if (raw) return JSON.parse(raw) as Partial<PaybackInputs>
    const old = localStorage.getItem(KEY_V2(days))
    if (!old) return null
    // Переезд v2 → v3: страница сразу сохранит сценарий под новым ключом, старый не нужен.
    localStorage.removeItem(KEY_V2(days))
    const v2 = JSON.parse(old) as Record<string, unknown>
    for (const k of PER_OPENER_V2) delete v2[k]
    return v2 as Partial<PaybackInputs>
  } catch {
    return null
  }
}

export function saveInputs(days: number, v: PaybackInputs): void {
  try {
    localStorage.setItem(KEY(days), JSON.stringify(v))
  } catch {
    // Хранилище недоступно — сценарий просто не переживёт перезагрузку.
  }
}

export function clearInputs(days: number): void {
  try {
    localStorage.removeItem(KEY(days))
    localStorage.removeItem(KEY_V2(days))
  } catch {
    // нечего чистить
  }
}

function n(v: number): number {
  return Number.isFinite(v) ? v : 0
}

/** Платная линия (примерки или образы): деньги покупателей за вычетом кассы и налога, минус
 *  fashn за реально потраченные единицы. */
function paidLine(
  active: number,
  buyPct: number,
  buysPerBuyer: number,
  usePct: number,
  callsPerUnit: number,
  pack: { price_rub: number; credits: number },
  keep: number,
  fashnCall: number,
): PaidLine {
  const buyers = (active * n(buyPct)) / 100
  const per = Math.max(n(buysPerBuyer), 0)
  const perBuyerRevenue = per * pack.price_rub
  const perBuyerCogs = per * pack.credits * (n(usePct) / 100) * n(callsPerUnit) * n(fashnCall)
  const netPerBuyer = perBuyerRevenue * keep - perBuyerCogs
  return { buyers, revenue: buyers * perBuyerRevenue, net: buyers * netPerBuyer, netPerBuyer }
}

function pick(packs: PaybackPack[], key: string): { price_rub: number; credits: number } {
  return packs.find((p) => p.key === key) ?? packs[0] ?? { price_rub: 0, credits: 0 }
}

export function computePayback(
  i: PaybackInputs,
  packs: { tryon: PaybackPack[]; look: PaybackPack[] },
  days: number,
): PaybackResult {
  const active = Math.max(n(i.active), 0)
  const keep = 1 - (n(i.feePct) + n(i.taxPct)) / 100

  const tryL = paidLine(active, i.tryBuyPct, i.tryBuysPerBuyer, i.tryUsePct, 1, pick(packs.tryon, i.tryPack), keep, i.fashnCall)
  const lookL = paidLine(active, i.lookBuyPct, i.lookBuysPerBuyer, i.lookUsePct, i.lookCalls, pick(packs.look, i.lookPack), keep, i.fashnCall)

  // Магазины: комиссия только с подтверждённых заказов, оплата за клик — со всех переходов.
  const clicks = active * Math.max(n(i.clicksPerUser), 0)
  const orders = (clicks * n(i.crPct)) / 100
  const paidOrders = (orders * n(i.approvePct)) / 100
  const shopKeep = 1 - n(i.shopTaxPct) / 100
  const perPaidOrder = n(i.order) * (n(i.commissionPct) / 100)
  const shopRevenue = paidOrders * perPaidOrder + clicks * n(i.cpc)
  const shopNet = shopRevenue * shopKeep
  // Чистыми на один ЗАКАЗ (а не подтверждённый): «сколько людей должны купить» считается от
  // того, что человек делает, а не от того, что потом подтвердит магазин.
  const netPerOrder = perPaidOrder * (n(i.approvePct) / 100) * shopKeep

  const infra = (n(i.infraMonthly) * days) / 30
  const fixed = infra + n(i.ads)
  const variable = active * n(i.varPerUser)
  const total = fixed + variable
  const income = tryL.net + lookL.net + shopNet
  const profit = income - total

  const arpu = active > 0 ? income / active : 0
  const margin = arpu - n(i.varPerUser)
  const breakEvenActive = margin > 0 ? Math.ceil(fixed / margin) : null

  // «Только магазином»: недостающее закрывают заказы при тех же платных функциях и оплате за клик.
  const gapShop = Math.max(total - tryL.net - lookL.net - clicks * n(i.cpc) * shopKeep, 0)
  const needOrders = netPerOrder > 0 ? Math.ceil(gapShop / netPerOrder) : Infinity
  const needClicks =
    n(i.crPct) > 0 && Number.isFinite(needOrders) ? Math.ceil(needOrders / (n(i.crPct) / 100)) : null
  const needBuyersShopPct = active > 0 && Number.isFinite(needOrders) ? (needOrders / active) * 100 : Infinity

  // «Только примерками» / «только образами»: остальные линии — как есть.
  const need = (line: PaidLine, others: number) => {
    const buyers = line.netPerBuyer > 0 ? Math.ceil(Math.max(total - others, 0) / line.netPerBuyer) : null
    return { buyers, pct: buyers != null && active > 0 ? (buyers / active) * 100 : null }
  }
  const nt = need(tryL, lookL.net + shopNet)
  const nl = need(lookL, tryL.net + shopNet)

  return {
    try: tryL,
    look: lookL,
    shop: { clicks, orders, paidOrders, revenue: shopRevenue, net: shopNet, netPerOrder },
    costs: { fixed, infra, variable, total },
    income,
    profit,
    arpu,
    breakEvenActive,
    needOrders,
    needClicks,
    needBuyersShopPct,
    needTryBuyers: nt.buyers,
    needTryPct: nt.pct,
    needLookBuyers: nl.buyers,
    needLookPct: nl.pct,
  }
}
