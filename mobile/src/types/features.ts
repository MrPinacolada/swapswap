/**
 * Что человеку положено по тарифу и сколько осталось (SWAP 2.0, волна 0, спека §2.2).
 *
 * Зеркало Pydantic-схемы `backend/app/schemas/features.py` — менять парой. Клиент только
 * показывает: числа считает сервер. Приходит блоком `features` в `GET /users/me` (только тем, кому
 * 2.0 открыт; иначе `null`) и целиком в `GET /me/entitlements`.
 */
export type Plan = 'free' | 'basic' | 'pro';

/** Волна 6 (2.4): откуда открыт экран доступа — зеркало `access.OFFER_TRIGGERS`. */
export type OfferTrigger = 'wall' | 'tryon_out' | 'video' | 'ending' | 'profile' | 'mood' | 'stylist' | 'wardrobe';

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
  /** Волна 6 (2.2): оплаченный вперёд срок — тариф и границы; денег и цен здесь нет. */
  next_plan: 'basic' | 'pro' | null;
  next_starts_at: string | null;
  next_period_end: string | null;
  /** До конца ≤ 3 дней и следующий срок не оплачен — плашка «Basic до 12 ноября». */
  access_ends_soon: boolean;
  /** Можно ли оплатить ещё срок вперёд (горизонт — один срок). */
  can_buy_ahead: boolean;
  /** Остаток пакетов примерок D-55: остаток на экране = бюджет + пакеты. */
  tryon_wallet: number;
  /** Старый остаток пакетов образов (D-189). */
  look_wallet?: number;
  /** Доступ сейчас продаётся (флаг и касса): показывать ли кнопки доступа. */
  access_on: boolean;
  /** Бесплатный Шкаф заполнен (D-189): новая вещь сразу открывает экран доступа. */
  wardrobe_full?: boolean;
  /** Срок кончился за последние сутки, нового нет — «Доступ Basic закончился». */
  ended_plan: 'basic' | 'pro' | null;
  /** Волна 1 (§2.1): пройти онбординг 2.0 (отдельно от `onboarding_required` старого клиента). */
  onboarding2_required: boolean;
}
