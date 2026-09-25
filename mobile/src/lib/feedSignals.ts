/** Волна 1 поведенческой карты ленты (docs/architecture/feed-signals.md §4.1–4.2, §12.1):
 * чистая механика сигналов свайпа — dwell-часы с паузами, клэмпы контракта, карта позиций
 * страницы, сквозной счётчик карточек сессии, interaction_id.
 *
 * Файл сознательно БЕЗ импортов из react-native: jest проекта гоняет только чистый TS
 * (см. mobile/jest.config.js), а границы контракта — ровно то, что здесь надо тестировать.
 * Привязка к жизни приложения (AppState, границы эпизода D-60) живёт у вызывающих:
 * SwipeDeck/FeedScreen дёргают паузы, telemetry.installTelemetry дёргает resetFeedSessionSeq.
 *
 * Все клэмпы дублируют серверные границы (schemas свайпов волны 1) НА КЛИЕНТЕ тоже — сервер
 * мусор клэмпит сам, но слать заведомо невалидное (отрицательный dwell от скачка часов) — значит
 * кормить анти-фрод-эвристики §4.5 собственными артефактами. */

import type { SwipeSignals } from '../api/swipes';

/** Границы контракта — зеркало серверных Field-ограничений (§4.1 + §12.1). */
export const DWELL_MS_MAX = 120_000;
export const PHOTO_VIEWS_MAX = 20;
export const POSITION_MAX = 32_767; // SMALLINT
export const SESSION_SEQ_MAX = 32_767;

/** Целочисленный клэмп [0..max]; не-число (NaN/Infinity от кривых часов) → null: лучше честное
 * «не знаем», чем правдоподобный мусор в калибровке. */
export function clampSignal(value: number, max: number): number | null {
  if (!Number.isFinite(value)) return null;
  return Math.min(Math.max(Math.round(value), 0), max);
}

/** uuid v4 на каждый свайп — серверный дедуп ретраев. Не секрет → Math.random достаточно
 * (тот же приём и обоснование, что у id событий телеметрии D-60). 36 символов — внутри 8..64. */
