import type {
  LogoutIn,
  ReactivateIn,
  RefreshIn,
  RefreshOut,
  RequestCodeIn,
  RequestCodeOut,
  TokenOut,
  VerifyIn,
} from '../types/auth';
import { api, postNoAuth } from './client';

/** B-07: redeem the refresh token for a rotated pair. No-auth POST (the expired access must not
 * gate it) and no refresh-retry (it IS the refresh). Throws ApiClientError on a dead refresh. */
export function refreshTokens(body: RefreshIn): Promise<RefreshOut> {
  return postNoAuth<RefreshOut>('/auth/refresh', body);
}

/** Гейт 26.10, security M-1: сервер гасит этот refresh, а с `all` — все сессии номера. Без access
 * (он мог уже протухнуть) и без повтора; ответ 204 на любой токен, даже битый. */
export function logout(body: LogoutIn): Promise<null> {
  return postNoAuth<null>('/auth/logout', body, 5_000);
}

export function requestCode(body: RequestCodeIn): Promise<RequestCodeOut> {
  return api<RequestCodeOut>('/auth/request-code', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function verify(body: VerifyIn): Promise<TokenOut> {
  return api<TokenOut>('/auth/verify', { method: 'POST', body: JSON.stringify(body) });
}

/** QS-L3: restore a soft-deleted account after the explicit «Восстановить аккаунт?» confirmation.
 * Consumes the one-shot ticket from /auth/verify → tokens (consent_required=True → re-consent). */
export function reactivate(body: ReactivateIn): Promise<TokenOut> {
  return api<TokenOut>('/auth/reactivate', { method: 'POST', body: JSON.stringify(body) });
}

/** D-73: Telegram-фолбэк — одноразовый deep-link на бота, который сверит контакт и пришлёт
 * ТЕКУЩИЙ код. Требует живой code-сессии (сначала requestCode). Зеркалит TgTicketOut бэка. */
export interface TgTicketOut {
  deep_link: string;
  expires_in: number;
}

export function telegramTicket(body: { phone: string }): Promise<TgTicketOut> {
  return api<TgTicketOut>('/auth/telegram-ticket', { method: 'POST', body: JSON.stringify(body) });
}
