import { api } from './client';

/** D-151: ответ `POST /promo/redeem`. `balance` информационный: экран берёт баланс из
 * `usePoints().refresh()` (журнал), а не из этого числа. */
export interface PromoRedeemResult {
  points: number;
  balance: number;
}

/** Активировать промокод. Код уходит как ввёл пользователь, нормализует бэк.
 * Ошибки: 400 promo_invalid, 429 лимит попыток, 503 promo_disabled (единый конверт). */
export function redeemPromoCode(code: string): Promise<PromoRedeemResult> {
  return api<PromoRedeemResult>('/promo/redeem', {
    method: 'POST',
    body: JSON.stringify({ code }),
  });
}
