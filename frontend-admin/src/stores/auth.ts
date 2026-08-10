import { reactive } from 'vue'

import { api, postBeacon, setToken, setUnauthorizedHandler } from '../api/client'

// Shared-password admin session (D-49). The password mints a moderator access token (12h); we keep
// it in localStorage and inject it into the api client. All /admin/* stay is_moderator-gated
// server-side — this is a convenience session, not the authority.
const KEY = 'swap_admin_token'

// D-87: промежуточный токен второго фактора живёт ТОЛЬКО в памяти. В localStorage ему нельзя:
// он и есть то окно, в котором знание одного пароля что-то даёт. Практическое следствие —
// перезагрузка вкладки на втором шаге возвращает к вводу пароля, и об этом сказано на экране,
// иначе прочтётся как поломка.
const state = reactive<{ token: string | null; pending: string | null }>({
  token: localStorage.getItem(KEY),
  pending: null,
})
setToken(state.token)

function accept(access_token: string): void {
  state.token = access_token
  state.pending = null
  setToken(access_token)
  localStorage.setItem(KEY, access_token)
}

export const auth = {
  state,
  get isAuthed(): boolean {
    return state.token != null
  },
  /** true — пароль принят, но сессии ещё нет: ждём ключ. */
  get needsPasskey(): boolean {
    return state.pending != null
  },
  /** Возвращает true, если вход завершён; false — если нужен второй фактор. */
  async login(password: string): Promise<boolean> {
    const res = await api<{
      access_token: string | null
      mfa_required: boolean
      pending_token: string | null
    }>('/admin/login', { method: 'POST', body: JSON.stringify({ password }) })
    if (res.mfa_required && res.pending_token) {
      state.pending = res.pending_token
      return false
    }
    if (!res.access_token) throw new Error('Сервер не выдал сессию')
    accept(res.access_token)
    return true
  },
  acceptSession: accept,
  cancelPending(): void {
    state.pending = null
  },
  logout(): void {
    // QS-M10 (B-65): revoke the token server-side BEFORE clearing it (postBeacon captures the bearer
    // now, bypassing the 401 handler), so the 12h token dies immediately rather than at expiry.
    const bearer = state.token
    if (bearer) postBeacon('/admin/logout', bearer)
    state.token = null
    state.pending = null
    setToken(null)
    localStorage.removeItem(KEY)
  },
}

// A 401 anywhere (expired 12h token) → drop the session; the router guard bounces to /login.
setUnauthorizedHandler(() => auth.logout())
