import { reactive } from 'vue'

import { getMe } from '../api/admins'
import {
  ApiError,
  api,
  postBeacon,
  setEnrollRequiredHandler,
  setToken,
  setUnauthorizedHandler,
} from '../api/client'
import type { AdminLoginOut, AdminMe } from '../types'

// Сессия админки. Два пути входа (D-139):
//  · общий пароль владельца (D-49/D-50) — без логина, как и было, байт в байт;
//  · логин + пароль именной учётки — дальше ключ обязателен всегда (R-26/R-28).
// Токен живёт в localStorage (принято как есть, D-50, R-55). Все /admin/* остаются
// is_moderator-gated на сервере — это удобство, не авторитет.
const KEY = 'swap_admin_token'

// D-87: промежуточный токен второго фактора живёт ТОЛЬКО в памяти. В localStorage ему нельзя:
// он и есть то окно, в котором знание одного пароля что-то даёт. Практическое следствие —
// перезагрузка вкладки на втором шаге возвращает к вводу пароля, и об этом сказано на экране,
// иначе прочтётся как поломка.
const state = reactive<{
  token: string | null
  pending: string | null
  /** `GET /admin/me`. null — ещё не загружен (или не удалось); по нему роль и гейт ключа. */
  me: AdminMe | null
  /** Флаг «сессия есть, но годится только для регистрации ключа» — из ответа логина/accept до
   *  того, как приедет `me`, чтобы гард не пустил в разделы даже на секунду. */
  mustEnroll: boolean
}>({
  token: localStorage.getItem(KEY),
  pending: null,
  me: null,
  mustEnroll: false,
})
setToken(state.token)

let meInflight: Promise<AdminMe | null> | null = null

/** «Надо завести ключ» — явный флаг бэка (R-25). Страховка на случай старого ответа без
 *  поля: именная учётка (login задан) при нуле ключей. Супер-админ (D-87) под гейт не попадает. */
function deriveMustEnroll(me: AdminMe): boolean {
  if (typeof me.must_enroll_passkey === 'boolean') return me.must_enroll_passkey
  if (me.is_superadmin) return false
  return me.login != null && (me.passkeys_enabled_count ?? 0) === 0
}

async function loadMe(): Promise<AdminMe | null> {
  if (!state.token) return null
  if (meInflight) return meInflight
  meInflight = (async () => {
    try {
      const me = await getMe()
      state.me = me
      state.mustEnroll = deriveMustEnroll(me)
      return me
    } catch (e) {
      // 401 уже обработан глобальным хендлером (сессия снята). Прочее (сеть, 5xx, а также
      // старый бэк без /admin/me) — не ломаем вход: гард пропустит, бэк всё равно решает сам.
      if (e instanceof ApiError && e.status === 404) state.me = null
      return null
    } finally {
      meInflight = null
    }
  })()
  return meInflight
}

function accept(access_token: string, mustEnroll = false): void {
  state.token = access_token
  state.pending = null
  state.me = null
  state.mustEnroll = mustEnroll
  setToken(access_token)
  localStorage.setItem(KEY, access_token)
  void loadMe()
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
  get me(): AdminMe | null {
    return state.me
  },
  get isSuperadmin(): boolean {
    return state.me?.is_superadmin === true
  },
  /** Волна 7 (4.2): Даром выключен на сервере. Только явный `false`: старый бэк поля не шлёт. */
  get daromOff(): boolean {
    return state.me?.darom_enabled === false
  },
  /** Сессия годится только для /enroll-passkey (R-26, R-51). */
  get mustEnrollPasskey(): boolean {
    return state.mustEnroll
  },
  /**
   * Вход. Без `login` — общий пароль владельца (супер-путь). С `login` — именная учётка.
   * Возвращает true, если сессия выдана; false — если нужен второй фактор (ключ).
   */
  async login(password: string, login?: string): Promise<boolean> {
    const body = login ? { login, password } : { password }
    const res = await api<AdminLoginOut>('/admin/login', {
      method: 'POST',
      body: JSON.stringify(body),
    })
    if (res.mfa_required && res.pending_token) {
      state.pending = res.pending_token
      return false
    }
    if (!res.access_token) throw new Error('Сервер не выдал сессию')
    accept(res.access_token, res.must_enroll_passkey === true)
    return true
  },
  /** Принять готовую сессию (второй фактор, accept инвайта). */
  acceptSession(access_token: string, mustEnroll = false): void {
    accept(access_token, mustEnroll)
  },
  /** Дождаться `me` (гард роутера ждёт его при старте приложения). Идемпотентно. */
  ensureMe(): Promise<AdminMe | null> {
    if (state.me) return Promise.resolve(state.me)
    return loadMe()
  },
  refreshMe: loadMe,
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
    state.me = null
    state.mustEnroll = false
    setToken(null)
    localStorage.removeItem(KEY)
  },
}

// A 401 anywhere (expired 12h token) → drop the session; the router guard bounces to /login.
setUnauthorizedHandler(() => auth.logout())
// 403 `passkey_enrollment_required` anywhere (15 M8) → сессия годится только для регистрации
// ключа. Флаг поднимаем здесь; навигацию на /enroll-passkey делает App.vue (watch), потому что
// store не может импортировать router (router импортирует store).
setEnrollRequiredHandler(() => {
  state.mustEnroll = true
})
