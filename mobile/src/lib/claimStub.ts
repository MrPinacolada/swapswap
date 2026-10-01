/**
 * «Корешок» (ClaimStub): чистая логика поверхности «Хочу забрать» после свайпа вправо.
 * Спека: docs/architecture/claim-prompt-spec.md (D-133; состояния, логика показа, копирайт).
 *
 * Файл сознательно БЕЗ react-native: jest проекта гоняет только чистый TS (см. jest.config.js),
 * а тут лежит ровно то, что обязано быть под тестом, — переходы состояний, таймеры, счёт
 * свободных баллов, разбор ошибок сервера и таблица копии (с замком на запрещённые слова).
 * Реанимация, тапы и запросы живут у вызывающих: `components/feed/ClaimStub` рисует,
 * `screens/feed/FeedScreen` владеет состоянием и ходит в сеть.
 *
 * Что такое корешок по смыслу: карточка улетела вправо и оставила после себя бумажный талон с
 * её же фото. Он живёт несколько секунд, гаснет сам или уходит со следующим свайпом; по тапу
 * «Хочу забрать» выпрямляется и превращается в «Заявка отправлена · Отменить». Заявка делается в
 * два шага вместо четырёх (лента → избранное → шторка → кнопка), не покидая скан-режима.
 *
 * Компактного вида НЕТ (owner 2026-09-03): полоса в 52 pt не закрывает инфо-блок следующей
 * карточки целиком и всегда режет либо её название, либо чипы. Вместо деградации — подавление:
 * после трёх явных отказов за сессию (крестик / «Оставить» / таймаут) корешок перестаёт
 * появляться до холодного старта (`isClaimSuppressed`).
 */
import { pointsLabel } from './format';
import { sizeChipLabel } from './itemText';

// ── Состояние ─────────────────────────────────────────────────────────────────────────────────

export type ClaimPhase =
  | 'idle'
  /** 4.1 / 4.2 / 4.3: предложение. Нехватка баллов по стору лежит в `insufficient`. */
  | 'offer'
  /** 4.4: запрос в полёте. */
  | 'sending'
  /** 4.5: заявка отправлена, «Отменить» на месте. */
  | 'sent'
  /** 409 already_requested с `details.mine`: заявка на эту вещь уже МОЯ (с другого устройства /
   * из избранного). Показываем как «отправлена», но без «Отменить» — id сделки неизвестен. */
  | 'already_sent'
  /** «Отменить» нажато, withdraw (+ повторный favorite) в полёте. */
  | 'cancelling'
  /** 4.6: отменено. */
  | 'cancelled'
  /** 409 на отмене: хозяйка успела принять, заявка стала сделкой. Серверный текст, уходим. */
  | 'accepted'
  /** 4.7: 409 item_not_available / already_requested (чужая). */
  | 'taken'
  /** 4.7-бис: 409 owner_unavailable, серверный текст второй строкой. */
  | 'owner_gone'
  /** 4.3 постфактум: 422 insufficient_points (гонка, стор устарел). */
  | 'insufficient'
  /** 4.8: profile_name_required. */
  | 'name_required'
  /** 4.9: сеть / 5xx / 429. */
  | 'error';

/** Снимок вещи для корешка. Фото — то же, что на карточке (photos[0], уже в кэше). */
export interface ClaimItem {
  id: number;
  title: string;
  size: string | null;
  price: number;
  photo: string | null;
  blurhash: string | null;
}

/** Нехватка баллов: сколько надо, сколько свободно, сколько занято другими заявками (D-97). */
export interface Insufficiency {
  needed: number;
  free: number;
  committed: number;
}

/**
 * Почему корешок ушёл. Влияет на длительность ухода (свайп — короче, чтобы не спорить с
 * полётом карточки), на счётчик подавления (считаются только явные отказы — см.
 * `claimDismissalCounts`) и уходит в телеметрию полем `reason` события `dismissed`.
 * - `timeout` — таймер жизни вышел (считается: провисел весь срок без тапа);
 * - `keep` — «Оставить в избранном» / «Позже» (считается);
 * - `close` — крестик в углу (owner 2026-09-03: «если захотят закрывать»; считается). На
 *   предложении равен `keep`; после отправки только прячет корешок, заявку НЕ отзывает (её и
 *   так можно отменить из «Сделок»);
 * - `swipe` — следующий левый свайп (не считается: это листание). Правый свайп корешок не
 *   закрывает, а заменяет содержимое (`replaced`, тоже не считается);
 * - `nav` — ушли по ссылке корешка («Отдать вещь», «В профиль»; не считается);
 * - `reset` — сброс колоды / нудж бота поверх (не считается).
 */
