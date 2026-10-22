/**
 * Thin fetch wrapper: base URL, JWT bearer, unified error mapping, and a transparent
 * access-token refresh (B-07): a 401 on an authed call triggers a single-flight refresh + one
 * replay before the session is given up.
 * Backend Pydantic schemas are the source of truth; the generic <T> is the caller's job.
 */
import { accessTokenExpiresAt, TOKEN_EXPIRY_SKEW_MS } from '../lib/jwt';
import { reportTransport, setConnectivityProbe } from '../store/connectivity';
import type { ApiError } from '../types/api';
import { beginUpload } from './inflight';

const BASE_URL = process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8000';

/** Абсолютный адрес для пути бэка (`/style/img/…` — картинки анкеты, волна 3). Готовый URL —
 *  как есть. */
export function apiUrl(path: string): string {
  return /^https?:\/\//.test(path) ? path : `${BASE_URL}${path}`;
}

/** Mirrors the backend `{error, message, status_code, details?}` envelope as a throwable. */
export class ApiClientError extends Error {
  readonly code: string;
  readonly status: number;
  /** Необязательный структурный довесок конверта: `{need, free, committed}` у 422
   * insufficient_points, `{mine}` у 409 already_requested. Старый бэк поля не шлёт → null;
   * вызывающие обязаны уметь без него. */
  readonly details: Record<string, unknown> | null;

