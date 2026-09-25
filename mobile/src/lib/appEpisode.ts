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
 */
export type AppStateLike = 'active' | 'background' | 'inactive' | 'unknown' | 'extension' | string;

export type EpisodeEdge = 'end' | 'start' | null;

export class EpisodeBoundary {
  private backgrounded = false;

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
