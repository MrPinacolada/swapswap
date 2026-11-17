import AsyncStorage from '@react-native-async-storage/async-storage';

/**
 * Первый ответ Нити по мудборду (вход 3, SPEC-3, шаг 13; холст В8): после входа «Сегодня»
 * показывает его строкой у поля «Спроси, с чем носить…» — до первого нажатия, не дольше трёх суток.
 * Только на этом устройстве: это подсказка экрана, а не данные.
 */
const KEY = 'swap.entry.nit';
const TTL_MS = 3 * 86_400_000;

export interface EntryNit {
  answerId: number;
  /** Первый образ уже на ней. */
  worn: boolean;
}

export async function rememberEntryNit(answerId: number, worn: boolean): Promise<void> {
  try {
    await AsyncStorage.setItem(KEY, JSON.stringify({ answerId, worn, at: Date.now() }));
  } catch {
    // Без строки на «Сегодня» вход не страдает.
  }
}

export async function readEntryNit(now: number = Date.now()): Promise<EntryNit | null> {
  try {
    const raw = await AsyncStorage.getItem(KEY);
    if (!raw) return null;
    const v = JSON.parse(raw) as { answerId?: unknown; worn?: unknown; at?: unknown };
    if (typeof v.answerId !== 'number' || typeof v.at !== 'number' || now - v.at > TTL_MS) return null;
    return { answerId: v.answerId, worn: v.worn === true };
  } catch {
    return null;
  }
}

export async function forgetEntryNit(): Promise<void> {
  try {
    await AsyncStorage.removeItem(KEY);
  } catch {
    // нечего забывать
  }
}