  constructor(
    code: string,
    message: string,
    status: number,
    details: Record<string, unknown> | null = null,
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

let accessToken: string | null = null;

/**
 * B-79: поколение access-токена. Растёт на КАЖДОЙ установке токена (логин, рефреш, разлогин).
 *
 * Зачем счётчик, а не таймштамп: запросу нужно ответить на один вопрос — «токен, с которым я
 * улетел, всё ещё актуален?». Сравнение целых чисел отвечает на него точно, без окон и допусков,
 * которые пришлось бы подбирать под сеть. Запрос запоминает поколение перед отправкой; если к
 * моменту его 401 поколение уже другое — значит, рефреш случился ПОКА он летел, и это 401
 * прошлой эпохи: надо переиграть запрос свежим токеном, а не поднимать второй рефреш.
 */
let tokenGeneration = 0;
/** Момент истечения текущего access (мс эпохи) или null. Считается один раз на установку
 * токена — разбирать JWT на каждый вызов `api()` незачем. */
let accessExpiresAt: number | null = null;

/**
 * B-79 (продолжение): рефреш уже ответил «эту сессию не оживить». Это `null` от `refreshOnce` —
 * дефинитивный отказ бэка на самом `/auth/refresh` (401/403), после которого refresh-токен уже
 * стёрт из хранилища.
 *
 * Зачем это помнить. Опережающий рефреш такой ответ ронял молча: он приходил в ветку УСПЕХА, паузы
 * не ставил, разлогина не звал. Запрос уходил протухшим access, ловил свой 401, поколение токена
 * при этом не менялось (никто ничего не устанавливал) — и 401-путь ниже честно поднимал ВТОРОЙ
 * рефреш. В сети это второе предъявление уже отозванного refresh-токена, то есть ровно тот
 * детектор кражи, чью статистику чинил B-79, — только теперь кормим его мы сами.
 *
 * Отметка гасит второй поход и отдаёт 401 сразу штатному разлогину. Снимается установкой ЖИВОГО
 * токена (логин или удавшийся рефреш); `setAccessToken(null)` её не снимает — это разлогин, и он
 * как раз следствие отказа.
 */
let refreshRefused = false;

export function setAccessToken(token: string | null): void {
  accessToken = token;
  accessExpiresAt = accessTokenExpiresAt(token);
  tokenGeneration += 1;
  if (token != null) refreshRefused = false;
}

/** A 403 `account_deleted` means this session belongs to a soft-deleted account: every authed
 * call will keep failing, so we force a sign-out. The auth store registers the handler here at
 * module load (avoids a client → store import cycle). */
let onAccountDeleted: (() => void) | null = null;

export function setAccountDeletedHandler(handler: (() => void) | null): void {
  onAccountDeleted = handler;
}

/** A 401 that survives a refresh attempt means the session is truly dead → force a re-login. */
let onAuthExpired: (() => void) | null = null;

export function setAuthExpiredHandler(handler: (() => void) | null): void {
  onAuthExpired = handler;
}

/** Отказ по недостающему согласию Цели 4 (фото вещи → зарубежный модератор). Прилетает с трёх
 * ручек и с разными кодами статуса (публикация — 422, примерки — 403), поэтому ловится ЗДЕСЬ, а
 * не в трёх местах: любой вызывающий получает свою ошибку как раньше, но карточка согласия
 * поднимается сама. Хост регистрирует обработчик, как и остальные (см. setAuthExpiredHandler). */
let onTransBorderConsentMissing: ((ask?: TransBorderAsk) => void) | null = null;

/** Явный запрос карточки согласия с экрана (волна 4, 12н «Включить» у Нити): свой текст под
 *  заголовком и что сделать, когда согласие дано. */
export interface TransBorderAsk {
  sub?: string;
  onGranted?: () => void;
}

export function setTransBorderConsentHandler(handler: ((ask?: TransBorderAsk) => void) | null): void {
  onTransBorderConsentMissing = handler;
}

export function requestTransBorderConsent(ask: TransBorderAsk): void {
  onTransBorderConsentMissing?.(ask);
}

/** B-07: single-flight access refresh, registered by the auth store. Returns a fresh access token
 * (and persists the rotated refresh) or null when the session can't be revived. */
let refreshHandler: (() => Promise<string | null>) | null = null;

export function setRefreshHandler(handler: (() => Promise<string | null>) | null): void {
  refreshHandler = handler;
}

/**
 * Пауза перед следующей попыткой опережающего рефреша после транзиентного отказа.
 *
 * Без неё правка ниже удваивала бы ожидание на сломанной сети: сначала пятнадцать секунд на
 * рефреш, который не доедет, потом пятнадцать на сам запрос. Тридцать секунд — заметно больше
 * времени одного таймаута (значит, подряд идущие вызовы не встают в очередь за мёртвым
 * рефрешем) и заметно меньше жизни access-токена (значит, вернувшаяся связь чинится сама).
 */
const REFRESH_AHEAD_BACKOFF_MS = 30_000;
let refreshAheadPausedUntil = 0;

/**
 * B-79: refresh-first. Если access УЖЕ протух (или протухнет через минуту) — обновляем его ДО
 * отправки, а не узнаём об этом из 401.
 *
 * Почему это главный фикс, а не оптимизация. Пакет экранных запросов на старте/возврате из фона
 * уходит одновременно; ответы 401 возвращаются вразнобой, и тот, чей 401 пришёл ПОСЛЕ уже
 * завершившегося рефреша, поднимал второй рефреш — с ротированным токеном, в миллисекундах от
 * первого. Одноразовый `jti` на бэке читает такое соседство как кражу и гасит всю семью токенов
 * (`auth_service.rotate_refresh` → `bump_token_version`), то есть выбрасывает живую тридцатидневную
 * сессию на экран ввода телефона и платную SMS. Не идти в сеть с заведомо мёртвым токеном дешевле
 * любой защиты постфактум.
 *
 * Три вещи, которых тут сознательно НЕТ:
 * — своего вызова `/auth/refresh`: только `refreshHandler` = единый одиночный полёт `refreshOnce`
 *   (контракт B-08, у приложения ровно один путь к рефрешу);
 * — ожидания уже летящего рефреша при ПУСТОМ токене (холодный старт офлайн): пришлось бы ждать
 *   его таймаут вместо быстрого отказа, а сплэш специально устроен так, чтобы человек попадал в
 *   приложение, а не смотрел в спиннер (SPLASH_MAX_WAIT_MS);
 * — реакции на транзиентную ошибку: сессия при ней жива, запрос уходит как раньше и разбирается
 *   по 401 штатным путём.
 *
 * Возвращает `null` СИНХРОННО, когда делать нечего (а это подавляющее большинство вызовов).
 * Не микрооптимизация: иначе между вызовом `api()` и постановкой таймера-потолка вклинивается
 * микротаск, и отмена по таймауту перестаёт быть синхронно наблюдаемой — а на ней держится
 * защита от вечного спиннера (owner-фидбэк 2026-08-22).
 */
function refreshAheadIfExpired(): Promise<void> | null {
  if (accessToken == null || accessExpiresAt == null || refreshHandler == null) return null;
  const now = Date.now();
  if (now < accessExpiresAt - TOKEN_EXPIRY_SKEW_MS) return null; // токен ещё жив — не мешаем
  if (refreshRefused) return null; // отозванный токен второй раз не предъявляем
  if (now < refreshAheadPausedUntil) return null; // прошлая попытка не доехала, не ждём дважды
  return refreshHandler().then(
    (fresh) => {
      // `null` — НЕ успех, а отказ: бэк сказал «сессия мертва» на самом /auth/refresh. Тот же
      // разбор, что у брошенного исключения (пауза), плюс отметка — иначе 401 этого же запроса
      // поднимет второй рефреш отозванным токеном (см. `refreshRefused`).
      if (fresh == null) {
        refreshRefused = true;
        refreshAheadPausedUntil = Date.now() + REFRESH_AHEAD_BACKOFF_MS;
      }
    },
    () => {
      // Сеть/5xx на рефреше — не смерть сессии (B-07). Молчим и пробуем запрос как есть.
      refreshAheadPausedUntil = Date.now() + REFRESH_AHEAD_BACKOFF_MS;
    },
  );
}

function handleResponseError(data: unknown, status: number, statusText: string): never {
  const e = (data ?? {}) as Partial<ApiError>;
  const code = e.error ?? 'http_error';
  // A deleted account can never recover its session — log out before surfacing the error.
  if (status === 403 && code === 'account_deleted') {
    onAccountDeleted?.();
  }
  if (code === 'trans_border_consent_required') {
    onTransBorderConsentMissing?.();
  }
  // `details` — только объект; массив/строка/число в поле — как будто поля нет.
  const details =
    typeof e.details === 'object' && e.details !== null && !Array.isArray(e.details)
      ? (e.details as Record<string, unknown>)
      : null;
  throw new ApiClientError(code, e.message ?? statusText, status, details);
}

async function parseBody(res: Response): Promise<unknown> {
  const text = await res.text();
  return text ? JSON.parse(text) : null;
}

/**
 * Потолок ожидания для JSON-вызовов. Тот же, что у `postNoAuth` — это один класс запросов, и
 * третьей константы тут заводить незачем (`apiForm` со своими 120s остаётся: там аплоад).
 *
 * Почему это вообще появилось (owner-фидбэк с офлайн-теста 2026-08-22, «выбрала Казань —
 * приложение крутит лоадер и ничего не происходит»): `api()` был единственной из трёх обёрток
 * без потолка, хотя соседи его имеют и в их комментариях прямо написано, зачем. На «полуживой»
 * сети — TCP открылся, ответа нет — RN-овский fetch висит до сдачи ОС (Android OkHttp настроен
 * с нулевыми таймаутами), то есть минутами. Через `api()` ходят почти все ручки приложения, так
 * что одна недостающая строка давала вечный спиннер на любом экране сразу.
 */
const DEFAULT_TIMEOUT_MS = 15_000;

/** Транспортный отказ — «не доехало», в отличие от честного HTTP-ответа с ошибкой. status=0
 * отличает их на стороне вызывающего: `e.status === 0` значит «связь», а не «сервер сказал нет». */
function transportError(kind: 'timeout' | 'network_error'): ApiClientError {
  reportTransport(false);
  return kind === 'timeout'
    ? new ApiClientError('timeout', 'Слишком долго — попробуй ещё раз.', 0)
    : new ApiClientError('network_error', 'Нет связи. Попробуй ещё раз.', 0);
}

export async function api<T>(
  path: string,
  init: RequestInit = {},
  retried = false,
  // Свой потолок нужен вызовам, которые ЗАКОННО думают дольше (сервер ходит к внешнему API —
  // касса, привязка Telegram). Всем остальным дефолта достаточно.
  timeoutMs = DEFAULT_TIMEOUT_MS,
): Promise<T> {
  return (await request<T>(path, init, retried, timeoutMs)).data;
}

/**
 * То же, что `api()`, плюс заголовки ответа — для ручек, которые сообщают что-то сверх тела
 * (лента Даром, волна E: X-Feed-Decision / X-Feed-Replace). Ответ без заголовков (моки тестов,
 * старый сервер) — `headers: null`, вызывающий обязан это пережить.
 */
export function apiWithHeaders<T>(
  path: string,
  init: RequestInit = {},
): Promise<{ data: T; headers: Headers | null }> {
  return request<T>(path, init, false, DEFAULT_TIMEOUT_MS);
}

async function request<T>(
  path: string,
  init: RequestInit,
  retried: boolean,
  timeoutMs: number,
): Promise<{ data: T; headers: Headers | null }> {
  // B-79: не отправляем запрос с заведомо протухшим токеном. `null` = делать нечего, и тогда
  // путь до `fetch` остаётся синхронным, как был.
  const ahead = refreshAheadIfExpired();
  if (ahead) await ahead;
  // Поколение снимается ПОСЛЕ опережающего рефреша и ДО отправки — это и есть «токен, с которым
  // я улетел». Всё, что случится с токеном дальше, отличимо от него сравнением чисел.
  const sentGeneration = tokenGeneration;
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((init.headers as Record<string, string> | undefined) ?? {}),
  };
  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }
  // Dev tunnel: skip ngrok-free's browser-interstitial for our JSON requests (harmless otherwise).
  if (BASE_URL.includes('ngrok')) headers['ngrok-skip-browser-warning'] = '1';

  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(`${BASE_URL}${path}`, { ...init, headers, signal: ctrl.signal });
  } catch (e) {
    throw transportError(e instanceof Error && e.name === 'AbortError' ? 'timeout' : 'network_error');
  } finally {
    clearTimeout(timer);
  }

  let data: unknown;
  try {
    data = await parseBody(res);
  } catch {
    // Тело не разобралось. Почти всегда это не наш сервер, а captive portal кафе/отеля: он
    // отвечает 200 и HTML-страницей входа. Считать это «связь есть» — ровно та ошибка, из-за
    // которой плашки не было бы в самом частом сценарии, где она нужна.
    throw transportError('network_error');
  }
  // Ответ получен и разобран — канал жив. ЛЮБОЙ ответ, включая 5xx: «сервер сломан» и «связи
  // нет» — разные новости, и смешивать их нельзя (иначе плашка про интернет врёт про аварию).
  reportTransport(true);

  if (!res.ok) {
    // B-79: пост-рефреш грация. 401 приехал, но токен за это время УЖЕ сменили — значит, это
    // ответ прошлой эпохи, а не приговор текущему токену. Переигрываем свежим и НЕ зовём рефреш:
    // именно этот второй рефреш (через 300–600 мс после первого, в трёх открытиях из двадцати)
    // и подставлял сессию под детектор кражи. Убрано по построению, а не по таймауту.
    if (res.status === 401 && !retried && accessToken && tokenGeneration !== sentGeneration) {
      return request<T>(path, init, true, timeoutMs);
    }
    // B-07: an expired access token → refresh once (single-flight) and replay before giving up.
    // Без требования accessToken: после холодного старта офлайн access пуст, а живой refresh в
    // SecureStore есть — 401 обязан уметь его поднять (owner-баг 2026-07-19).
    // `!refreshRefused` — вторая половина той же защиты, что грация выше: рефреш уже отказал
    // (скорее всего на опережающем вызове), refresh-токен отозван и стёрт, и второй поход за ним
    // не просто бесполезен — это повторное предъявление мёртвого токена, которое бэк читает как
    // кражу. Такой 401 уходит сразу в штатный разлогин ниже.
    if (res.status === 401 && !retried && refreshHandler && !refreshRefused) {
      let fresh: string | null = null;
      let transient = false;
      try {
        fresh = await refreshHandler();
      } catch {
        transient = true; // сеть/5xx на /auth/refresh — сессия НЕ мертва, не разлогиниваем
      }
      if (fresh) return request<T>(path, init, true, timeoutMs);
      if (!transient) {
        refreshRefused = true; // дефинитивный отказ рефреша → сессия мертва
        onAuthExpired?.();
      }
    } else if (res.status === 401 && (accessToken || refreshRefused)) {
      onAuthExpired?.(); // повторный 401 после replay либо уже отказавший рефреш → session dead
    }
    handleResponseError(data, res.status, res.statusText);
  }
  return { data: data as T, headers: (res.headers as Headers | undefined) ?? null };
}

