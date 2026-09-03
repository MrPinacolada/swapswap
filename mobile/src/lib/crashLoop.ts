/**
 * Счётчик крашей корневого ErrorBoundary — чтобы «Перезапустить» не превращалось в петлю.
 *
 * ЗАЧЕМ. Фолбэк бордера перезапускает поддерево, но НЕ трогает модульное состояние (zustand,
 * подписки, очереди) — а именно оно чаще всего и воспроизводит краш. 02.09.2026 это выглядело
 * так: рендер-ошибка → фолбэк → человек жмёт «Перезапустить» → полный старт приложения (все
 * запросы заново, новый WS) → тот же краш через секунду. Четыре круга за пять секунд, четыре
 * повисших WS-соединения, сессия кончилась ничем. Второй и третий круг ещё имеют смысл (часть
 * ошибок — гонка, и повтор их лечит), четвёртый — уже нет: дальше нужен полный перезапуск JS,
 * который сбрасывает и модульное состояние тоже.
 */

/** Сколько подряд крашей считаем петлёй. Три — потому что два повтора реально спасают гонки. */
export const CRASH_LOOP_LIMIT = 3;
/** Окно, за которое краши считаются «подряд». Краш вчера и краш сегодня — не петля. */
export const CRASH_LOOP_WINDOW_MS = 60_000;

export interface CrashLoop {
  /** Крашей в текущем окне. */
  crashes: number;
  /** Момент первого краша окна (мс, `Date.now()`). */
  firstAt: number;
}

export const NO_CRASHES: CrashLoop = { crashes: 0, firstAt: 0 };

/** Записать краш. Окно скользит по ПЕРВОМУ краху: серия обязана уложиться в окно целиком,
 *  иначе это не петля, а разные поломки в разное время. */
export function noteCrash(
  prev: CrashLoop,
  now: number,
  windowMs: number = CRASH_LOOP_WINDOW_MS,
): CrashLoop {
  if (prev.crashes === 0 || now - prev.firstAt > windowMs) return { crashes: 1, firstAt: now };
  return { crashes: prev.crashes + 1, firstAt: prev.firstAt };
}

/** Пора перестать предлагать простой повтор. */
export function isCrashLoop(state: CrashLoop, limit: number = CRASH_LOOP_LIMIT): boolean {
  return state.crashes >= limit;
}
