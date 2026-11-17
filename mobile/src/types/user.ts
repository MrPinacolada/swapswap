import type { Features } from './features';
import type { Birth, Fit } from './onboarding';
/** Зеркало бэка `schemas/user.py`: UserRead (поля, которые читает клиент). */
export interface User {
  id: number;
  phone: string;
  name: string | null;
  city: string | null;
  district: string | null;
  /** B-08 гейт согласий после входа: true — согласия нет или версия устарела. */
  consent_required: boolean;
  consent_version: string | null;
  /** Волна 5 (2.5): её фото с лицом → коллаж мудборда. null — ещё не решала. */
  mood_face_consent?: boolean | null;
  /** Согласие «Примерять образы на моём фото» (вход 3, юр-гейт 17.11). */
  tryon_consent?: boolean;
  /** Волна 7: выключатель «Образ на мне каждое утро». */
  daily_on_me_enabled?: boolean;
  /** D-55 PR-B2 (Цель 9): согласие на Telegram-канал (трансграничная передача). false → перед
   * подключением бота показываем consent-чекпойнт. */
  telegram_consent: boolean;
  /** Аккаунт старше суток (сервер); `false` — новый: запасной показ образа из канала. */
  onboarding_existing?: boolean;
  /** Тариф и допуски, мерки и дата рождения. */
  features?: Features | null;
  fit?: Fit | null;
  birth?: Birth | null;
}
