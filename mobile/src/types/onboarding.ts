/**
 * Онбординг SWAP 2.0 (волна 1, `08-wave1-spec.md` §2). Зеркало `backend/app/schemas/onboarding2.py`
 * — менять парой.
 */
import type { ShopProductCard } from './shop';

/** `styles` · `about` · `limits` · `photo` · `boards` · `nit` — вход v4 по тесту 4 (`flow: 4`). */
export type OnboardingStep =
  | 'deck'
  | 'photo'
  | 'wait'
  | 'reveal'
  | 'done'
  | 'styles'
  | 'about'
  | 'limits'
  | 'boards'
  | 'nit';

/** Исход первого образа входа 3 на сервере. */
export type FirstLookOutcome = 'started' | 'grant_used' | 'daily_cap' | 'no_figure' | 'failed';

export type TryonStatus =
  | 'none'
  | 'queued'
  | 'rendering'
  | 'ready'
  | 'partial'
  | 'failed'
  | 'consent_missing';

/** Почему примерки входа нет: грант номера потрачен, собрать не из чего, нет своего фото,
 * выключено, суточный потолок. */
export type TryonReason = 'grant_used' | 'no_items' | 'no_photo' | 'disabled' | 'daily_cap';

/** Карточка колоды входа: зеркало `OnboardingDeckCard` — карточка ленты плюс чипы «цвет · стиль»
 *  (холст `QuizSwipe`). */
export interface OnboardingDeckCard extends ShopProductCard {
  tags: string[];
}

/** «Другие сочетания» на «Не очень» раскрытия (7г): зеркало `OnboardingAlternative`. */
export interface OnboardingAlternative {
  caption: string;
  items: { product_id: number; photo: string }[];
}

export interface OnboardingTryon {
  look_id: number | null;
  status: TryonStatus;
  reason: TryonReason | null;
  attempts: number;
  can_retry: boolean;
  /** Все вещи из сердец колоды — «Из того, что ты отметила», иначе «Подобрано для тебя». */
  all_hearted: boolean;
  titles: string[];
  result_url: string | null;
  video_status: string | null;
  video_url: string | null;
}

export interface OnboardingState {
  required: boolean;
  step: OnboardingStep;
  deck_done: boolean;
  photo_skipped: boolean;
  hearts: number;
  has_body_photo: boolean;
  city: string | null;
  fit_done: boolean;
  birth_done: boolean;
  started_at: string | null;
  tryon: OnboardingTryon | null;
  /** Через сколько опросить снова; `null` — статус конечный. */
  poll_after_ms: number | null;
  /** Версия входа: 4 — мудборд теста 4. Поля ниже — только у неё. */
  flow?: number;
  answer_id?: number | null;
  build_id?: number | null;
  first_look?: FirstLookOutcome | null;
  /** Тройку входа поставить не удалось (`mood_unavailable`, `mood_gen_limit`, …): экран мудбордов
   *  сразу «Не получилось», Нить отвечает по анкете. */
  build_error?: string | null;
}

export interface OnboardingStatePatch {
  step: 'photo' | 'done' | 'styles' | 'about' | 'limits' | 'boards' | 'nit';
  deck_done?: boolean;
  photo_skipped?: boolean;
  /** `photo → boards`: «Нарисовать с моими фото» или «без фото». */
  with_photos?: boolean;
}

// `refused` — модель отказалась разбирать снимок: не принимается, без «Всё равно использовать».
// `child` (волна 5, гейт legal 22.10) — на снимке ребёнок: тоже жёсткий отказ.
export type PhotoCheckReason = 'none' | 'many' | 'crop' | 'cover' | 'dark' | 'mirror' | 'refused' | 'child';

export interface PhotoBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface PhotoCheck {
  ok: boolean;
  reasons: PhotoCheckReason[];
  boxes: PhotoBox[];
  check: 'done' | 'skipped';
  check_id: string | null;
  allow_anyway: boolean;
}

/** Мерки и дата рождения (§3). Зеркало `FitRead` / `BirthRead` из `schemas/user.py`. */
export type Figure = 'shoulders' | 'hips' | 'hourglass' | 'straight' | 'round' | 'unknown';

export interface Fit {
  figure: Figure | null;
  height_cm: number | null;
  size_top: string | null;
  size_bottom: string | null;
  size_shoe: string | null;
}

export interface Birth {
  day: number | null;
  month: number | null;
  year: number | null;
  sun_sign: string | null;
  /** Волна 3: однозначная Венера; на границе пусто, пока не выбрала из `venus_candidates`. Старый
   *  бэк полей не присылает — `undefined`. */
  venus_sign?: string | null;
  venus_candidates?: string[] | null;
  /** `date` — по дате, `sign` — знак выбран руками. */
  source?: 'date' | 'sign' | null;
}
