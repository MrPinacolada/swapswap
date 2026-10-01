/**
 * Когда плашки «Уведомления выключены» и «Вышла новая версия» въезжают над лентой (D-172,
 * owner 2026-10-01).
 *
 * ЗАЧЕМ. Плашки висели с первого кадра ленты, и владелец увидел, что люди к ним привыкают и не
 * тапают: «кажется, что ок, что они там всегда». Закрыть их нельзя (решение 31.08, шапка
 * `pushBanner.ts`), так что внимание может дать только момент появления. Теперь плашка въезжает,
 * когда человек уже листает: «спустя скажем 10 секунд листания ленты».
 *
 * ПРАВИЛА (гейты ux + impeccable 2026-10-01):
 * · Часы копят только время ленты в фокусе при приложении на переднем плане. Шторка, другой
 *   экран, фон — часы стоят.
 * · Первая плашка — через 10 с после первого свайпа сессии. Кто не свайпает вовсе (читает
 *   карточку, смотрит фото), получает её через 20 с ленты.
 * · Часы одни на приложение: Shop и Даром листаются под одним счётом, плашка въезжает один раз и
 *   на второй ленте уже стоит на месте.
 * · Плашки по одной: вторая через 10 с после первой. Первыми уведомления (без них не приходят
 *   заявки), обновление вторым; если плашка одна, она первая.
 * · Въехала — висит до конца сессии. Сессия кончается холодным стартом или возвратом из фона
 *   после 30 минут и дольше: тогда снова отсчёт и снова въезд.
 * · Въезд только в покое: палец не на карточке, и с отпускания или свайпа прошло не меньше
 *   400 мс (выброс карточки 230 мс плюс досадка). Плашка встаёт над колодой и сдвигает её вниз;
 *   под пальцем это сбило бы жест.
 *
 * Здесь чистые функции над состоянием с явным `now`: их проверяет тест, а стор
 * (`store/bannerReveal.ts`) только держит состояние и будит себя таймером.
 */

export const REVEAL_AFTER_SWIPE_MS = 10_000;
export const REVEAL_NO_SWIPE_MS = 20_000;
export const REVEAL_STEP_MS = 10_000;
export const NEW_SESSION_AFTER_MS = 30 * 60_000;
export const SETTLE_MS = 400;

/** Сколько плашек раскрыто: 0 — ни одной, 1 — первая, 2 — обе. */
export type RevealStage = 0 | 1 | 2;

export interface RevealClock {
  /** Время ленты в фокусе, накопленное до `runningSince`. */
  focusMs: number;
  /** Часы идут с этого момента (лента в фокусе и приложение активно). */
  runningSince: number | null;
  counting: boolean;
  /** Время ленты на часах в момент первого свайпа сессии; null — свайпа ещё не было. */
  firstSwipeAtMs: number | null;
  stage: RevealStage;
  /** Последнее отпускание пальца или свайп: от него отсчитывается покой. */
  lastActivityAt: number | null;
  touching: boolean;
  backgroundAt: number | null;
}

export function initialClock(): RevealClock {
  return {
    focusMs: 0,
    runningSince: null,
    counting: false,
    firstSwipeAtMs: null,
    stage: 0,
    lastActivityAt: null,
    touching: false,
    backgroundAt: null,
  };
}

export function focusElapsed(c: RevealClock, now: number): number {
  return c.focusMs + (c.runningSince == null ? 0 : Math.max(0, now - c.runningSince));
}

/** Лента вошла в фокус или вышла из него (фон тоже выводит ленту из фокуса). */
export function setCounting(c: RevealClock, counting: boolean, now: number): RevealClock {
  if (counting && c.runningSince == null) return { ...c, counting, runningSince: now };
  if (!counting && c.runningSince != null) {
    return { ...c, counting, focusMs: focusElapsed(c, now), runningSince: null };
  }
  return { ...c, counting };
}

