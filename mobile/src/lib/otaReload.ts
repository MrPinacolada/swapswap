/**
 * Жёсткое OTA-обновление (владелец 12.10, спека docs/research/analytics-v2-2026-10-12 §8):
 * если сервер обновлений отдаёт новый бандл, на следующем ОТКРЫТИИ приложения человек видит экран
 * «Обновляем приложение…», бандл качается и приложение перезапускается.
 *
 * Открытие — это холодный старт или возвращение из фона после долгого отсутствия. Посреди
 * использования приложение не перезапускается никогда: короткий выход в мессенджер и обратно не
 * открытие, там обновление тихо качается и ждёт следующего открытия.
 *
 * ПОЧЕМУ ЭТО ЧИСТЫЕ ФУНКЦИИ, А НЕ УСЛОВИЯ В ЭФФЕКТЕ. Перезагрузка убивает рантайм: всё, что живёт
 * в памяти и не доехало до сервера, исчезает без единой ошибки на экране (результат примерки,
 * недописанное сообщение, наполовину заполненная форма отдачи). Условия собраны в одном месте и
 * заперты тестами; компонент-хост jest не рендерит вовсе (см. `jest.config.js`).
 */

/**
 * Сколько человек должен отсутствовать, чтобы возвращение считалось ОТКРЫТИЕМ (UX-гейт 12.10).
 * Минутный выход за кодом из СМС или картой — не открытие: экран обновления там читался бы как
 * сбой посреди дела.
 */
export const OTA_OPEN_AWAY_MS = 5 * 60_000;

/** Потолок ожидания на холодном старте: дольше пускаем на старом коде (UX-гейт 12.10). */
export const OTA_COLD_LIMIT_MS = 8_000;
/** Потолок ожидания при возвращении из фона: человек уже видел приложение, ждать ему тяжелее. */
export const OTA_WARM_LIMIT_MS = 5_000;

/**
 * Сколько ждём ответа «есть ли обновление», прежде чем отпустить человека в приложение. Ответ,
 * пришедший позже, экран уже не поднимает: человек к этому моменту листает, и перезапуск был бы
 * ровно тем «перезагрузилось само посреди действия», от которого защищаемся. Скачанное тогда
 * применится при следующем открытии.
 */
export const OTA_DECIDE_MS = 2_500;

/** Полоска прогресса не появляется, если всё уложилось в это время: иначе она бы мигала. */
export const OTA_BAR_DELAY_MS = 600;

/** Две неудачи подряд на одном бандле, потом пауза: иначе плохая сеть даёт цикл «экран, сбой».
 *  Неудача — и отказ, и ТАЙМАУТ скачивания (tester №5, 12.10): на медленной сети именно таймаут
 *  и повторяется, и без счёта каждый холодный старт стоил бы до `OTA_COLD_LIMIT_MS` экрана. */
export const OTA_FAIL_LIMIT = 2;
export const OTA_FAIL_PAUSE_MS = 24 * 60 * 60 * 1000;

/** AsyncStorage: счётчик неудач по бандлу и отметка «перезапуск ушёл» для телеметрии. */
export const OTA_FAIL_KEY = 'ota:fail';
export const OTA_APPLIED_KEY = 'ota:applied';

/** Держим поле на экране ПОСЛЕ проявления и до `reloadAsync`, когда качать уже нечего. */
export const OTA_HOLD_MS = 520;
/** Reduced motion: проявления нет, поэтому всё время отдаём чтению. */
export const OTA_HOLD_REDUCED_MS = 700;
/**
 * Сторож. ГЛАВНЫЙ предохранитель, а не подстраховка: при УСПЕХЕ `reloadAsync()` не резолвится
 * никогда (рантайм умирает вместе с промисом), поэтому ждать промис как единственную стратегию
 * нельзя — отказ без исключения выглядел бы как вечный оверлей поверх живого приложения.
 */
export const OTA_WATCHDOG_MS = 3_000;

/**
 * Единственная строка на экране (UX-гейт 12.10: без «подождите», это звучит как приказ). Под
 * замком теста: ту же строку объявляет скринридеру `announceForAccessibility`.
 */
export const OTA_OVERLAY_TEXT = 'Обновляем приложение. Это займёт несколько секунд';

