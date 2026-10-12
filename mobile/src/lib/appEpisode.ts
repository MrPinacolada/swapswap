/**
 * Граница эпизода D-60 (per-foreground) по событиям AppState. Чистый модуль без RN: переходы
 * запираются тестом (`lib/__tests__/appEpisode.test.ts`), а подписку держит `telemetry`.
 *
 * I2 (план ленты 25.09): на iOS между `active` и `background` есть `inactive` — шторка пунктов
 * управления, входящий звонок, баннер уведомления, переключатель приложений. Прежний обработчик
 * считал новым эпизодом ЛЮБОЙ приход в `active`, и после каждого «потянула шторку и вернулась»
 * `session_seq` ленты начинался с единицы, а счётчики свайпов эпизода обнулялись, так и не
 * уехав в `client:session_end` (он шлётся только на `background`). Бакеты усталости по глубине
 * сессии и сами сессии при этом дробились. Новый эпизод начинается только после настоящего фона.
 *
 * Аналитика v2 (§3 `docs/research/analytics-v2-2026-10-12`): та же граница режет «заходы» —
 * `episode_id` новый на холодном старте и на каждом возвращении из фона, и только на них.
 */
export type AppStateLike = 'active' | 'background' | 'inactive' | 'unknown' | 'extension' | string;

export type EpisodeEdge = 'end' | 'start' | null;

export class EpisodeBoundary {
  private backgrounded: boolean;

  /** `initial` — `AppState.currentState` на момент подписки. Процесс, поднятый в фоне (iOS
   * prewarm), ещё не начал заход: первый настоящий выход на передний план даст `start`, а не
   * пройдёт молча, как возврат из `inactive`. Пусто или `unknown` — считаем, что мы на экране. */
  constructor(initial?: AppStateLike | null) {
    this.backgrounded = initial === 'background';
  }

  /** Приложение сейчас в фоне: заход не идёт. */
  get away(): boolean {
    return this.backgrounded;
  }

  /** `end` — ушли в фон (слать итог эпизода), `start` — вернулись ИЗ ФОНА (сбросить счётчики),
   * `null` — ничего не случилось (включая `inactive` и возврат из него). */
  onChange(next: AppStateLike): EpisodeEdge {
    if (next === 'background') {
      if (this.backgrounded) return null;
      this.backgrounded = true;
      return 'end';
    }
    if (next === 'active' && this.backgrounded) {
      this.backgrounded = false;
      return 'start';
    }
    return null;
  }
}

/** Формат `episode_id` / `launch_id`, который принимает сервер (аналитика v2, волна 1, п.4). */
export const EPISODE_ID_RE = /^[A-Za-z0-9_-]{8,64}$/;

/** Что делать с событием авторизованного канала, пока оно ждёт сессии. */
export type AuthedEventFate = 'send' | 'wait' | 'drop';

/**
 * Судьба события авторизованного канала по состоянию входа.
 *
 * Такие события едут только с JWT (в pre-auth allowlist их нет и не будет: заход без человека
 * серверу не нужен), а на холодном старте токена в памяти ещё нет — сессия восстанавливается из
 * хранилища сотни миллисекунд, на плохой сети секунды. Выброси событие сразу, и пропадали бы
 * молча почти все холодные `client:episode_start` и `client:ota_update {applied}` — первое, что
 * шлёт свежий бандл (tester №2, 12.10). Поэтому:
 * - токен есть — `send`;
 * - вход ещё не выяснен (`hydrated` ложен) или сессия восстановлена без сети (`signedIn` при
 *   пустом токене, токен приедет с первым рефрешем) — `wait`: держим в памяти до исхода;
 * - сессии нет — `drop`. Вход по коду позже в этом же заходе событие не воскрешает: оно случилось
 *   без человека, а связывать pre-auth с человеком вправе только сервер (security-гейт 12.10).
 */
export function authedEventFate(auth: {
  token: boolean;
  hydrated: boolean;
  signedIn: boolean;
}): AuthedEventFate {
  if (auth.token) return 'send';
  if (!auth.hydrated || auth.signedIn) return 'wait';
  return 'drop';
}
