/**
 * iOS-версия платёжного модуля (D-55 §9, Apple 3.1.1). Metro platform resolution подставляет
 * этот файл в iOS-бандл ВМЕСТО index.ts.
 *
 * Граница проведена не по «трогать /billing нельзя», а по смыслу (owner 2026-07-30):
 *  — ОСТАТОК примерок — это состояние аккаунта, а не способ оплаты. Читаем: без него человек
 *    на iOS не видел даже, сколько у него осталось, и упирался в стену вслепую.
 *  — КАТАЛОГ (цены, пакеты) и СОЗДАНИЕ ПЛАТЕЖА в бандл не попадают вообще: ни цифры, ни URL.
 *    Именно они образуют «call to action к сторонней оплате» из п. 3.1.1(a).
 * Правило для будущих правок: сюда можно добавлять ФАКТЫ о состоянии, нельзя — цены, ссылки
 * и любые побуждения купить.
 */

import { api } from '../../api/client';

export const paymentsAvailable = false;

export interface BillingProduct {
  key: string;
  credits: number;
  price_rub: number;
  wallet: 'tryon' | 'look';
}

export interface BillingConfig {
  enabled: boolean;
  products: BillingProduct[];
  balance: number;
  look_balance: number;
}

export interface Balances {
  balance: number;
  look_balance: number;
}

/** Каталога на iOS нет и не будет: в нём цены. */
export function fetchBillingConfig(): Promise<BillingConfig | null> {
  return Promise.resolve(null);
}

/** На iOS цены на шторке исчерпания нет (Apple 3.1.1): под кнопкой «Откроется Telegram». */
export function fetchOpenNowFrom(_part: 'tryon' | 'look'): Promise<number | null> {
  return Promise.resolve(null);
}

/** Остатки обоих кошельков — только числа, ни продуктов, ни сумм. */
export function fetchBalances(): Promise<Balances | null> {
  return api<Balances>('/billing/balance').catch(() => null);
}

export function fetchTryonBalance(): Promise<number | null> {
  return fetchBalances().then((b) => b?.balance ?? null);
}

/** Зеро-экран показан → просим бэк разбудить бота (сообщение уходит ВНЕ приложения).
 * Клиент не знает и не должен знать, привязан ли бот: ручка всегда отвечает 204. */
export function nudgeBot(wallet: 'tryon' | 'look'): Promise<void> {
  return api<void>('/billing/nudge', {
    method: 'POST',
    body: JSON.stringify({ wallet }),
  }).catch(() => undefined);
}

export async function startPurchase(_productKey: string, _trigger?: string): Promise<void> {
  // недостижимо: UI с кнопками покупки не рендерится при paymentsAvailable=false
}

// ── Волна 6 (`24-wave6-spec.md` 2.4, 3.4): доступ на 30 дней — на iOS через бот ─────────────
// Здесь по-прежнему ни цен, ни ссылок на оплату: `bot-offer` отвечает только исходом и ссылкой
// привязки бота, тарифы и оплату присылает бот в Telegram (решение владельца 23.10).

export interface PeriodProduct {
  key: 'basic_30' | 'pro_30';
  plan: 'basic' | 'pro';
  days: number;
  price_rub: number;
  includes: string[];
}

export interface AccessCatalog {
  enabled: boolean;
  periods: PeriodProduct[];
  packs: BillingProduct[];
}

/** Каталога с ценами на iOS нет и не будет. */
export function fetchAccessCatalog(): Promise<AccessCatalog | null> {
  return Promise.resolve(null);
}

export type BotOfferOutcome =
  | 'sent'
  | 'link_required'
  | 'consent_required'
  | 'already_sent'
  | 'nothing_to_offer'
  | 'unavailable';

/** Попросить бота прислать тарифы по поводу; бота нет — ссылка привязки (повод на сервере). */
export function botOffer(
  trigger: string,
): Promise<{ outcome: BotOfferOutcome; deep_link: string | null }> {
  return api<{ outcome: BotOfferOutcome; deep_link: string | null }>('/billing/bot-offer', {
    method: 'POST',
    body: JSON.stringify({ trigger }),
  });
}

/** Подписи действий доступа на iOS (таблица 3.4, решение 3.6): ведут на экран бота. */
export const ACCESS_COPY = {
  wallCta: 'Образы на тебе в Telegram',
  renew: 'Telegram-бот',
  hintTail: '',
  profileFree: 'Образы на тебе в Telegram',
  /** Волна 7: шторка удаления аккаунта — без слов про оплату (холст `ProfileDeleteIos`). */
  deleteAccess: (line: string, ahead: boolean): string =>
    ahead
      ? `Срок доступа ${line} и следующий срок закончатся сейчас.`
      : `Срок доступа ${line} закончится сейчас.`,
} as const;
