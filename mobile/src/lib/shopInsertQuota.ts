import AsyncStorage from '@react-native-async-storage/async-storage';

/**
 * Потолки вставок в колоде Shop (владелец 05.10: «не засрём колоду?»):
 * - не больше `INSERTS_PER_SESSION` вставок за сессию суммарно (просьба, образ) — считает экран
 *   ленты, по порядку появления: просьба на 3-м сердечке, образ с 8-й карточки;
 * - образ не чаще `LOOK_PER_DAY` раза в день — здесь, по местной дате телефона. Состав образа и
 *   так меняется раз в день, а заход в ленту бывает несколько раз за день. «Дуэль» снята 15.10.
 *
 * Счёт дня живёт на устройстве (AsyncStorage): это вопрос «не надоесть», а не учёт.
 */
export const INSERTS_PER_SESSION = 2;
export const LOOK_PER_DAY = 1;

const KEY = 'shop_insert_day_v1';

interface DayCount {
  day: string;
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
  if (!cache || cache.day !== day) cache = { day, looks: 0 };
  return cache;
}

/** Прочитать счёт дня с диска. До чтения счёт — ноль: худшее, что выйдет, одна лишняя вставка. */
export async function hydrateInsertDay(): Promise<void> {
  try {
    const raw = await AsyncStorage.getItem(KEY);
    if (!raw) return;
    const r = JSON.parse(raw) as Partial<DayCount> | null;
    if (r && typeof r.day === 'string' && r.day === localDay()) {
      cache = { day: r.day, looks: typeof r.looks === 'number' ? r.looks : 0 };
    }
  } catch {
    // повреждённая запись = новый день
  }
}

export function canLookToday(): boolean {
  return today().looks < LOOK_PER_DAY;
}

export function noteInsertShown(_kind: 'look'): void {
  const c = today();
  c.looks += 1;
  void AsyncStorage.setItem(KEY, JSON.stringify(c)).catch(() => undefined);
}

/** Только для тестов. */
export function __resetInsertDay(): void {
  cache = null;
}