export type ClaimDismissReason = 'timeout' | 'keep' | 'swipe' | 'close' | 'nav' | 'reset';

export interface ClaimIdle {
  phase: 'idle';
  reason: ClaimDismissReason | null;
}

export interface ClaimLive {
  phase: Exclude<ClaimPhase, 'idle'>;
  item: ClaimItem;
  /** 4.2: первая заявка в жизни — строка про хозяйку и 12 часов (D-174), таймер 8 с. */
  first: boolean;
  /** Свободный остаток по стору (`available − committed`); null = стор ещё не знает. */
  free: number | null;
  committed: number;
  /** Нехватка: в `offer` — по стору, в `insufficient` — по ответу сервера (или по стору). */
  insufficient: Insufficiency | null;
  dealId: number | null;
  /** Серверный текст (owner_gone / accepted) или копия ошибки (error). */
  message: string | null;
  /** 4.6: повторный favorite после withdraw удался — «вещь в избранном» правда. */
  refavorited: boolean;
  /** Момент показа (для `shown_ms` в телеметрии). */
  shownAt: number;
}

export type ClaimState = ClaimIdle | ClaimLive;

export const CLAIM_IDLE: ClaimIdle = { phase: 'idle', reason: null };

/** Снимок карточки ленты для корешка: первое фото (оно прогрето и было на карточке). */
export function toClaimItem(feed: {
  id: number;
  title: string;
  size: string | null;
  price_points: number;
  photos: string[];
  photo_blurhashes?: (string | null)[] | null;
}): ClaimItem {
  return {
    id: feed.id,
    title: feed.title,
    size: feed.size,
    price: feed.price_points,
    photo: feed.photos[0] ?? null,
    blurhash: feed.photo_blurhashes?.[0] ?? null,
  };
}

// ── Таймеры (§2 «Движение», §4, §5) ──────────────────────────────────────────────────────────

export const CLAIM_MS = {
  /** 4.1 / 4.3 обычное предложение. */
  offer: 6000,
  /** 4.2 первая заявка: на строку больше — на две секунды дольше. */
  first: 8000,
  /** 4.5 «Заявка отправлена · Отменить». План звал 5 с; owner 2026-09-03 посмотрел вживую:
   * висит слишком долго, решение уже принято, а корешок закрывает следующую карточку. 3 с
   * хватает прочитать заголовок и, если что, успеть на «Отменить» (после ухода заявка всё
   * ещё отменяется из «Сделок»). */
  sent: 3000,
  /** 4.6 «Заявка отменена». */
  cancelled: 2500,
  /** 4.7 «Уже забрали» и родня (owner_gone, accepted). */
  taken: 3000,
  /** 4.9 «Не отправилось»: время прочитать и нажать «Повторить». */
  error: 8000,
  /** Со скринридером любой таймер продлевается: озвучка + навигация по кнопкам дольше. */
  screenReader: 15000,
  /** Полёт карточки (SwipeDeck FLING_MS 230) + пауза 120: раньше корешок спорит с полётом. */
  flingSettle: 230 + 120,
  /** Ack сервера позже — показ пропускаем: человек уже в другом месте колоды. */
  ackMax: 4000,
  /** Вход: translateX +40 → 0, opacity 0 → 1, rotate −4° → −1.5°. `dur.d2`. */
  enter: 320,
  /** Выпрямление после тапа. `dur.d2`. */
  straighten: 320,
  /** Уход по таймеру / «Оставить». `dur.d1`. */
  exit: 180,
  /** Уход по следующему свайпу — короче, чтобы не спорить с полётом. */
  exitSwipe: 120,
  /** Кроссфейд содержимого на месте (замена вещи, смена CTA-ряда). */
  crossfade: 180,
} as const;

/**
 * Сколько корешку жить в этом состоянии. `null` — таймера нет: запрос в полёте (4.4) и «Сначала
 * имя» (4.8, до следующего свайпа) не гаснут сами.
 */
