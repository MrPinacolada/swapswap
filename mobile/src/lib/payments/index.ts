import { Linking } from 'react-native';

import { api } from '../../api/client';

/**
 * D-55 §9: платёжный модуль — ЕДИНСТВЕННОЕ место в мобильном коде, где встречаются /billing
 * и confirmation_url (CI-гейт грепает). iOS-бандл получает index.ios.ts (Metro platform
 * resolution) — там ни цен, ни URL, ни вызовов кассы (Apple 3.1.1, build-time исключение).
 * Цены клиент никогда не хардкодит — только серверный каталог /billing/config.
 */

export const paymentsAvailable = true;

export interface BillingProduct {
  key: string;
  credits: number;
  price_rub: number;
  /** Кошельки НЕЗАВИСИМЫ (D-55): tryon — одиночные примерки, look — примерка образа. */
  wallet: 'tryon' | 'look';
}

export interface BillingConfig {
  enabled: boolean;
  products: BillingProduct[];
  balance: number;
  look_balance: number;
}

/** Каталог + баланс. enabled=false (kill-switch) → UI прячет кассу целиком. */
export function fetchBillingConfig(): Promise<BillingConfig | null> {
  return api<BillingConfig>('/billing/config').catch(() => null);
}

export interface Balances {
  balance: number;
  look_balance: number;
}

/** Остатки обоих кошельков. Симметрично iOS-версии — там это единственный разрешённый вызов. */
export function fetchBalances(): Promise<Balances | null> {
  return api<Balances>('/billing/balance').catch(() => null);
}

export function fetchTryonBalance(): Promise<number | null> {
  return fetchBalances().then((b) => b?.balance ?? null);
}

/** На Android касса под рукой — будить бота незачем; заглушка держит один контракт модуля. */
export function nudgeBot(_wallet: 'tryon' | 'look'): Promise<void> {
  return Promise.resolve();
}

/** Создаёт платёж (channel=app) и уводит во ВНЕШНИЙ браузер на hosted-страницу ЮKassa —
 * никакого webview с карточными полями внутри приложения. Ошибки — на вызывающем. */
export async function startPurchase(productKey: string, trigger?: string): Promise<void> {
  const out = await api<{ payment_id: string; confirmation_url: string }>(
    '/billing/payments',
    {
      method: 'POST',
      // `trigger` — повод экрана доступа, для воронки `access_payment_created` (сверка 26.10).
      body: JSON.stringify({ product_key: productKey, channel: 'app', ...(trigger ? { trigger } : {}) }),
    },
    false,
    // Свой потолок: здесь наш сервер синхронно ходит в ЮKassa, и на плохой сети это законно
    // дольше дефолтных 15с. С общим потолком касса начала бы «не открываться» там, где раньше
    // просто дольше думала.
    30_000,
  );
  await Linking.openURL(out.confirmation_url);
}

// ── Волна 6 (`24-wave6-spec.md` 2.3, 3.4): доступ на 30 дней ──────────────────────────────

/** Basic / Pro за 30 дней: цена и «что входит» — только с сервера (`/billing/config.periods`). */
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
  /** Пакеты примерок — рядом с Pro на исчерпанной примерке (таблица 2.4). */
  packs: BillingProduct[];
}

export function fetchAccessCatalog(): Promise<AccessCatalog | null> {
  return api<BillingConfig & { periods?: PeriodProduct[] }>('/billing/config')
    .then((c) => ({
      enabled: c.enabled,
      periods: c.periods ?? [],
      packs: c.products.filter((p) => p.wallet === 'tryon'),
    }))
    .catch(() => null);
}

/** «Открыть сейчас · от N ₽» на шторке исчерпания (SPEC-2, шаг 6): самое дешёвое, что откроет
 *  часть. Примерку открывают и пакет, и срок; образ на фото — только срок. `null` — цены нет. */
export function fetchOpenNowFrom(part: 'tryon' | 'look'): Promise<number | null> {
  return fetchAccessCatalog().then((c) => {
    if (!c?.enabled) return null;
    const prices = [...c.periods, ...(part === 'tryon' ? c.packs : [])].map((p) => p.price_rub);
    return prices.length ? Math.min(...prices) : null;
  });
}

export type BotOfferOutcome =
  | 'sent'
  | 'link_required'
  | 'consent_required'
  | 'already_sent'
  | 'nothing_to_offer'
  | 'unavailable';

/** На Android касса в приложении, бот тарифы не присылает; контракт модуля — общий. */
export function botOffer(
  _trigger: string,
): Promise<{ outcome: BotOfferOutcome; deep_link: string | null }> {
  return Promise.resolve({ outcome: 'unavailable', deep_link: null });
}

/** Подписи действий доступа на Android (таблица 3.4): ведут на экран оплаты. */
export const ACCESS_COPY = {
  wallCta: 'Каждое утро на тебе: Basic',
  renew: 'Продлить',
  hintTail: ' На тебе каждое утро: Basic ›',
  profileFree: 'Каждое утро на тебе: Basic',
  /** Волна 7: шторка удаления аккаунта — срок сгорает, возврат по запросу (решение владельца 2). */
  deleteAccess: (line: string, ahead: boolean): string =>
    ahead
      ? `${line} и оплаченный вперёд срок закончатся сейчас, вернуть деньги можно, написав нам.`
      : `${line} закончится сейчас, вернуть деньги можно, написав нам.`,
} as const;
