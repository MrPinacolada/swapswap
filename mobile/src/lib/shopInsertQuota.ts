import AsyncStorage from '@react-native-async-storage/async-storage';

/**
 * Потолки вставок в колоде Shop (владелец 05.10: «не засрём колоду?»):
 * - не больше `INSERTS_PER_SESSION` вставок за сессию суммарно (просьба, дуэль, образ) — считает
 *   экран ленты, по порядку появления: просьба на 3-м сердечке, дуэль с 5-го, образ с 8-й карточки;
 * - дуэль не больше `DUEL_PER_DAY` в день, образ не чаще `LOOK_PER_DAY` раза в день — здесь, по
 *   местной дате телефона. Состав образа и так меняется раз в день, а заход в ленту бывает
 *   несколько раз за день: по-сессионный счёт давал бы три образа и шесть дуэлей.
 *
 * Счёт дня живёт на устройстве (AsyncStorage): это вопрос «не надоесть», а не учёт.
 */
export const INSERTS_PER_SESSION = 2;
export const DUEL_PER_DAY = 2;
export const LOOK_PER_DAY = 1;

const KEY = 'shop_insert_day_v1';

interface DayCount {
  day: string;
  duels: number;
  looks: number;
}

let cache: DayCount | null = null;

export function localDay(now: Date = new Date()): string {
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${now.getFullYear()}-${m}-${d}`;
}

function today(): DayCount {
  const day = localDay();
  if (!cache || cache.day !== day) cache = { day, duels: 0, looks: 0 };
  return cache;
}

/** Прочитать счёт дня с диска. До чтения счёт — ноль: худшее, что выйдет, одна лишняя вставка. */
export async function hydrateInsertDay(): Promise<void> {
  try {
    const raw = await AsyncStorage.getItem(KEY);
    if (!raw) return;
    const r = JSON.parse(raw) as Partial<DayCount> | null;
    if (r && typeof r.day === 'string' && r.day === localDay()) {
      cache = {
        day: r.day,
        duels: typeof r.duels === 'number' ? r.duels : 0,
        looks: typeof r.looks === 'number' ? r.looks : 0,
      };
    }
  } catch {
    // повреждённая запись = новый день
  }
}

export function canDuelToday(): boolean {
  return today().duels < DUEL_PER_DAY;
}

export function canLookToday(): boolean {
  return today().looks < LOOK_PER_DAY;
}

export function noteInsertShown(kind: 'duel' | 'look'): void {
  const c = today();
  if (kind === 'duel') c.duels += 1;
  else c.looks += 1;
  void AsyncStorage.setItem(KEY, JSON.stringify(c)).catch(() => undefined);
}

/** Только для тестов. */
export function __resetInsertDay(): void {
  cache = null;
}
