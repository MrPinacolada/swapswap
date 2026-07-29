/**
 * iOS-стаб платёжного модуля (D-55 §9, Apple 3.1.1). Metro platform resolution подставляет
 * этот файл в iOS-бандл ВМЕСТО index.ts: в сборке физически нет ни цен, ни платёжных URL,
 * ни обращений к кассе. Экран лимита на iOS показывает только «Примерки закончились».
 */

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

export function fetchBillingConfig(): Promise<BillingConfig | null> {
  return Promise.resolve(null);
}

export function fetchTryonBalance(): Promise<number | null> {
  return Promise.resolve(null);
}

export async function startPurchase(_productKey: string): Promise<void> {
  // недостижимо: UI с кнопками покупки не рендерится при paymentsAvailable=false
}