export function claimLifetimeMs(state: ClaimLive, screenReader = false): number | null {
  switch (state.phase) {
    case 'sending':
    case 'cancelling':
    case 'name_required':
      return null;
    default:
      break;
  }
  if (screenReader) return CLAIM_MS.screenReader;
  switch (state.phase) {
    case 'offer':
      return state.first ? CLAIM_MS.first : CLAIM_MS.offer;
    case 'insufficient':
      return CLAIM_MS.offer;
    case 'sent':
    case 'already_sent':
      return CLAIM_MS.sent;
    case 'cancelled':
      return CLAIM_MS.cancelled;
    case 'accepted':
    case 'taken':
    case 'owner_gone':
      return CLAIM_MS.taken;
    case 'error':
      return CLAIM_MS.error;
  }
}

/**
 * Длительность ухода по причине: по свайпу короче, чтобы не спорить с полётом карточки;
 * всё остальное (таймер, «Оставить», крестик, навигация, сброс) — обычные `dur.d1`.
 * `null` — причины нет (уход без состояния), берём обычную.
 */
export function claimExitMs(reason: ClaimDismissReason | null): number {
  return reason === 'swipe' ? CLAIM_MS.exitSwipe : CLAIM_MS.exit;
}

/**
 * §5 «Триггер»: показ откладывается до `max(ack, конец полёта + 120 мс)`. Возвращает, сколько
 * ещё ждать после ack'а, или `null`, если ack пришёл слишком поздно (> 4 с) и показывать нечего.
 */
export function claimShowDelayMs(swipeAt: number, ackAt: number): number | null {
  if (ackAt - swipeAt > CLAIM_MS.ackMax) return null;
  return Math.max(0, swipeAt + CLAIM_MS.flingSettle - ackAt);
}

// ── Баллы ─────────────────────────────────────────────────────────────────────────────────────

/**
 * Свободный остаток: `available − committed` (D-97: цены живых REQUESTED-заявок резервируются
 * гардом, холда у них нет). `null`, пока стор не загружен: число не выдумываем (§4.1).
 * Клэмп в ноль — как на сервере: «у тебя −4 свободно» читалось бы как баг.
 */
export function freePoints(available: number | null, committed: number): number | null {
  if (available == null) return null;
  return Math.max(available - committed, 0);
}

/**
 * Хватает ли на вещь. Неизвестный остаток = «не мешаем»: сервер остаётся истиной, и 422 в
 * ответ переведёт корешок в то же состояние нехватки с числами из ответа (§4.3).
 */
export function canAfford(price: number, free: number | null): boolean {
  return free == null || free >= price;
}

// ── Подавление после закрытий без заявки ─────────────────────────────────────────────────────

/**
 * После стольких ЯВНЫХ отказов за сессию корешок перестаёт появляться (owner 2026-09-03,
 * вместо компактного вида). До холодного старта: модульная переменная, как `geoPrePromptShown`.
 *
 * Что считается отказом — см. `claimDismissalCounts`: крестик, «Оставить в избранном» и полный
 * таймаут (провисел весь срок без тапа). Уход по свайпу влево, подмена содержимого следующим
 * правым свайпом, навигация и сброс колоды НЕ считаются: это листание, а не отказ. Иначе три
 * сохранённые подряд вещи выключали бы корешок на всю сессию — ровно у тех, ради кого он сделан.
 */
export const CLAIM_SUPPRESS_AFTER = 3;

let dismissedWithoutClaim = 0;

/** Явный отказ от предложения (крестик / «Оставить» / таймаут). */
export function noteClaimDismissed(): void {
  dismissedWithoutClaim += 1;
}

/** Успешная заявка сбрасывает счётчик. */
export function noteClaimSucceeded(): void {
  dismissedWithoutClaim = 0;
}

/** Корешок больше не показываем в этой сессии. */
export function isClaimSuppressed(): boolean {
  return dismissedWithoutClaim >= CLAIM_SUPPRESS_AFTER;
}

/** Для тестов и границ сессии. */
export function resetClaimSession(): void {
  dismissedWithoutClaim = 0;
}

/**
 * Считать ли это закрытие «проигнорированным предложением». Считается только живое предложение,
 * на которое человек МОГ ответить: без баллов ответить нечем, а после тапа (sent/taken/error)
 * решение уже было. Иначе трое подряд «уже забрали» подавили бы корешок у того, кто как раз
 * хочет забирать.
 */
export function claimIgnored(state: ClaimState): boolean {
  return state.phase === 'offer' && state.insufficient == null;
}

