/**
 * Инцидент 02.09.2026: четыре полных перезапуска дерева за пять секунд, каждый — свежий старт
 * приложения и новый WS. Здесь под тестом решение «пора перестать предлагать простой повтор».
 */
import {
  CRASH_LOOP_LIMIT,
  CRASH_LOOP_WINDOW_MS,
  NO_CRASHES,
  isCrashLoop,
  noteCrash,
} from '../crashLoop';

describe('noteCrash', () => {
  it('первый краш открывает окно', () => {
    expect(noteCrash(NO_CRASHES, 1000)).toEqual({ crashes: 1, firstAt: 1000 });
  });

  it('краши подряд копятся в одном окне', () => {
    const a = noteCrash(NO_CRASHES, 1000);
    const b = noteCrash(a, 2000);
    const c = noteCrash(b, 3000);
    expect(c).toEqual({ crashes: 3, firstAt: 1000 });
  });

  it('окно скользит по первому краху, а не по последнему', () => {
    // Серия обязана уложиться в окно целиком: иначе редкие падения раз в минуту за час
    // накопились бы в «петлю», которой не было.
    const a = noteCrash(NO_CRASHES, 0);
    const b = noteCrash(a, CRASH_LOOP_WINDOW_MS - 1);
    expect(b.crashes).toBe(2);
    const c = noteCrash(b, CRASH_LOOP_WINDOW_MS + 1);
    expect(c).toEqual({ crashes: 1, firstAt: CRASH_LOOP_WINDOW_MS + 1 });
  });

  it('окно настраивается', () => {
    const a = noteCrash(NO_CRASHES, 0, 100);
    expect(noteCrash(a, 101, 100).crashes).toBe(1);
    expect(noteCrash(a, 100, 100).crashes).toBe(2);
  });

  it('не мутирует прежнее состояние', () => {
    const a = noteCrash(NO_CRASHES, 1000);
    noteCrash(a, 1500);
    expect(a).toEqual({ crashes: 1, firstAt: 1000 });
    expect(NO_CRASHES).toEqual({ crashes: 0, firstAt: 0 });
  });
});

describe('isCrashLoop', () => {
  it('до порога — обычный повтор', () => {
    expect(isCrashLoop(NO_CRASHES)).toBe(false);
    expect(isCrashLoop({ crashes: CRASH_LOOP_LIMIT - 1, firstAt: 0 })).toBe(false);
  });

  it('на пороге и выше — петля', () => {
    expect(isCrashLoop({ crashes: CRASH_LOOP_LIMIT, firstAt: 0 })).toBe(true);
    expect(isCrashLoop({ crashes: CRASH_LOOP_LIMIT + 5, firstAt: 0 })).toBe(true);
  });

  it('сценарий 02.09: третий краш подряд закрывает простой повтор', () => {
    let s = noteCrash(NO_CRASHES, 0);
    expect(isCrashLoop(s)).toBe(false);
    s = noteCrash(s, 1800);
    expect(isCrashLoop(s)).toBe(false);
    s = noteCrash(s, 3000);
    expect(isCrashLoop(s)).toBe(true);
  });
});
