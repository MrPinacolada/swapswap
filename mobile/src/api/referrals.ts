import { api } from './client';
import type { ReferralLink, ReferralPending } from '../types/referral';

/** Реферальная программа (D-132). Контракт — `docs/architecture/referral-spec.md` §3. */

/** Постоянная ссылка приглашения. Зовётся ПО ТАПУ по кнопке, а не на фокусе профиля: профиль и
 *  так шлёт четыре запроса при входе, а ссылка нужна ровно в момент отправки. */
export function getMyReferralLink(): Promise<ReferralLink> {
  return api<ReferralLink>('/referrals/me');
}

/** Ждёт ли человека вопрос «тебя пригласила N». `null` (или пустое имя) — не ждёт, и это
 *  подавляющее большинство. Ручка ищет заявку по hmac СВОЕГО подтверждённого номера. */
export function getPendingReferral(): Promise<ReferralPending | null> {
  return api<ReferralPending | null>('/referrals/pending');
}

/** Явное «да, всё верно». Отправляется ТОЛЬКО по кнопке — см. `lib/referral.ts`. */
export function confirmReferral(): Promise<void> {
  return api<void>('/referrals/confirm', { method: 'POST' });
}

/** Явное «это не я»: заявка на бэке удаляется физически, записи о реферале не создаётся вовсе
 *  (инвариант 1 спеки — мягкий флаг читался бы как фиктивная реализация права субъекта). */
export function declineReferral(): Promise<void> {
  return api<void>('/referrals/decline', { method: 'POST' });
}
