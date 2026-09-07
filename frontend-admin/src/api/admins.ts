import { api } from './client'
import type {
  AccountResetOut,
  AccountRow,
  AdminLoginOut,
  AdminMe,
  InviteCreated,
  InvitePreviewOut,
  InviteRow,
} from '../types'

// D-139: именные учётки админов и одноразовые инвайты. Контракт — 06 §3.4 с поправками 07:
// токен инвайта НИКОГДА не в path/query (R-3) — только во фрагменте ссылки и в теле POST.

/** Кто я. Разрешён и токену без ключа (allowlist R-26) — по нему фронт решает, что показывать. */
export function getMe(): Promise<AdminMe> {
  return api<AdminMe>('/admin/me')
}

// ── Супер-админ: инвайты

export function listInvites(): Promise<InviteRow[]> {
  return api<InviteRow[]>('/admin/invites')
}

/** Единственный момент, когда токен виден. Дальше — только статус в списке (R-2, R-52). */
export function createInvite(label: string): Promise<InviteCreated> {
  return api<InviteCreated>('/admin/invites', { method: 'POST', body: JSON.stringify({ label }) })
}

export function revokeInvite(id: number): Promise<InviteRow> {
  return api<InviteRow>(`/admin/invites/${id}/revoke`, { method: 'POST' })
}

// ── Публичные (без сессии — R-48): страница /invite

export function previewInvite(token: string): Promise<InvitePreviewOut> {
  return api<InvitePreviewOut>('/admin/invites/preview', {
    method: 'POST',
    noAuth: true,
    body: JSON.stringify({ token }),
  })
}

export interface AcceptInviteIn {
  token: string
  login: string
  display_name: string
  password: string
  /** Legal 03 п.1: явное согласие действием, не преддефолтный чекбокс. Версия текста — на бэке. */
  consent: true
}

export function acceptInvite(body: AcceptInviteIn): Promise<AdminLoginOut> {
  return api<AdminLoginOut>('/admin/invites/accept', {
    method: 'POST',
    noAuth: true,
    body: JSON.stringify(body),
  })
}

// ── Супер-админ: учётки

export function listAccounts(): Promise<AccountRow[]> {
  return api<AccountRow[]>('/admin/accounts')
}

export function disableAccount(id: number): Promise<AccountRow> {
  return api<AccountRow>(`/admin/accounts/${id}/disable`, { method: 'POST' })
}

export function enableAccount(id: number): Promise<AccountRow> {
  return api<AccountRow>(`/admin/accounts/${id}/enable`, { method: 'POST' })
}

/** R-30: потерян единственный ключ → ключи off, пароль null, сессии гаснут, новый инвайт на ту же
 *  учётку. В ответе — обновлённая учётка и инвайт; его токен показывается один раз. */
export function resetAccount(id: number): Promise<AccountResetOut> {
  return api<AccountResetOut>(`/admin/accounts/${id}/reset`, { method: 'POST' })
}
