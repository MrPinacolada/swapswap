import { reactive } from 'vue'

import { api, postBeacon, setToken, setUnauthorizedHandler } from '../api/client'

// Shared-password admin session (D-49). The password mints a moderator access token (12h); we keep
// it in localStorage and inject it into the api client. All /admin/* stay is_moderator-gated
// server-side — this is a convenience session, not the authority.
const KEY = 'swap_admin_token'

const state = reactive<{ token: string | null }>({ token: localStorage.getItem(KEY) })
setToken(state.token)

export const auth = {
  state,
  get isAuthed(): boolean {
    return state.token != null
  },
  async login(password: string): Promise<void> {
    const { access_token } = await api<{ access_token: string }>('/admin/login', {
      method: 'POST',
      body: JSON.stringify({ password }),
    })
    state.token = access_token
    setToken(access_token)
    localStorage.setItem(KEY, access_token)
  },
  logout(): void {
    // QS-M10 (B-65): revoke the token server-side BEFORE clearing it (postBeacon captures the bearer
    // now, bypassing the 401 handler), so the 12h token dies immediately rather than at expiry.
    const bearer = state.token
    if (bearer) postBeacon('/admin/logout', bearer)
    state.token = null
    setToken(null)
    localStorage.removeItem(KEY)
  },
}

// A 401 anywhere (expired 12h token) → drop the session; the router guard bounces to /login.
setUnauthorizedHandler(() => auth.logout())
