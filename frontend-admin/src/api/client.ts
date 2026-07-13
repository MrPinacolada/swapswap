// Thin fetch wrapper: base URL, bearer token, unified `{error,message,status_code}` envelope.
// The token is injected by the auth store (setToken) to avoid a client↔store import cycle.

const BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000'

let token: string | null = null
export function setToken(t: string | null): void {
  token = t
}

let onUnauthorized: (() => void) | null = null
export function setUnauthorizedHandler(h: (() => void) | null): void {
  onUnauthorized = h
}

export class ApiError extends Error {
  readonly code: string
  readonly status: number
  constructor(code: string, message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
  }
}

async function parse(res: Response): Promise<unknown> {
  const text = await res.text()
  return text ? JSON.parse(text) : null
}

function fail(data: unknown, res: Response): never {
  if (res.status === 401) onUnauthorized?.()
  const e = (data ?? {}) as { error?: string; message?: string }
  throw new ApiError(e.error ?? 'http_error', e.message ?? res.statusText, res.status)
}

function authHeaders(base: Record<string, string> = {}): Record<string, string> {
  return token ? { ...base, Authorization: `Bearer ${token}` } : base
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = authHeaders({
    'Content-Type': 'application/json',
    ...((init.headers as Record<string, string> | undefined) ?? {}),
  })
  const res = await fetch(`${BASE}${path}`, { ...init, headers })
  const data = await parse(res)
  if (!res.ok) fail(data, res)
  return data as T
}

/** QS-M10 (B-65): fire-and-forget POST with an EXPLICIT bearer, bypassing the shared 401 handler
 * (used by logout to revoke the token server-side — the store clears the token right after, and we
 * must not re-enter onUnauthorized). Failures are swallowed: logout proceeds regardless. */
export function postBeacon(path: string, bearer: string): void {
  void fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${bearer}` },
  }).catch(() => undefined)
}

/** Multipart (event create/patch with an optional cover File). No Content-Type → the browser sets
 * the multipart boundary itself, so FastAPI sees real Form fields + an UploadFile. */
export async function apiForm<T>(path: string, method: 'POST' | 'PATCH', form: FormData): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { method, headers: authHeaders(), body: form })
  const data = await parse(res)
  if (!res.ok) fail(data, res)
  return data as T
}