function rejectWithError(
  data: unknown,
  status: number,
  statusText: string,
  reject: (e: unknown) => void,
): void {
  // handleResponseError throws (+ fires onAccountDeleted on 403) — convert that into a reject.
  try {
    handleResponseError(data, status, statusText);
  } catch (e) {
    reject(e);
  }
}

/**
 * Multipart POST via XMLHttpRequest (file uploads). RN's `fetch` mishandles FormData file parts
 * under the New Architecture (RN 0.85) → native «Unsupported FormDataPart implementation»; XHR
 * sends the same `{uri,name,type}` parts by a different path that works. We keep that shape (not a
 * raw Blob) so FastAPI still sees a real file (filename in the part = treated as UploadFile).
 * Content-Type is left unset on purpose so XHR derives the multipart boundary from the body.
 */
export async function apiForm<T>(
  path: string,
  form: FormData,
  retried = false,
  // Потолок ожидания. Дефолт покрывает худший легитимный путь (аплоад + примерка), но вызовы,
  // у которых на экране висит собственный индикатор, обязаны ставить свой — иначе индикатор и
  // запрос расходятся во времени (owner-баг 2026-08-21, автоопределение при загрузке вещи).
  timeoutMs = 120_000,
): Promise<T> {
  // Аплоад на середине переживает перезагрузку ровно никак, поэтому пока он летит, автоприменение
  // OTA не имеет права убивать рантайм (см. `api/inflight.ts` → `store/fullScreen.ts`). Отметка
  // снимается в `finally`, а не по терминальным веткам xhr: их шесть (успех, две ветки 401,
  // ошибка, таймаут, рекурсивный ретрай), и забытая ветка означала бы навсегда выключённое
  // автообновление. Вложенный ретрай считается вторым полётом: он проходит через эту же обёртку,
  // внешний вызов ждёт его до конца, так что счёт сбалансирован.
  const doneUploading = beginUpload();
  try {
    return await apiFormRequest<T>(path, form, retried, timeoutMs);
  } finally {
    doneUploading();
  }
}