export function newInteractionId(): string {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

/**
 * Часы видимости верхней карточки (§4.2 acceptance). Копят время ТОЛЬКО пока не на паузе;
 * паузу обязаны дёргать вызывающие на: фоне приложения (AppState !== 'active'), уходе ленты
 * с экрана (таб-переключение — лента смонтирована всегда), оверлее поверх колоды (tg-нудж,
 * полноэкранные хосты). Без пауз «зависла на 40 минут» — мусорный сигнал №1 по частоте.
 *
 * `now` инжектится ради тестов; в бою — Date.now.
 */
export class DwellClock {
  private acc = 0;
  private runningSince: number | null;

  constructor(
    paused = false,
    private readonly now: () => number = Date.now,
  ) {
    this.runningSince = paused ? null : this.now();
  }

  /** Идемпотентна: повторная пауза/возобновление не двоят и не теряют время. */
  setPaused(paused: boolean): void {
    if (paused && this.runningSince != null) {
      // Скачок часов назад (NTP-коррекция) не должен дать отрицательный кусок.
      this.acc += Math.max(this.now() - this.runningSince, 0);
      this.runningSince = null;
    } else if (!paused && this.runningSince == null) {
      this.runningSince = this.now();
    }
  }

  /** Накопленные миллисекунды видимости, уже клэмпнутые границей контракта. */
  elapsedMs(): number {
    const live = this.runningSince != null ? Math.max(this.now() - this.runningSince, 0) : 0;
    return clampSignal(this.acc + live, DWELL_MS_MAX) ?? 0;
  }
}

/**
 * Сколько второй экран карточки (описание) должен пробыть открытым, чтобы решение ушло с
 * `info_opened: true` (волна C, условие BA-гейта: случайный тап по инфо-полосе не должен
 * читаться как «открыла описание»). В Даром второй экран въезжает внутри карточки, и 400 мс
 * видимого времени хватает прочитать заголовок. В Shop «описание» это экран товара: пуш и
 * возврат сами по себе занимают около 700 мс, поэтому порог там выше.
 */
export const INFO_OPENED_MIN_MS = 400;
export const SHOP_INFO_OPENED_MIN_MS = 1_000;

/** Что карточка накопила к моменту решения (волна C, «внимание в награде»). */
export interface CardAttentionSnapshot {
  dwellMs: number;
  photoViews: number;
  zoomed: boolean;
  infoOpened: boolean;
}

/**
 * Внимание к верхней карточке колоды: dwell-часы с паузами §4.2, реальные смены кадра, факт
 * зума и открытие второго экрана (описания). Одна запись на карточку; дека сверяет `id` перед
 * решением, чтобы гонка ремоунта не приклеила чужие часы.
 *
 * Время открытого описания копится своими часами. `infoFollowsPause` решает, останавливает ли
 * их пауза деки: в Даром описание живёт внутри карточки, и фон приложения или шторка поверх
 * колоды его прячут. В Shop описание это отдельный экран товара, а сам уход на него и ставит
 * деку на паузу, так что там часы описания от паузы не зависят.
 */
export class CardAttention {
  private readonly dwell: DwellClock;
  private readonly info: DwellClock;
  private photos = 0;
  private zoom = false;
  private infoOpen = false;
  private deckPaused: boolean;
  private readonly infoFollowsPause: boolean;
  private readonly infoMinMs: number;

  constructor(
    readonly id: number,
    paused: boolean,
    opts: { infoFollowsPause?: boolean; infoMinMs?: number } = {},
    now: () => number = Date.now,
  ) {
    this.deckPaused = paused;
    this.infoFollowsPause = opts.infoFollowsPause ?? true;
    this.infoMinMs = opts.infoMinMs ?? INFO_OPENED_MIN_MS;
    this.dwell = new DwellClock(paused, now);
    this.info = new DwellClock(true, now);
  }

  setPaused(paused: boolean): void {
    this.deckPaused = paused;
    this.dwell.setPaused(paused);
    this.syncInfo();
  }

  /** Реальная смена кадра (упор в край не считается: его отсекает вызывающий). */
  notePhoto(): void {
    this.photos += 1;
  }

  noteZoom(): void {
    this.zoom = true;
  }

  /** Второй экран открылся / закрылся. Повторы идемпотентны. */
  setInfoOpen(open: boolean): void {
    this.infoOpen = open;
    this.syncInfo();
  }

  snapshot(): CardAttentionSnapshot {
    return {
      dwellMs: this.dwell.elapsedMs(),
      photoViews: this.photos,
      zoomed: this.zoom,
      infoOpened: this.info.elapsedMs() >= this.infoMinMs,
    };
  }

  private syncInfo(): void {
    this.info.setPaused(!this.infoOpen || (this.infoFollowsPause && this.deckPaused));
  }
}

/**
 * Пауза dwell-часов верхней карточки деки Даром (I1, план ленты 25.09).
 *
 * Корешок «Хочу забрать» в паузы НЕ входит. Он въезжает после правого свайпа и ложится на
 * инфо-полосу СЛЕДУЮЩЕЙ карточки, но её фото остаётся на экране, и человек по нему решает: кто
 * смахнул влево, пока висел корешок, видел карточку, а часы при паузе писали ему «0 мс». Итог —
 * ложный быстрый скип коррелированно с правым свайпом перед ним. tg-нудж другое дело: он
 * закрывает карточку целиком, её не видно.
 */
export function deckDwellPaused(opts: {
  /** Фон приложения, лента не в фокусе, полноэкранный хост или шторка поверх колоды. */
  external: boolean;
  /** Карточка «подключи бота» лежит поверх колоды. */
  tgNudge: boolean;
}): boolean {
  return opts.external || opts.tgNudge;
}

/**
 * §12.1 (обязательное условие приёмки): позиция карточки = индекс ВНУТРИ СВОЕЙ страницы
 * GET /feed, зафиксированный картой itemId → index В МОМЕНТ фетча. Модульная арифметика по
 * курсору запрещена спекой прямо: страницы неоднородны (ε-подмес, короткий хвост).
 * Карта живёт в FeedScreen и сбрасывается вместе с лентой (смена фильтра/города/bump).
 */
export function recordPagePositions(map: Map<number, number>, page: { id: number }[]): void {
  page.forEach((item, index) => {
    // Дубль id между страницами (рефетч-гонка) — оставляем ПЕРВУЮ позицию: она была на экране.
    if (!map.has(item.id)) map.set(item.id, index);
  });
}

// ── session_seq: сквозной номер карточки в сессии (§12.1, бакеты усталости) ──────────────────
// Граница сессии — эпизод D-60 (per-foreground): счётчик сбрасывает telemetry.installTelemetry
// в том же AppState-обработчике, где сбрасываются счётчики свайпов эпизода. Своих границ не
// изобретаем — бакеты усталости обязаны совпадать с сессиями, которыми меряется всё остальное.

let sessionSeq = 0;

/** Номер очередной показанной карточки (1, 2, 3…) — зовётся на свайпе. После потолка SMALLINT
 * честно упирается в него (сессия из 32k карточек — уже не про усталость, а про скрипт). */
export function nextFeedSessionSeq(): number {
  sessionSeq = Math.min(sessionSeq + 1, SESSION_SEQ_MAX);
  return sessionSeq;
}

/** Сброс на границе эпизода D-60 (уход в фон → новый foreground). Зовёт telemetry. */
export function resetFeedSessionSeq(): void {
  sessionSeq = 0;
}

/**
 * Довесок свайпа Даром (§4.1 + §12.1 + волна C). Шлётся всегда: при выключенном серверном сборе
 * сервер его молча игнорирует. `collected: null` — запись карточки потерялась (гонка ремоунта):
 * тогда все поля внимания честное «не знаем», а не правдоподобный ноль.
 */
export function freeSwipeSignals(input: {
  interactionId: string;
  collected: CardAttentionSnapshot | null;
  /** Индекс внутри своей страницы `/feed` на момент фетча (§12.1), если известен. */
  position: number | undefined;
  sessionSeq: number;
}): SwipeSignals {
  const { collected } = input;
  return {
    interaction_id: input.interactionId,
    dwell_ms: collected ? clampSignal(collected.dwellMs, DWELL_MS_MAX) : null,
    photo_views: collected ? clampSignal(collected.photoViews, PHOTO_VIEWS_MAX) : null,
    zoomed: collected ? collected.zoomed : null,
    info_opened: collected ? collected.infoOpened : null,
    position: clampSignal(input.position ?? NaN, POSITION_MAX),
    session_seq: clampSignal(input.sessionSeq, SESSION_SEQ_MAX),
  };
}
