/**
 * Офлайн «Сегодня» (9е, `08-wave1-spec.md` §5.6): последний `TodayOut` в AsyncStorage. Картинки
 * держит дисковый кэш `Img` по адресу без query, поэтому истёкший presign не мешает показать кадр.
 * Плюс счётчик открытий за день для события `today_open`.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';

import type { TodayOut } from '../types/today';

const KEY = 'today2:last';
const OPENS = 'today2:opens';
const WALL_LINE = 'today2:wallLineUntil';
const HIDDEN_EVENTS = 'today2:hiddenEvents';
/** «Не сейчас» у строки стены прячет её на 3 дня (`08-wave1-spec.md` §5.3). */
const WALL_LINE_PAUSE_MS = 3 * 24 * 60 * 60 * 1000;

export async function readCachedToday(): Promise<TodayOut | null> {
  try {
    const raw = await AsyncStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as TodayOut) : null;
  } catch {
    return null;
  }
}

export function writeCachedToday(out: TodayOut): void {
  void AsyncStorage.setItem(KEY, JSON.stringify(out)).catch(() => undefined);
}

export function clearCachedToday(): void {
  // Выход из сессии не должен падать из-за хранилища: каждый ключ отдельно и молча.
  for (const key of [KEY, OPENS, WALL_LINE, HIDDEN_EVENTS]) {
    try {
      void Promise.resolve(AsyncStorage.removeItem(key)).catch(() => undefined);
    } catch {
      // хранилище недоступно — чистить нечего
    }
  }
}

/** Номер открытия «Сегодня» за этот день (1, 2, …). */
export async function bumpOpenCount(day: string): Promise<number> {
  try {
    const raw = await AsyncStorage.getItem(OPENS);
    const prev = raw ? (JSON.parse(raw) as { day: string; n: number }) : null;
    const n = prev?.day === day ? prev.n + 1 : 1;
    await AsyncStorage.setItem(OPENS, JSON.stringify({ day, n }));
    return n;
  } catch {
    return 1;
  }
}

/** Строка стены закрыта «Не сейчас» и пауза ещё идёт. */
export async function wallLinePaused(now: number = Date.now()): Promise<boolean> {
  try {
    const raw = await AsyncStorage.getItem(WALL_LINE);
    return raw != null && Number(raw) > now;
  } catch {
    return false;
  }
}

/** Анонсы событий, скрытые крестиком в «В образе» (холст `TodayEvent`). Только это устройство. */
export async function hiddenEventIds(): Promise<number[]> {
  try {
    const raw = await AsyncStorage.getItem(HIDDEN_EVENTS);
    const ids: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(ids) ? ids.filter((x): x is number => typeof x === 'number') : [];
  } catch {
    return [];
  }
}

export function hideEvent(id: number, hidden: number[]): void {
  // Хвост в 20 id: событий в городе единицы, а ключ не должен расти вечно.
  const next = [...hidden.filter((x) => x !== id), id].slice(-20);
  void Promise.resolve(AsyncStorage.setItem(HIDDEN_EVENTS, JSON.stringify(next))).catch(() => undefined);
}

export function pauseWallLine(now: number = Date.now()): void {
  void Promise.resolve(AsyncStorage.setItem(WALL_LINE, String(now + WALL_LINE_PAUSE_MS))).catch(
    () => undefined,
  );
}
