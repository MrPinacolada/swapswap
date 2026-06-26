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
    const e = (data ?? {}) as Partial<ApiError>;
    throw new ApiClientError(e.error ?? 'http_error', e.message ?? res.statusText, res.status);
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
    const e = (data ?? {}) as Partial<ApiError>;
    throw new ApiClientError(e.error ?? 'http_error', e.message ?? res.statusText, res.status);
  }
  return data as T;
}