/** Причины, которые считаются явным отказом от предложения. */
const EXPLICIT_DISMISSALS: ReadonlySet<ClaimDismissReason> = new Set(['close', 'keep', 'timeout']);

/**
 * Идёт ли это закрытие в счётчик подавления. Только явный отказ (крестик, «Оставить», полный
 * таймаут) и только от живого предложения, на которое было чем ответить (`claimIgnored`).
 * `swipe` (ушла листать дальше), замена следующим правым свайпом, `nav` (ушла по ссылке
 * корешка) и `reset` (сменила фильтр/город, поверх лёг нудж) — не отказ, не считаем.
 */
export function claimDismissalCounts(state: ClaimState, reason: ClaimDismissReason): boolean {
  return EXPLICIT_DISMISSALS.has(reason) && claimIgnored(state);
}

// ── Ошибки сервера → состояние (§4.3, 4.7, 4.8, 4.9) ─────────────────────────────────────────

/** Форма `ApiClientError` без импорта клиента: модулю хватает конверта и `details`. */
export interface ApiErrorLike {
  status: number;
  code: string;
  message: string;
  /** Необязательный структурный довесок конверта (новый бэк). Старый бэк поля не шлёт. */
  details?: Record<string, unknown> | null;
}

export function isApiErrorLike(e: unknown): e is ApiErrorLike {
  return (
    typeof e === 'object' &&
    e !== null &&
    typeof (e as ApiErrorLike).status === 'number' &&
    typeof (e as ApiErrorLike).code === 'string'
  );
}

export type ClaimFailure =
  | { phase: 'taken' }
  | { phase: 'already_sent' }
  | { phase: 'owner_gone'; message: string }
  | { phase: 'insufficient'; numbers: Insufficiency | null }
  | { phase: 'name_required' }
  | { phase: 'error'; message: string };

/** Целое неотрицательное число из `details[key]`; всё остальное — «не сказали». */
function detailNumber(details: ApiErrorLike['details'], key: string): number | null {
  const v = details?.[key];
  return typeof v === 'number' && Number.isInteger(v) && v >= 0 ? v : null;
}

/**
 * 422 insufficient_points с новым бэком: `details: {need, free, committed}`. Нужны хотя бы
 * `need` и `free`; `committed` без значения = 0. Мусор в поле — как будто поля нет.
 */
export function insufficientFromDetails(details: ApiErrorLike['details']): Insufficiency | null {
  const needed = detailNumber(details, 'need');
  const free = detailNumber(details, 'free');
  if (needed == null || free == null) return null;
  return { needed, free, committed: detailNumber(details, 'committed') ?? 0 };
}

/**
 * Старый бэк: 422 insufficient_points приезжает БЕЗ структурных чисел: конверт `{error, message,
 * status_code}`, а «Нужно 12 баллов, у тебя 4 свободно (8 в других заявках).» — строка
 * (backend points_service.InsufficientPoints). Разбираем её best-effort; не разобралось —
 * вызывающий подставит числа из стора.
 */
export function parseInsufficientMessage(message: string): Insufficiency | null {
  const m = /Нужно (\d+) балл\S*, у тебя (\d+)(?: свободно \((\d+) в других заявках\))?/u.exec(
    message,
  );
  if (!m) return null;
  return { needed: Number(m[1]), free: Number(m[2]), committed: m[3] ? Number(m[3]) : 0 };
}

/**
 * Ошибка `POST /items/{id}/request` → состояние корешка. По КОДУ, не по статусу: у
 * `profile_name_required` на бэке 403 (api/items.py), а не 422, как в плане.
 *
 * `details` — новый бэк; без него (старый) всё разбирается как раньше: числа нехватки из
 * строки → из стора, `already_requested` — всегда «уже забрали». Потолка живых заявок нет
 * (owner 2026-09-03): замок — баллы через гард D-97, то есть тот же `insufficient_points`;
 * незнакомый 4xx-код (в том числе исторический `request_limit`) — обычное «Не отправилось»
 * с серверным текстом.
 */
