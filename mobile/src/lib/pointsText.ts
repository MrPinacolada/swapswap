/**
 * Non-monetary points copy (D-14). Single source of truth for how each ledger entry reads in
 * UI — the points view is «Баллы активности», never кошелёк/счёт/деньги/монеты, and the verbs
 * stay in the give⇄take frame: HOLD «Зарезервировано» (not «Списано»), RELEASE «Вернулись»
 * (not «Разблокировано»). Used by the profile balance card and the points-history rows.
 */
import type { PointsTxType } from '../types/points';

export const pointsTxLabel: Record<PointsTxType, string> = {
  SIGNUP_BONUS: 'Стартовый бонус',
  HOLD: 'Зарезервировано',
  RELEASE: 'Вернулись',
  CREDIT: 'Начислено за вещь',
  DEBIT: 'Списано', // reserved (admin/penalty), not in the success path (D-07)
  REFERRAL_REWARD: 'За приглашённую подругу', // D-132
  REFERRAL_CLAWBACK: 'Отмена награды за приглашение', // D-132
  PROMO: 'По промокоду', // D-151
};

/** Mandatory legal framing shown on any points / balance surface (ст. 572 ГК / ToS). */
export const POINTS_NOT_MONEY = 'Баллы — это твой показатель активности, а не деньги. Их нельзя вывести или купить.';
