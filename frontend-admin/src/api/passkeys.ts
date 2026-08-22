import { api } from './client'
import type { PasskeyRow } from '../types'

// D-87: passkey вторым фактором входа в CRM. Общий пароль остаётся первым — этот слой закрывает
// ровно «пароль утёк», и НЕ решает проблему персонального аудита: учётка по-прежнему одна.

export function listPasskeys(): Promise<PasskeyRow[]> {
  return api<PasskeyRow[]>('/admin/passkeys')
}

export function registerBegin(): Promise<Record<string, unknown>> {
  return api<Record<string, unknown>>('/admin/passkeys/register/begin', { method: 'POST' })
}

export function registerFinish(
  label: string,
  credential: Record<string, unknown>,
): Promise<PasskeyRow> {
  return api<PasskeyRow>('/admin/passkeys/register/finish', {
    method: 'POST',
    body: JSON.stringify({ label, credential }),
  })
}

export function deletePasskey(id: number): Promise<unknown> {
  return api(`/admin/passkeys/${id}`, { method: 'DELETE' })
}

/** Шаги проверки ходят с ПРОМЕЖУТОЧНЫМ токеном, а не с сессионным: сессии на этот момент ещё
 *  нет, и держать её в localStorage до подтверждения ключа было бы дырой размером с всю фичу. */
export function verifyBegin(pending: string): Promise<Record<string, unknown>> {
  return api<Record<string, unknown>>('/admin/passkeys/verify/begin', {
    method: 'POST',
    bearer: pending,
  })
}

export function verifyFinish(
  pending: string,
  credential: Record<string, unknown>,
): Promise<{ access_token: string }> {
  return api<{ access_token: string }>('/admin/passkeys/verify/finish', {
    method: 'POST',
    bearer: pending,
    body: JSON.stringify({ credential }),
  })
}

/**
 * Выключить ключ, не удаляя. Пока рабочих ключей ноль, вход снова идёт по одному паролю — это и
 * есть способ зайти на устройстве, где ключа нет.
 */
export function disablePasskey(id: number): Promise<PasskeyRow> {
  return api<PasskeyRow>(`/admin/passkeys/${id}/disable`, { method: 'POST' })
}

/** Вернуть ключ в строй. */
export function enablePasskey(id: number): Promise<PasskeyRow> {
  return api<PasskeyRow>(`/admin/passkeys/${id}/enable`, { method: 'POST' })
}