export function mapClaimError(
  e: unknown,
  fallback: { price: number; free: number | null; committed: number },
): ClaimFailure {
  if (!isApiErrorLike(e)) return { phase: 'error', message: CLAIM_COPY.error_sub };
  switch (e.code) {
    case 'item_not_available':
      return { phase: 'taken' };
    case 'already_requested':
      // `mine: true` — это МОЯ живая заявка (второе устройство, избранное). Не «кто-то опередил».
      return e.details?.mine === true ? { phase: 'already_sent' } : { phase: 'taken' };
    case 'owner_unavailable':
      return { phase: 'owner_gone', message: e.message || CLAIM_COPY.owner_gone_fallback };
    case 'insufficient_points': {
      const numbers =
        insufficientFromDetails(e.details) ??
        parseInsufficientMessage(e.message) ??
        (fallback.free != null
          ? { needed: fallback.price, free: fallback.free, committed: fallback.committed }
          : null);
      return { phase: 'insufficient', numbers };
    }
    case 'profile_name_required':
      return { phase: 'name_required' };
    default:
      break;
  }
  if (e.status === 429) return { phase: 'error', message: CLAIM_COPY.error_429 };
  // Транспорт (status 0), 5xx и всё незнакомое — «не отправилось» нашей копией. Серверный
  // текст показываем только у 4xx с телом: там он по контракту русский и по делу.
  if (e.status >= 400 && e.status < 500 && e.message) {
    return { phase: 'error', message: e.message };
  }
  return { phase: 'error', message: CLAIM_COPY.error_sub };
}

/**
 * Ошибка `POST /deals/{id}/withdraw`. 409 `deal_not_requested` — хозяйка успела принять:
 * заявка стала сделкой, отзыв не работает (`late` = серверный текст). Остальное — транзиент,
 * возвращаемся в «отправлена» и тостим.
 */
export function mapWithdrawError(e: unknown): { late: string | null } {
  if (isApiErrorLike(e) && e.status === 409) {
    return { late: e.message || CLAIM_COPY.accepted_fallback };
  }
  return { late: null };
}

/** Событие телеметрии для исхода запроса (`client:claim_stub`). */
export function claimFailureEvent(f: ClaimFailure): ClaimTelemetryEvent {
  switch (f.phase) {
    case 'taken':
    case 'owner_gone':
      return 'taken';
    case 'already_sent':
      return 'already_sent';
    case 'insufficient':
      return 'insufficient';
    case 'name_required':
      return 'name_required';
    case 'error':
      return 'error';
  }
}

// ── Переходы ──────────────────────────────────────────────────────────────────────────────────

export type ClaimAction =
  | {
      type: 'offer';
      item: ClaimItem;
      first: boolean;
      free: number | null;
      committed: number;
      now: number;
    }
  | { type: 'tap' }
  | { type: 'sent'; dealId: number }
  | { type: 'failed'; outcome: ClaimFailure }
  | { type: 'cancel' }
  | { type: 'cancelled'; refavorited: boolean }
  | { type: 'cancel_failed'; late: string | null }
  | { type: 'dismiss'; reason: ClaimDismissReason };

/**
 * Редьюсер корешка. Действие не из того состояния — no-op (ответ сервера на заявку, которую
 * уже заменил следующий свайп, не должен воскрешать старый корешок).
 */
export function claimReduce(state: ClaimState, action: ClaimAction): ClaimState {
  switch (action.type) {
    case 'offer': {
      const short = canAfford(action.item.price, action.free)
        ? null
        : { needed: action.item.price, free: action.free ?? 0, committed: action.committed };
      return {
        phase: 'offer',
        item: action.item,
        first: action.first,
        free: action.free,
        committed: action.committed,
        insufficient: short,
        dealId: null,
        message: null,
        refavorited: false,
        shownAt: action.now,
      };
    }
    case 'tap':
      if (state.phase === 'error') return { ...state, phase: 'sending', message: null };
      if (state.phase !== 'offer' || state.insufficient != null) return state;
      return { ...state, phase: 'sending' };
    case 'sent':
      if (state.phase !== 'sending') return state;
      return { ...state, phase: 'sent', dealId: action.dealId };
    case 'failed': {
      if (state.phase !== 'sending') return state;
      const o = action.outcome;
      switch (o.phase) {
        case 'taken':
          return { ...state, phase: 'taken' };
        case 'already_sent':
          // Сделка есть, но её id мы не знаем → `cancel` отсюда no-op по построению.
          return { ...state, phase: 'already_sent', dealId: null };
        case 'owner_gone':
          return { ...state, phase: 'owner_gone', message: o.message };
        case 'insufficient':
          return { ...state, phase: 'insufficient', insufficient: o.numbers };
        case 'name_required':
          return { ...state, phase: 'name_required' };
        case 'error':
          return { ...state, phase: 'error', message: o.message };
      }
      return state;
    }
    case 'cancel':
      if (state.phase !== 'sent' || state.dealId == null) return state;
      return { ...state, phase: 'cancelling' };
    case 'cancelled':
      if (state.phase !== 'cancelling') return state;
      return { ...state, phase: 'cancelled', refavorited: action.refavorited };
    case 'cancel_failed':
      if (state.phase !== 'cancelling') return state;
      return action.late == null
        ? { ...state, phase: 'sent' }
        : { ...state, phase: 'accepted', message: action.late };
    case 'dismiss':
      if (state.phase === 'idle') return state;
      return { phase: 'idle', reason: action.reason };
  }
}

