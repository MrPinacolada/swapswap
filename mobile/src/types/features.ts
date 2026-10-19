/**
 * Что человеку положено по тарифу и сколько осталось (SWAP 2.0, волна 0, спека §2.2).
 *
 * Зеркало Pydantic-схемы `backend/app/schemas/features.py` — менять парой. Клиент только
 * показывает: числа считает сервер. Приходит блоком `features` в `GET /users/me` (только тем, кому
 * 2.0 открыт; иначе `null`) и целиком в `GET /me/entitlements`.
 */
export type Plan = 'free' | 'basic' | 'pro';

export interface Features {
  plan: Plan;
  /** Конец оплаченного периода (ISO); у бесплатных — `null`. */
  period_end: string | null;
  /** Образ на ней: осталось вызовов в текущем допуске. */
  look_left: number;
  /** Когда допуск образа снова вырастет («покажу на тебе с…»). */
  look_next_at: string | null;
  /** Бесплатные утра «образ на ней»; у платных — `null`. */
  on_me_openings_left: number | null;
  /** Пора показать стену. */
  wall: boolean;
  /** Последнее бесплатное утро — вечером накануне предупреждение. */
  wall_tomorrow: boolean;
  /** Счётчик на кнопке примерки. */
  tryon_left: number;
  tryon_total: number;
  /** Первая бесплатная попытка «образ под знак на себе»; у платных — `null`. */
  tryon_sign_left: number | null;
  /** Ответы Нити; `null` — без потолка. */
  stylist_left: number | null;
  video_left: number;
  /** Когда можно пересобрать мудборд. */
  mood_rebuild_at: string | null;
  queue_priority: boolean;
  /** Волна 1 (§2.1): пройти онбординг 2.0 (отдельно от `onboarding_required` старого клиента). */
  onboarding2_required: boolean;
}