async function apiFormRequest<T>(
  path: string,
  form: FormData,
  retried: boolean,
  timeoutMs: number,
): Promise<T> {
  // B-79: здесь опережающий рефреш ценнее, чем в `api()` — 401 на аплоаде означает повторную
  // заливку фотографий с мобильного интернета, а не лишний раунд-трип на сотню байт.
  const ahead = refreshAheadIfExpired();
  if (ahead) await ahead;
  const sentGeneration = tokenGeneration;
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${BASE_URL}${path}`);
    if (accessToken) xhr.setRequestHeader('Authorization', `Bearer ${accessToken}`);
    if (BASE_URL.includes('ngrok')) xhr.setRequestHeader('ngrok-skip-browser-warning', '1');
    xhr.onload = () => {
      let data: unknown = null;
      try {
        data = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        data = null;
      }
      const status = xhr.status;
      reportTransport(true); // ответ дошёл — канал жив, каким бы код ни был
      if (status >= 200 && status < 300) {
        resolve(data as T);
        return;
      }
      // B-79: токен сменился, пока аплоад летел → 401 прошлой эпохи. Переигрываем свежим
      // токеном без рефреша (тот же довод, что в `api()`: второй рефреш = детектор кражи).
      if (status === 401 && accessToken && !retried && tokenGeneration !== sentGeneration) {
        apiForm<T>(path, form, true, timeoutMs).then(resolve, reject);
        return;
      }
      // Тот же отказ, что в `api()`: рефреш уже сказал «сессия мертва» — второй раз отозванный
      // токен не предъявляем, иначе сами кормим детектор кражи.
      if (status === 401 && refreshRefused) {
        onAuthExpired?.();
        rejectWithError(data, status, xhr.statusText, reject);
        return;
      }
      // B-07: a 401 → single-flight refresh + one replay before giving up.
      if (status === 401 && accessToken && !retried && refreshHandler) {
        refreshHandler().then(
          (fresh) => {
            if (fresh) {
              apiForm<T>(path, form, true, timeoutMs).then(resolve, reject);
            } else {
              refreshRefused = true;
              onAuthExpired?.();
              rejectWithError(data, status, xhr.statusText, reject);
            }
          },
          () => rejectWithError(data, status, xhr.statusText, reject),
        );
        return;
      }
      if (status === 401 && accessToken) onAuthExpired?.();
      rejectWithError(data, status, xhr.statusText, reject);
    };
    xhr.onerror = () => reject(transportError('network_error'));
    // Bug #3 (H2): без лимита XHR (OkHttp) висит бесконечно — «просто грузит». Дефолтные 120s
    // покрывают худший легитимный путь (upload фото + try-on ~60s бюджета бэка + сеть) с запасом.
    xhr.timeout = timeoutMs;
    xhr.ontimeout = () => reject(transportError('timeout'));
    xhr.send(form);
  });
}

/** POST without the Authorization header and WITHOUT the refresh-retry — for /auth/refresh itself
 * (B-07), so a 401 there can't recurse into another refresh.
 * Таймаут обязателен: fetch без него висит до сдачи ОС — «вечная загрузка» на холодном старте
 * под сломанной сетью (owner-баг 2026-07-19). Timeout летит как code='timeout' (транзиент). */
export async function postNoAuth<T>(path: string, body: unknown, timeoutMs = 15_000): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(`${BASE_URL}${path}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(BASE_URL.includes('ngrok') ? { 'ngrok-skip-browser-warning': '1' } : {}),
      },
      body: JSON.stringify(body),
      signal: ctrl.signal,
    });
    const data = await parseBody(res);
    reportTransport(true);
    if (!res.ok) {
      handleResponseError(data, res.status, res.statusText);
    }
    return data as T;
  } catch (e) {
    if (e instanceof ApiClientError) throw e; // уже наша ошибка (в т.ч. из handleResponseError)
    if (e instanceof Error && e.name === 'AbortError') throw transportError('timeout');
    // Сырой `TypeError: Network request failed` наружу выпускать нельзя: вызывающие разбирают
    // ошибку по `.code`/`instanceof ApiClientError`, и необёрнутая транспортная ошибка проходила
    // мимо всех веток обработки — то есть выглядела как «ничего не случилось».
    throw transportError('network_error');
  } finally {
    clearTimeout(timer);
  }
}

// Пробник для плашки «нет связи»: пока она висит, стор сам ходит сюда с растущим интервалом.
// `/health` не требует токена и ничего не считает — дешевле любого прикладного вызова. Регистрация
// здесь, а не в сторе, чтобы зависимость шла в одну сторону (client → store) и не замкнулась.
setConnectivityProbe(async () => {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 8_000);
  try {
    const res = await fetch(`${BASE_URL}/health`, { method: 'GET', signal: ctrl.signal });
    return res.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
});
