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
export async function startPurchase(productKey: string): Promise<void> {
  const out = await api<{ payment_id: string; confirmation_url: string }>(
    '/billing/payments',
    { method: 'POST', body: JSON.stringify({ product_key: productKey, channel: 'app' }) },
    false,
    // Свой потолок: здесь наш сервер синхронно ходит в ЮKassa, и на плохой сети это законно
    // дольше дефолтных 15с. С общим потолком касса начала бы «не открываться» там, где раньше
    // просто дольше думала.
    30_000,
  );
  await Linking.openURL(out.confirmation_url);
}
