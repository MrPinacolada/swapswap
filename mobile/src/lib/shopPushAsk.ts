/**
 * Карточка-просьба об уведомлениях в колоде Shop: когда она встаёт и что делает ответ (владелец
 * 04–05.10.2026, холст «Shop: дуэль и ответы вещей», кадры 05–07).
 *
 * ЗАЧЕМ. Плашка над лентой висела всегда и не работала: по срезу 04.10 включённых уведомлений
 * почти нет. Владелец: просить «через свайп», «по экспоненте — сначала на 3-й, потом на 9-й, потом
 * на 15-й, чтобы не сводить человека с ума, после какого-то шага ресетить и показывать опять с
 * 3-й». Плашку над лентой Shop сняли вместе с выкатом карточки (05.10).
 *
 * ПРАВИЛА. Счёт идёт по сердечкам ЭТОЙ сессии ленты Shop. Шаг лестницы — сколько раз карточку уже
 * показали без согласия: на нулевом шаге она встаёт на 3-м сердечке, на первом на 9-м, на втором
 * на 15-м. Не больше одной за сессию. После третьего показа без согласия пауза 7 дней и снова с
 * 3-го. Круги не кончаются (владелец 05.10: «нет, и круг должен быть 7 дней»).
 *
 * «Без согласия» — любой исход, кроме гранта: «не сейчас», отказ в системном диалоге, переход в
 * настройки без включения. Считать только «не сейчас» значило бы показывать карточку каждой
 * сессией тому, кто отказал в диалоге: шаг бы не двигался.
 *
 * Разрешение ОС уже есть — карточки нет вовсе: собирать нечего. ОС больше не покажет диалог
 * (`denied`) — карточка та же по расписанию, но ведёт в системные настройки (кадр 06).
 *
 * Состояние лестницы хранится на устройстве (SecureStore, `store/shopPushAsk.ts`), а не на
 * сервере: разрешение на уведомления — свойство устройства, и на новом телефоне спросить заново
 * правильно.
 */
import type { PushPermission } from './registerForPush';

/** Номер сердечка в сессии, на котором встаёт карточка, по шагу лестницы. */
export const ASK_HEARTS = [3, 9, 15] as const;
/** Пауза после полного круга без согласия. */
export const ASK_PAUSE_MS = 7 * 24 * 60 * 60 * 1000;
/** Тишина в ленте дольше этого начинает новую сессию: счёт сердечек и «уже спрашивали» с нуля. */
export const ASK_SESSION_GAP_MS = 30 * 60 * 1000;

export interface AskRecord {
  /** Шаг лестницы, 0..2: сколько раз в этом круге карточку показали без согласия. */
  step: number;
  /** epoch ms, до которого карточку не показываем; 0 — паузы нет. */
  pauseUntil: number;
  /** Сколько полных кругов прошло. Только для аналитики. */
  cycle: number;
}

export const EMPTY_ASK: AskRecord = { step: 0, pauseUntil: 0, cycle: 0 };

/** `ask` — системный диалог ещё можно поднять (кадр 05); `settings` — только настройки (кадр 06). */
export type AskKind = 'ask' | 'settings';

export interface AskInput {
  record: AskRecord;
  /** Номер этого сердечка в сессии, с единицы. */
  hearts: number;
  askedThisSession: boolean;
  permission: PushPermission;
  /** Есть ли нативная часть уведомлений. Без неё диалога нет, и обещать его нельзя (D-10a). */
  supported: boolean;
  now: number;
}

export function decideShopAsk(input: AskInput): AskKind | null {
  if (!input.supported) return null;
  if (input.permission === 'granted') return null;
  if (input.askedThisSession) return null;
  if (input.now < input.record.pauseUntil) return null;
  const at = ASK_HEARTS[Math.min(Math.max(input.record.step, 0), ASK_HEARTS.length - 1)];
  if (input.hearts !== at) return null;
  return input.permission === 'denied' ? 'settings' : 'ask';
}

/**
 * Лестница после показа. Грант лестницу не трогает: карточку дальше гасит само разрешение, а если
 * его потом отзовут в настройках, просьба вернётся с того же шага, а не с начала круга.
 */
export function afterAsk(record: AskRecord, granted: boolean, now: number): AskRecord {
  if (granted) return record;
  const step = record.step + 1;
  if (step < ASK_HEARTS.length) return { ...record, step };
  return { step: 0, pauseUntil: now + ASK_PAUSE_MS, cycle: record.cycle + 1 };
}

export function parseAskRecord(raw: string | null): AskRecord {
  if (!raw) return EMPTY_ASK;
  try {
    const r = JSON.parse(raw) as Partial<AskRecord> | null;
    if (typeof r !== 'object' || r === null) return EMPTY_ASK;
    const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : 0);
    return {
      step: Math.min(Math.max(Math.trunc(num(r.step)), 0), ASK_HEARTS.length - 1),
      pauseUntil: num(r.pauseUntil),
      cycle: Math.max(Math.trunc(num(r.cycle)), 0),
    };
  } catch {
    return EMPTY_ASK; // повреждённая запись = начало лестницы, это безопасная сторона
  }
}

/** Тексты карточки (кадры 05–06). Ни рекламы, ни времени отправки (владелец 05.10). */
export const ASK_COPY = {
  ask: {
    badge: 'Только что сохранила',
    title: 'Скажем, когда подешевеет',
    body: 'Напишем, если вещь из сохранённых станет дешевле или пропадёт из продажи.',
    cta: 'Включить',
    a11yCta: 'Включить уведомления',
  },
  settings: {
    title: 'Уведомления выключены в настройках телефона',
    body: 'Включи их для SWAP, и мы напишем, когда сохранённое подешевеет.',
    cta: 'Открыть настройки',
    a11yCta: 'Открыть настройки телефона',
  },
  notNow: 'Не сейчас',
} as const;
