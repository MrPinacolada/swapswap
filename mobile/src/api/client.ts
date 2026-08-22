/**
 * Thin fetch wrapper: base URL, JWT bearer, unified error mapping, and a transparent
 * access-token refresh (B-07): a 401 on an authed call triggers a single-flight refresh + one
 * replay before the session is given up.
 * Backend Pydantic schemas are the source of truth; the generic <T> is the caller's job.
 */
import { reportTransport, setConnectivityProbe } from '../store/connectivity';
import type { ApiError } from '../types/api';

const BASE_URL = process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8000';

/** Mirrors the backend `{error, message, status_code}` envelope as a throwable. */
export class ApiClientError extends Error {
  readonly code: string;
  readonly status: number;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.name = 'ApiClientError';
    this.code = code;
    this.status = status;
  }
}

let accessToken: string | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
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
let onTransBorderConsentMissing: (() => void) | null = null;

export function setTransBorderConsentHandler(handler: (() => void) | null): void {
  onTransBorderConsentMissing = handler;
}

/** B-07: single-flight access refresh, registered by the auth store. Returns a fresh access token
 * (and persists the rotated refresh) or null when the session can't be revived. */
let refreshHandler: (() => Promise<string | null>) | null = null;

export function setRefreshHandler(handler: (() => Promise<string | null>) | null): void {
  refreshHandler = handler;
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
  throw new ApiClientError(code, e.message ?? statusText, status);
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
    // B-07: an expired access token → refresh once (single-flight) and replay before giving up.
    // Без требования accessToken: после холодного старта офлайн access пуст, а живой refresh в
    // SecureStore есть — 401 обязан уметь его поднять (owner-баг 2026-07-19).
    if (res.status === 401 && !retried && refreshHandler) {
      let fresh: string | null = null;
      let transient = false;
      try {
        fresh = await refreshHandler();
      } catch {
        transient = true; // сеть/5xx на /auth/refresh — сессия НЕ мертва, не разлогиниваем
      }
      if (fresh) return api<T>(path, init, true, timeoutMs);
      if (!transient) onAuthExpired?.(); // дефинитивный отказ рефреша → сессия мертва
    } else if (res.status === 401 && accessToken) {
      onAuthExpired?.(); // повторный 401 после replay → session dead
    }
    handleResponseError(data, res.status, res.statusText);
  }
  return data as T;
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
export function apiForm<T>(
  path: string,
  form: FormData,
  retried = false,
  // Потолок ожидания. Дефолт покрывает худший легитимный путь (аплоад + примерка), но вызовы,
  // у которых на экране висит собственный индикатор, обязаны ставить свой — иначе индикатор и
  // запрос расходятся во времени (owner-баг 2026-08-21, автоопределение при загрузке вещи).
  timeoutMs = 120_000,
): Promise<T> {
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
      // B-07: a 401 → single-flight refresh + one replay before giving up.
      if (status === 401 && accessToken && !retried && refreshHandler) {
        refreshHandler().then(
          (fresh) => {
            if (fresh) {
              apiForm<T>(path, form, true, timeoutMs).then(resolve, reject);
            } else {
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