/** Свайп карточки на любой ленте: первый заводит отсчёт, каждый откладывает въезд. */
export function noteSwipe(c: RevealClock, now: number): RevealClock {
  return {
    ...c,
    firstSwipeAtMs: c.firstSwipeAtMs ?? focusElapsed(c, now),
    lastActivityAt: now,
  };
}

/** Палец лёг на карточку или ушёл с неё. Отпускание — тоже активность: дальше выброс. */
export function noteTouch(c: RevealClock, down: boolean, now: number): RevealClock {
  return down ? { ...c, touching: true } : { ...c, touching: false, lastActivityAt: now };
}

export function noteBackground(c: RevealClock, now: number): RevealClock {
  return { ...setCounting(c, false, now), backgroundAt: now };
}

/** Возврат из фона: после долгого отсутствия это новая сессия, плашки снова ждут отсчёта. */
export function noteForeground(c: RevealClock, now: number): RevealClock {
  if (c.backgroundAt != null && now - c.backgroundAt >= NEW_SESSION_AFTER_MS) {
    return initialClock();
  }
  return { ...c, backgroundAt: null };
}

/** Время ленты, когда дозревает первая плашка. */
function firstDueMs(c: RevealClock): number {
  return c.firstSwipeAtMs == null
    ? REVEAL_NO_SWIPE_MS
    : Math.min(c.firstSwipeAtMs + REVEAL_AFTER_SWIPE_MS, REVEAL_NO_SWIPE_MS);
}

/** До какой стадии дозрели часы, без оглядки на палец. */
export function dueStage(c: RevealClock, now: number): RevealStage {
  const t = focusElapsed(c, now);
  const first = firstDueMs(c);
  if (t >= first + REVEAL_STEP_MS) return 2;
  if (t >= first) return 1;
  return 0;
}

function settled(c: RevealClock, now: number): boolean {
  return !c.touching && (c.lastActivityAt == null || now - c.lastActivityAt >= SETTLE_MS);
}

/**
 * Раскрыть следующую плашку, если пора и колода в покое. По одной за раз: две плашки, въехавшие
 * в один кадр, читались бы одним блоком, и вторую глаз пропустил бы как дубль.
 *
 * `cap` — сколько плашек сейчас есть что показывать. Стадия не убегает вперёд пустой: плашка,
 * которой стало что сказать позже (проверка версии ответила через минуту), въедет в следующую
 * паузу колоды, а не выскочит сразу под пальцем.
 */
export function advance(c: RevealClock, now: number, cap: number = 2): RevealClock {
  if (c.stage >= Math.min(cap, 2) || dueStage(c, now) <= c.stage || !settled(c, now)) return c;
  return { ...c, stage: (c.stage + 1) as RevealStage };
}

/**
 * Через сколько миллисекунд проверить снова, или null, если ждать нечего: всё, что есть,
 * раскрыто, часы стоят или палец на карточке (отпускание разбудит стор само).
 */
export function nextCheckMs(c: RevealClock, now: number, cap: number = 2): number | null {
  if (c.stage >= Math.min(cap, 2) || c.touching) return null;
  if (dueStage(c, now) > c.stage) {
    // Пора, но колода ещё не успокоилась после свайпа или отпускания.
    return c.lastActivityAt == null ? 0 : Math.max(0, SETTLE_MS - (now - c.lastActivityAt));
  }
  if (c.runningSince == null) return null;
  const target = c.stage === 0 ? firstDueMs(c) : firstDueMs(c) + REVEAL_STEP_MS;
  return Math.max(0, target - focusElapsed(c, now));
}

export type RevealBanner = 'push' | 'update';

/**
 * Очередь плашек: уведомления первыми, обновление вторым; одна плашка — всегда первая.
 * 0 — плашке нечего показывать.
 */
export function bannerRank(
  banner: RevealBanner,
  eligible: Record<RevealBanner, boolean>,
): 0 | 1 | 2 {
  if (!eligible[banner]) return 0;
  if (banner === 'push') return 1;
  return eligible.push ? 2 : 1;
}
