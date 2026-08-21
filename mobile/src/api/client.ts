/**
 * Thin fetch wrapper: base URL, JWT bearer, unified error mapping, and a transparent
 * access-token refresh (B-07): a 401 on an authed call triggers a single-flight refresh + one
 * replay before the session is given up.
 * Backend Pydantic schemas are the source of truth; the generic <T> is the caller's job.
 */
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

export async function api<T>(path: string, init: RequestInit = {}, retried = false): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((init.headers as Record<string, string> | undefined) ?? {}),
  };
  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }
  // Dev tunnel: skip ngrok-free's browser-interstitial for our JSON requests (harmless otherwise).
  if (BASE_URL.includes('ngrok')) headers['ngrok-skip-browser-warning'] = '1';

  const res = await fetch(`${BASE_URL}${path}`, { ...init, headers });
  const data = await parseBody(res);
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
      if (fresh) return api<T>(path, init, true);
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
    xhr.onerror = () =>
      reject(new ApiClientError('network_error', 'Нет связи. Попробуй ещё раз.', 0));
    // Bug #3 (H2): без лимита XHR (OkHttp) висит бесконечно — «просто грузит». Дефолтные 120s
    // покрывают худший легитимный путь (upload фото + try-on ~60s бюджета бэка + сеть) с запасом.
    xhr.timeout = timeoutMs;
    xhr.ontimeout = () =>
      reject(new ApiClientError('timeout', 'Слишком долго — попробуй ещё раз.', 0));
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
    if (!res.ok) {
      handleResponseError(data, res.status, res.statusText);
    }
    return data as T;
  } catch (e) {
    if (e instanceof Error && e.name === 'AbortError') {
      throw new ApiClientError('timeout', 'Слишком долго — попробуй ещё раз.', 0);
    }
    throw e;
  } finally {
    clearTimeout(timer);
  }
}