// ── Ряд действий: в строку или столбиком ─────────────────────────────────────────────────────

/**
 * Как разложить пару «главная кнопка + второе действие»: обе в один ряд или второе действие
 * второй строкой под кнопкой на всю ширину.
 *
 * Зачем. Главная кнопка ленты не имеет права резаться: на окне 360 dp (и на 390 при системном
 * шрифте ×1.3) «Хочу забрать» показывалось как «Хочу забр…» (owner 2026-09-03). Причина —
 * `flex: 1` у кнопки: basis 0, второе действие сначала брало свою полную ширину, кнопке
 * доставался остаток. Кнопка теперь держит естественную ширину и не сжимается.
 *
 * Почему НЕ укорачиваем второе действие. Первая версия правки уводила «Оставить в избранном» в
 * «Оставить», а потом и вовсе прятала его (крестик в углу делает то же самое). Владелец это
 * отклонил (2026-09-03): «Оставить» без продолжения не отвечает на вопрос «оставить где?», а
 * «Оставить в избранном» объясняет, где окажется вещь. Фраза остаётся полной ВСЕГДА, уступает
 * не текст, а раскладка: не влезли в ряд — второе действие переезжает под кнопку.
 *
 * Все ширины — внешние (ярлык + паддинги), в pt, по живому замеру `onLayout` в компоненте, то
 * есть с системным масштабом шрифта внутри. `row` — ширина ряда. Нули означают «ещё не
 * измерено» — тогда ряд: до замера компонент рисует ряд с `flexWrap` (см. `ActionRow`).
 *
 * `CLAIM_FIT_SLACK` — запас на округление Yoga к пиксельной сетке: замеренный ярлык и его же
 * ширина внутри ряда могут разойтись на ⅓ pt, и на самой границе ряд без запаса схлопывался бы
 * в две строки уже после того, как правило решило «влезает».
 */
export type ClaimActionsFit = 'row' | 'stack';

export const CLAIM_FIT_SLACK = 1;

export interface ClaimActionWidths {
  row: number;
  cta: number;
  gap: number;
  secondary: number;
}

export function claimActionsFit(w: ClaimActionWidths): ClaimActionsFit {
  if (w.row <= 0 || w.cta <= 0 || w.secondary <= 0) return 'row';
  return w.cta + w.gap + w.secondary + CLAIM_FIT_SLACK <= w.row ? 'row' : 'stack';
}

// ── Телеметрия ────────────────────────────────────────────────────────────────────────────────

/** В `CLIENT_EVENT_ALLOWLIST` бэка (services/analytics.py; замок —
 * backend/tests/test_claim_stub.py::test_claim_stub_event_is_accepted).
 * Поля: `{event, first, shown_ms}`; у `dismissed` ещё `reason` (`ClaimDismissReason`) — чтобы
 * отличать «сама погасла» от «закрыли крестиком». Поля `mode` больше нет: вид один. */
export const CLAIM_TELEMETRY = 'client:claim_stub';

export type ClaimTelemetryEvent =
  | 'shown'
  | 'claimed'
  | 'dismissed'
  | 'replaced'
  | 'taken'
  | 'already_sent'
  | 'insufficient'
  | 'name_required'
  | 'error'
  | 'cancelled';

// ── Копирайт (§7) ─────────────────────────────────────────────────────────────────────────────
// Персона: «ты», женский род, «хозяйка». Без «сосед», «рядом», «в твоём районе», «матч»,
// без длинного тире. Замок — в claimStub.test.ts.

