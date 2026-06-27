/**
 * Thin fetch wrapper: base URL, JWT bearer, unified error mapping.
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

function handleResponseError(data: unknown, status: number, statusText: string): never {
  const e = (data ?? {}) as Partial<ApiError>;
  const code = e.error ?? 'http_error';
  // A deleted account can never recover its session — log out before surfacing the error.
  if (status === 403 && code === 'account_deleted') {
    onAccountDeleted?.();
  }
  throw new ApiClientError(code, e.message ?? statusText, status);
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((init.headers as Record<string, string> | undefined) ?? {}),
  };
  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }

  const res = await fetch(`${BASE_URL}${path}`, { ...init, headers });
  const text = await res.text();
  const data: unknown = text ? JSON.parse(text) : null;

  if (!res.ok) {
    handleResponseError(data, res.status, res.statusText);
  }
  return data as T;
}

/** Multipart POST (file uploads). Lets fetch set the multipart boundary itself. */
export async function apiForm<T>(path: string, form: FormData): Promise<T> {
  const headers: Record<string, string> = {};
  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }
  const res = await fetch(`${BASE_URL}${path}`, { method: 'POST', body: form, headers });
  const text = await res.text();
  const data: unknown = text ? JSON.parse(text) : null;
  if (!res.ok) {
    handleResponseError(data, res.status, res.statusText);
  }
  return data as T;
}
