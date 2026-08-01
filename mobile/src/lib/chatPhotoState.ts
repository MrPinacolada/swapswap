import AsyncStorage from '@react-native-async-storage/async-storage';

/**
 * Локальное состояние показа фото в чате (D-80).
 *
 * Первое входящее фото в сделке приходит свёрнутым, дальше в этой же сделке кадры показываются
 * сразу. Флаг «уже раскрывала» держим на устройстве, а не на сервере — в отличие от D-49, где
 * server-side seen-state был нужен. Здесь потеря состояния безопасна по направлению: человек
 * получит лишний тап, то есть БОЛЬШЕ защиты, а не меньше. Ради этого не стоит ни ручки, ни
 * таблицы.
 *
 * `hidden` — кадры, которые человек убрал с глаз у себя («Скрыть фото»). Тоже локальное и тоже
 * односторонее: собеседник об этом не узнаёт, на сервере ничего не меняется.
 */
const revealKey = (dealId: number) => `chat:photos-revealed-at:${dealId}`;
const hiddenKey = (dealId: number) => `chat:photos-hidden:${dealId}`;

/**
 * Момент, когда человек впервые раскрыл кадр в этой сделке (ISO), либо null.
 *
 * Хранится ВРЕМЯ, а не флаг «да/нет», и это важно. С флагом один тап раскрывал всю историю
 * разом: заходишь в чат с тремя присланными фото, открываешь одно — и остальные два тоже
 * оказываются на экране, хотя ты их не просила (owner, 2026-08-01). Со временем правило
 * читается однозначно: раскрывается ровно то, на что нажали, а автоматически показываются
 * только кадры, пришедшие ПОСЛЕ этого момента — то есть уже после того, как собеседник принят
 * как нормальный.
 */
export async function loadRevealedAt(dealId: number): Promise<string | null> {
  try {
    return await AsyncStorage.getItem(revealKey(dealId));
  } catch {
    return null; // деградируем в сторону защиты: не знаем — значит сворачиваем
  }
}

export async function saveRevealedAt(dealId: number, iso: string): Promise<void> {
  try {
    await AsyncStorage.setItem(revealKey(dealId), iso);
  } catch {
    // не критично: в худшем случае следующий раз попросит тапнуть ещё раз
  }
}

/** После жалобы на кадр сворачиваем ленту обратно: следующие фото от этого собеседника снова
 *  открываются по тапу. Это и есть ответ на «сначала бирка, потом непристойность» — точечный,
 *  а не размазанный блюр на всех подряд. */
export async function resetRevealed(dealId: number): Promise<void> {
  try {
    await AsyncStorage.removeItem(revealKey(dealId));
  } catch {
    // см. выше
  }
}

export async function loadHidden(dealId: number): Promise<Set<number>> {
  try {
    const raw = await AsyncStorage.getItem(hiddenKey(dealId));
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(parsed) ? parsed.filter((v): v is number => typeof v === 'number') : []);
  } catch {
    return new Set();
  }
}

export async function saveHidden(dealId: number, ids: Set<number>): Promise<void> {
  try {
    await AsyncStorage.setItem(hiddenKey(dealId), JSON.stringify([...ids]));
  } catch {
    // не критично
  }
}

/** Идентификатор кадра для идемпотентности отправки. Генерируется ОДИН раз при выборе фото и
 *  переживает ретраи: по нему сервер отличает повтор после потерянного ответа от новой отправки.
 *  Charset и длина — под серверную маску `^[A-Za-z0-9_-]{8,64}$`. */
export function newClientMessageId(): string {
  const rand = () => Math.random().toString(36).slice(2, 10);
  return `${Date.now().toString(36)}${rand()}${rand()}`;
}