export const CLAIM_COPY = {
  lead: 'Только что сохранила',
  cta: 'Хочу забрать',
  /** Всегда целиком: «Оставить» без продолжения не отвечает, где вещь окажется (owner
   * 2026-09-03). Не влезает рядом с кнопкой — переезжает под неё (`claimActionsFit`). */
  secondary: 'Оставить в избранном',
  first_line: 'Хозяйка увидит твой профиль. На ответ у неё 12 часов.',
  insufficient_link: 'Отдать вещь →',
  sending_a11y: 'Отправляем заявку',
  sent_title: 'Заявка отправлена',
  sent_sub: 'Ждём ответа хозяйки',
  sent_action: 'Отменить',
  /** 409 already_requested + `details.mine`: заявка уже стоит (второе устройство / избранное). */
  already_sent_title: 'Заявка уже отправлена',
  cancelled_title: 'Заявка отменена',
  cancelled_sub: 'Баллы при тебе, вещь в избранном',
  cancelled_sub_feed: 'Баллы при тебе, вещь снова в ленте',
  accepted_title: 'Хозяйка уже приняла',
  accepted_fallback: 'Заявка стала сделкой, смотри в сделках.',
  taken_title: 'Уже забрали',
  taken_sub: 'Кто-то попросил её чуть раньше. Бывает.',
  owner_gone_title: 'Забрать не выйдет',
  owner_gone_fallback: 'Хозяйка вещи больше не в приложении.',
  name_title: 'Сначала имя',
  name_sub: 'Хозяйка должна знать, кому отдаёт.',
  name_cta: 'В профиль',
  name_secondary: 'Позже',
  error_title: 'Не отправилось',
  error_sub: 'Проверь связь и попробуй ещё раз.',
  error_429: 'Слишком быстро. Секунду.',
  error_cta: 'Повторить',
  /** a11y-имя крестика в углу (во всех состояниях, кроме запроса в полёте). */
  close: 'Скрыть',
  /** Тост, когда ответ пришёл на заявку, которую корешок уже не показывает. */
  toast_sent: 'Заявка отправлена.',
  toast_cancelled: 'Заявка отменена.',
  toast_cancel_failed: 'Не получилось. Попробуй ещё раз.',
  /** a11y: свободный остаток неизвестен. */
  a11y_cta_hint: 'Кнопка «Хочу забрать» отправит заявку хозяйке.',
} as const;

/** «Куртка Zara · р. 44» — размер тем же хелпером, что на карточке (B-80). */
export function claimTitle(item: Pick<ClaimItem, 'title' | 'size'>): string {
  const size = sizeChipLabel(item.size);
  return size ? `${item.title} · ${size}` : item.title;
}

/** Слово к числу: «12 баллов» → «баллов». Число компонент набирает отдельно (Unbounded). */
export function pointsWord(n: number): string {
  return pointsLabel(n).split(' ')[1] ?? 'баллов';
}

/** Хвост «· у тебя 15»; пустой, если остаток неизвестен (число не выдумываем). */
export function claimFreeTail(free: number | null): string {
  return free == null ? '' : ` · у тебя ${free}`;
}

/** «нужно 12 · свободно 4» + « · 8 в заявках», если что-то занято. */
export function claimInsufficientLine(n: Insufficiency): string {
  const base = `нужно ${n.needed} · свободно ${n.free}`;
  return n.committed > 0 ? `${base} · ${n.committed} в заявках` : base;
}

/** Озвучка появления (§5 A11y). */
export function claimA11yShown(item: ClaimItem, free: number | null): string {
  const points = pointsLabel(item.price);
  const tail = free == null ? '' : `, у тебя ${free}`;
  return `Сохранила «${item.title}». ${points}${tail}. ${CLAIM_COPY.a11y_cta_hint}`;
}

/** Все строки, которые может увидеть человек, — для замка на запрещённые слова. */
export function claimAllCopy(): string[] {
  const sample: ClaimItem = {
    id: 1,
    title: 'Куртка',
    size: 'APPAREL_44',
    price: 12,
    photo: null,
    blurhash: null,
  };
  return [
    ...Object.values(CLAIM_COPY),
    claimTitle(sample),
    `12 ${pointsWord(12)}${claimFreeTail(15)}`,
    claimInsufficientLine({ needed: 12, free: 4, committed: 8 }),
    claimInsufficientLine({ needed: 12, free: 4, committed: 0 }),
    claimA11yShown(sample, 15),
    claimA11yShown(sample, null),
  ];
}