/**
 * Фоновая проверка на КОРОТКИХ возвращениях (меньше `OTA_OPEN_AWAY_MS`): ничего не показывает,
 * только качает, чтобы к следующему открытию бандл уже лежал. Порог и интервал — чтобы десятки
 * переключений за день не превратились в десятки запросов.
 */
export const OTA_MIN_AWAY_MS = 60_000;
export const OTA_CHECK_INTERVAL_MS = 30 * 60 * 1000;

export type OtaOpenKind = 'cold' | 'warm';

export interface OtaCheckGate {
  /** Обновление уже скачано и ждёт применения — искать нечего. */
  readonly updatePending: boolean;
  /** Сколько человек отсутствовал. */
  readonly awayMs: number;
  /** С прошлой проверки, `null` — ещё ни разу не спрашивали в этой сессии. */
  readonly msSinceLastCheck: number | null;
}

/**
 * Тихая фоновая проверка на коротком возвращении. Отдельно от `shouldForceUpdate` СОЗНАТЕЛЬНО: у
 * неё нет причин смотреть на занятость — она ничего не показывает и ничего не прерывает.
 */
export function shouldCheckForOtaUpdate(g: OtaCheckGate): boolean {
  if (g.updatePending) return false;
  if (g.awayMs < OTA_MIN_AWAY_MS) return false;
  if (g.msSinceLastCheck != null && g.msSinceLastCheck < OTA_CHECK_INTERVAL_MS) return false;
  return true;
}

/** Возвращение из фона — открытие или «отвлёкся». Холодный старт открытие всегда. */
export function isOpening(kind: OtaOpenKind, awayMs: number): boolean {
  return kind === 'cold' || awayMs >= OTA_OPEN_AWAY_MS;
}

export interface OtaForceGate {
  kind: OtaOpenKind;
  /** Сколько приложение пробыло в фоне перед этим возвращением; на холодном старте не важно. */
  awayMs: number;
  /** Занято: чужой полноэкранный экран, примерка, черновик, форма, летящий аплоад
   *  (`store/fullScreen.ts` → `reloadBusy`). */
  busy: boolean;
  /** Сфокусировано текстовое поле: человек на середине ввода. */
  textFieldFocused: boolean;
  /** В этом запуске экран уже поднимался. Второй раз не пробуем даже после отказа. */
  attempted: boolean;
  /** Этот бандл уже дважды подряд не встал — пауза на сутки (`otaPaused`). */
  paused: boolean;
}

/** Поднимать ли экран обновления прямо сейчас. Чего здесь больше НЕТ: потолка «раз в 6 часов». */
export function shouldForceUpdate(g: OtaForceGate): boolean {
  if (g.attempted || g.paused) return false;
  if (!isOpening(g.kind, g.awayMs)) return false;
  return !g.busy && !g.textFieldFocused;
}

/** Память о неудачах: какой бандл, сколько раз подряд, когда последняя. */
export interface OtaFail {
  updateId: string;
  count: number;
  at: number;
}

/** На паузе ли этот бандл: две неудачи подряд и сутки ещё не прошли. Неизвестный id — не пауза. */
export function otaPaused(fail: OtaFail | null, updateId: string | null, now: number): boolean {
  if (fail == null || updateId == null || fail.updateId !== updateId) return false;
  return fail.count >= OTA_FAIL_LIMIT && now - fail.at < OTA_FAIL_PAUSE_MS;
}

/** Следующее состояние памяти после неудачи: тот же бандл копит счётчик, новый начинает с одной. */
export function nextOtaFail(fail: OtaFail | null, updateId: string, now: number): OtaFail {
  const count = fail != null && fail.updateId === updateId ? fail.count + 1 : 1;
  return { updateId, count, at: now };
}

/** Разбор сохранённой памяти: мусор и чужой формат — как будто неудач не было. */
export function parseOtaFail(raw: string | null): OtaFail | null {
  if (raw == null) return null;
  try {
    const v = JSON.parse(raw) as Partial<OtaFail>;
    if (typeof v.updateId !== 'string' || typeof v.count !== 'number' || typeof v.at !== 'number') {
      return null;
    }
    return { updateId: v.updateId, count: v.count, at: v.at };
  } catch {
    return null;
  }
}

/** Исход ожидания бандла, который уже качает нативный модуль (`waitPending` в хосте). */
export type PendingWait = 'ready' | 'failed' | 'timeout';

