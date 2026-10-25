import type { Features } from './features';
import type { Birth, Fit } from './onboarding';
/** Mirrors backend schemas/user.py: UserRead. */
export interface User {
  id: number;
  phone: string;
  name: string | null;
  /** B-04: presigned URL (short-lived) or null when no photo is set. */
  avatar_url: string | null;
  /** B-04: free-text «о себе» (≤120), public to deal participants. */
  bio: string | null;
  rating: number;
  /** B-04: COMPLETED-deal count shown beside the rating (<3 → «Новый участник»). */
  deals_done: number;
  city: string | null;
  district: string | null;
  /** B-08 post-login consent gate: true → no consent on file or a stale version. */
  consent_required: boolean;
  consent_version: string | null;
  /** B-13/D-37 (Цель 5): true once the user granted the try-on body-photo trans-border consent
   * (point-of-use). The try-on flow shows the consent step first when this is false. */
  tryon_consent: boolean;
  /** Волна 5 (2.5): её фото с лицом → коллаж мудборда. null — ещё не решала (M10⁰ перед первой
   * сборкой), false — «Без моего фото». Старый бэк поле не шлёт. */
  mood_face_consent?: boolean | null;
  /** Волна 7: выключатель «Образ на мне каждое утро». Старый бэк поле не шлёт — включён. */
  daily_on_me_enabled?: boolean;
  /** D-55 PR-B2 (Цель 9): согласие на Telegram-канал (трансграничная передача). false → перед
   * подключением бота показываем consent-чекпойнт. */
  telegram_consent: boolean;
  // `push_transborder_consent` УБРАН ИЗ ЗЕРКАЛА 31.08.2026 (владелец, D-129). Бэк это поле ещё
  // отдаёт — но уже как копию трансграничного согласия и только ради бандлов 0.1.1, до которых
  // не доехал OTA. Отдельного согласия на пуши больше нет, читать здесь нечего: доставку гейтит
  // сервер по `trans_border_consent`, а плашка над лентой смотрит на разрешение ОС.
  /** #41: the user's own opt-out state for the public profile — the settings toggle reflects it. */
  public_hidden: boolean;
  /** Баннер «сердечко ≠ заявка» (gates 2026-08-12): false → показать после первого успешного
   * свайпа вправо. Optional: старый бэк поля не шлёт — undefined трактуем как «видел»
   * (fail-safe: лучше не показать, чем показывать каждому при рассинхроне релизов). */
  favorite_hint_seen?: boolean;
  /** Корешок «Хочу забрать» в ленте: false → человек ещё не подавал ни одной заявки, корешок
   * показывает состояние «первая заявка» (строка про хозяйку и 12 часов). Сервер ставит флаг САМ
   * на первой успешной заявке, отдельной ручки нет. Optional: старый бэк поля не шлёт —
   * undefined трактуем как «видел» (fail-safe, как у `favorite_hint_seen`). */
  request_hint_seen?: boolean;
  /** D-125: показать полноэкранный анонс образа дня ПРЯМО СЕЙЧАС. В отличие от соседнего
   *  `favorite_hint_seen` это признак ДЕЙСТВИЯ, а не факт «видел»: сервер уже сложил в него все
   *  пять условий (гардероб включён мастер-флагом, отметка о показе не стоит, образ дня ни разу
   *  не показывали, в гардеробе ноль вещей, аккаунту больше суток). Клиенту четыре последних взять
   *  неоткуда, поэтому он их и не считает. Optional: старый бэк поля не шлёт, и `undefined` значит «не показывать» —
   *  сторона безопасности та же, что у `favorite_hint_seen`, только пишется наоборот
   *  (`=== true` вместо `!== false`). */
  daily_look_promo_due?: boolean;
  /** Слушает ли сервер тумблер «Показывать и вещи с историей» (`include_worn` у ленты). FAIR-гейт
   *  живёт только в legacy-ветке; в колоде (feed-deck-spec §4) параметр принимается и
   *  игнорируется, при `feed_fair_blend_min = 0` гейта нет вовсе — сервер сводит оба случая сюда.
   *  false → тумблер убираем из шторки и не считаем активным фильтром (см. `lib/wornFilter`), но
   *  само значение НЕ сбрасываем: флаг обратим. Optional: старые бандлы (0.1.0/0.1.1) поля не
   *  знают, и `undefined` = «поддерживает» — прежнее поведение, тумблер на месте. */
  feed_worn_filter_supported?: boolean;
  /** D-0.36 / 08-ui-final §1.6: серверная позиция ленты `main | kids | free`. Читается на
   *  каждом `/users/me` и перекрывает диск, пока человек не переключил ленту сам в этой сессии
   *  (`store/feedModeSync`). Optional: старый бэк поля не шлёт — стор живёт диском, как раньше. */
  feed_position?: string;
  /** Разовые подсказки Shop (§2.1): тултип переключателя лент при первом открытии Shop и тултип
   *  диска при первом входе в Даром. Optional и fail-safe как `favorite_hint_seen`: только явный
   *  `false` открывает показ, `undefined` (старый бэк) = «видел». */
  hint_shop_switcher_seen?: boolean;
  hint_free_disc_seen?: boolean;
  /** Онбординг v2 (D-0.29, 08-ui-final §1.6). Считает сервер: `onboarding_version < 2` И Shop
   *  включён на бэке. true → единый обязательный проход, по завершении
   *  `POST /users/me/onboarding/complete`. Optional: старый бэк поля не шлёт, и `undefined` для
   *  навигатора значит «сервер не ответил» — гейт падает на локальную страховку
   *  (`lib/onboardingV2.shouldShowOnboarding`). */
  onboarding_required?: boolean;
  /** Аккаунт старше суток → первым идёт слайд-анонс «Теперь в SWAP есть магазины». */
  onboarding_existing?: boolean;
  /** Ни города, ни координат в базе → последним идёт слайд «Твой город» (D-0.30). */
  onboarding_needs_city?: boolean;
  /** Три факта слайда-анонса: вещей выложено, баланс, сделок в работе. Нули, когда онбординг
   *  не нужен (сервер не считает лишнего). */
  onboarding_facts?: OnboardingFacts;
  /** SWAP 2.0: тариф и допуски, мерки и дата — только когда 2.0 открыт, иначе `null`. */
  features?: Features | null;
  fit?: Fit | null;
  birth?: Birth | null;
}

/** Mirrors backend schemas/user.py: OnboardingFacts. */
export interface OnboardingFacts {
  items: number;
  points: number;
  deals: number;
}

/** #41: another participant's public profile (GET /users/{id}/public) — mirrors backend
 * PublicProfileRead. Strict whitelist: NO phone/bio/city/geo/consent. A deleted account surfaces
 * name/avatar = null with is_deleted true; rating/deal_count survive (past reputation). */
export interface PublicProfile {
  id: number;
  name: string | null;
  avatar_url: string | null;
  rating: number;
  deal_count: number;
  /** D-86: сервисный профиль платформы (вещи с выездного расхламления). */
  is_seed: boolean;
  is_deleted: boolean;
  items_count: number;
}
