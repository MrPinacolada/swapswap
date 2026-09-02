/**
 * Реферальная регистрация (D-132) — ручное зеркало Pydantic-схем бэка (`schemas/referral.py`).
 * Общего пакета типов в проекте нет: контракт правится с обеих сторон в одном PR.
 * Контракт целиком — `docs/architecture/referral-spec.md` §3.
 */

/** `GET /referrals/me`. Ссылка постоянная, одна на человека, создаётся лениво и идемпотентно.
 *  `invited_count` бэк НЕ отдаёт сознательно (инвариант 3: реакция приглашённого не должна
 *  становиться известна пригласившей) — только агрегат подтверждённых. */
export interface ReferralLink {
  token: string;
  link: string;
  credited_count: number;
  points_earned: number;
}

/** `GET /referrals/pending`. Тело может быть и `null` целиком — это обычный случай (человека
 *  никто не приглашал), поэтому вся мобилка разбирает ответ через `pendingReferrerName`. */
export interface ReferralPending {
  referrer_name: string | null;
}