/**
 * Один шаг этого ожидания; `null` — ждём дальше.
 *
 * Упавшее нативное скачивание — конец ожидания СРАЗУ, а не по потолку (tester №5, 12.10): бандл
 * уже не придёт, и держать человека на экране обновления до восьми секунд не за чем. Считается
 * только ошибка, появившаяся ПОСЛЕ начала ожидания: висевшая раньше — про прошлое скачивание.
 */
export function pendingWaitStep(s: {
  pending: boolean;
  error: unknown;
  errorAtStart: unknown;
  now: number;
  until: number;
}): PendingWait | null {
  if (s.pending) return 'ready';
  if (s.error != null && s.error !== s.errorAtStart) return 'failed';
  if (s.now >= s.until) return 'timeout';
  return null;
}

/**
 * Отметка «перезапуск ушёл» (`OTA_APPLIED_KEY`), пишется перед `reloadAsync`. Читает её уже
 * СЛЕДУЮЩИЙ бандл: успешный перезапуск уносит с собой очередь телеметрии, поэтому всё, что должно
 * доехать, едет здесь. `shown` — id и время события показа экрана: оно ушло в очередь, но до флаша
 * почти никогда не доживает, и новый бандл шлёт его повторно с тем же id (дубль гасит сервер).
 */
export interface OtaApplied {
  /** С какого бандла уходили; совпал с текущим — перезапуск бандл не сменил. */
  from: string | null;
  cold: boolean;
  ms: number;
  shown: { id: string; ms: number } | null;
}

/** Разбор отметки: мусор — `null`, недостающие поля — нейтральные значения. */
export function parseOtaApplied(raw: string | null): OtaApplied | null {
  if (raw == null) return null;
  try {
    const v = JSON.parse(raw) as Record<string, unknown> | null;
    if (v == null || typeof v !== 'object') return null;
    const s = v.shown as Record<string, unknown> | null | undefined;
    return {
      from: typeof v.from === 'string' ? v.from : null,
      cold: v.cold === true,
      ms: typeof v.ms === 'number' ? v.ms : 0,
      shown:
        s != null && typeof s.id === 'string' && typeof s.ms === 'number' ? { id: s.id, ms: s.ms } : null,
    };
  } catch {
    return null;
  }
}

/** Стадии телеметрии `client:ota_update`. Перечисление, а не текст ошибки (D-60, legal-гейт). */
export type OtaStage = 'shown' | 'applied' | 'timeout' | 'failed' | 'cancelled';

/** Стадия шторки примерки в терминах `components/feed/TryOnSheet.tsx`. */
export type TryOnStage = 'idle' | 'busy' | 'done';

export interface TryOnSnapshot {
  /** Шторка открыта ЛОГИЧЕСКИ (`openRef`), а не просто смонтирована. */
  open: boolean;
  stage: TryOnStage;
  /** На экране лежит результат (свежий или восстановленный из сессионного кэша). */
  hasResult: boolean;
  /** Показана касса «примерки закончились». */
  noCredits: boolean;
  /** Открывается оплата. */
  buying: boolean;
  /** Человек ушёл во ВНЕШНЮЮ активность из этой шторки (галерея, браузер ЮKassa) и мы ждём его
   *  обратно. Возврат из оплаты — это не «человек отошёл», это середина пути. */
  awaitingExternalReturn: boolean;
}

/**
 * Блокирует ли примерка перезагрузку. Самый дорогой из всех блокирующих случаев и потому вынесен
 * отдельно: результат примерки НЕ сохраняется на бэке — он живёт в модульной переменной шторки и
 * умрёт вместе с рантаймом. За него платят баллами или деньгами через ЮKassa, так что
 * перезагрузка в этот момент = человек заплатил и не увидел ничего, причём без ошибки на экране.
 *
 * Свободна шторка ровно в одном состоянии: открыта, пуста и ничего не ждёт. Всё остальное —
 * включая кассу и возврат из внешней оплаты — занято.
 */
export function tryOnBlocksReload(s: TryOnSnapshot): boolean {
  if (!s.open) return false;
  if (s.awaitingExternalReturn) return true;
  if (s.stage !== 'idle') return true;
  return s.hasResult || s.noCredits || s.buying;
}
