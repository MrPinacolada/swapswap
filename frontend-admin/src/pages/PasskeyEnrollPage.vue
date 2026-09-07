<script setup lang="ts">
import { startRegistration } from '@simplewebauthn/browser'
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { ApiError } from '../api/client'
import { registerBegin, registerFinish } from '../api/passkeys'
import { auth } from '../stores/auth'

/**
 * D-139: обязательная регистрация ключа для именной учётки — единственное, что можно сделать
 * сессией без ключа (R-26). После первого ключа текущий токен (amr=pwd) перестаёт проходить,
 * поэтому по успеху — logout и на /login с пояснением (R-27, R-51).
 *
 * Самая рискованная точка флоу (04-ux §5.3): Windows без Hello, старый Android без биометрии.
 * Поэтому — детект `isUserVerifyingPlatformAuthenticatorAvailable()` ДО церемонии, копия про
 * телефон под рукой, и ошибки, различающие «устройство не умеет» и «человек отменил».
 *
 * Тупики (15 M7): страница «голая» (без оболочки), и общий редирект App.vue её не касается —
 * протухшая сессия оставляла человека с кнопкой, которая шлёт запрос без bearer. Свой watcher
 * на `isAuthed` → /login. И повтор после потерянного ответа: ключ на бэке уже есть, сессия
 * amr=pwd получает 401 `passkey_required` — это успех, а не ошибка → /login?enrolled=1.
 */
const router = useRouter()

/** null — ещё проверяем; false — на устройстве нет отпечатка/лица/PIN. */
const platformOk = ref<boolean | null>(null)
const webauthnMissing = ref(false)
const label = ref('')
const busy = ref(false)
const error = ref('')

const who = computed(() => auth.me?.display_name ?? '')

onMounted(async () => {
  if (typeof window.PublicKeyCredential === 'undefined') {
    webauthnMissing.value = true
    platformOk.value = false
    return
  }
  try {
    platformOk.value = await PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable()
  } catch {
    platformOk.value = null
  }
})

// Сессия снята посреди страницы (401 → глобальный logout) — на /login, а не тишина.
// Успешную регистрацию `done()` тоже снимает сессию, но уходит на /login?enrolled=1 сама;
// vue-router: последняя навигация побеждает, так что `enrolled=1` не теряется.
watch(
  () => auth.isAuthed,
  (authed) => {
    if (!authed) void router.replace('/login')
  },
)

function done(): void {
  // R-27: с этого момента нужен вход с ключом. Текущая сессия (amr=pwd) на бэке уже не
  // проходит — снимаем её сами и объясняем, что дальше.
  auth.logout()
  void router.replace({ path: '/login', query: { enrolled: '1' } })
}

async function enroll(): Promise<void> {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const optionsJSON = await registerBegin()
    const credential = await startRegistration({ optionsJSON: optionsJSON as never })
    await registerFinish(label.value.trim() || 'Ключ', credential as never)
    done()
  } catch (e) {
    // Ключ уже заведён (ответ `finish` потерялся, человек нажал ещё раз): бэк режет
    // pwd-сессию 401 `passkey_required` (deps.py). Это «готово», а не «сломалось».
    if (e instanceof ApiError && e.code === 'passkey_required') {
      done()
      return
    }
    error.value = explain(e)
  } finally {
    busy.value = false
  }
}

function explain(e: unknown): string {
  if (e instanceof ApiError) return e.message
  if (!(e instanceof Error)) return 'Не получилось завести ключ. Попробуй ещё раз.'
  switch (e.name) {
    case 'NotAllowedError':
      // Один и тот же код у «нажали отмену» и у «нечем подтвердить» — различаем по детекту.
      return platformOk.value === false
        ? 'Устройство не дало завести ключ: на нём нет отпечатка, лица или PIN. Попробуй с телефона или ноутбука.'
        : 'Подтверждение отменено. Нажми ещё раз, когда будет удобно подтвердить отпечатком, лицом или PIN.'
    case 'InvalidStateError':
      return 'На этом устройстве ключ для этой учётки уже есть. Войди с ним через «Логин и пароль».'
    case 'NotSupportedError':
      return 'Этот браузер не умеет заводить ключи входа. Открой ссылку в Chrome, Safari или Edge, или с телефона.'
    case 'SecurityError':
      return 'Браузер отказал: адрес панели не совпадает с настройкой ключей. Скажи владельцу: это настройка на сервере, не у тебя.'
    default:
      return e.message || 'Не получилось завести ключ. Попробуй ещё раз.'
  }
}

function leave(): void {
  auth.logout()
  void router.replace('/login')
}
</script>

<template>
  <div class="wrap">
    <div class="card panel">
      <div class="brand">SWAP · CRM</div>
      <h1 class="h">Заведи ключ входа{{ who ? `, ${who}` : '' }}</h1>
      <p class="lead">
        Без ключа панель не откроется: пароль открывает первую половину входа, ключ вторую. Это
        обязательный шаг, пропустить его нельзя.
      </p>

      <div v-if="platformOk === false" class="warnbox">
        <b>На этом устройстве нет способа завести ключ входа (отпечаток/лицо/PIN).</b>
        Попробуй с телефона или ноутбука: войди там логином и паролем, тебя приведёт сюда же, имя
        заново вводить не нужно.
        <template v-if="!webauthnMissing">
          Если телефон под рукой, можно попробовать и здесь: браузер покажет QR-код.
        </template>
      </div>

      <p v-else class="pre">
        Сейчас браузер попросит ключ для входа: отпечаток, лицо, PIN компьютера или свой телефон
        под рукой (по QR-коду). Если ничего из этого нет на компьютере, используй телефон: он тоже
        подойдёт.
      </p>

      <div class="field">
        <label for="lbl">Название ключа</label>
        <input id="lbl" v-model="label" maxlength="60" placeholder="Например: айфон Ани" />
        <span class="hint">Чтобы потом понять, какой ключ на каком устройстве.</span>
      </div>

      <p v-if="error" class="err" role="alert">{{ error }}</p>

      <button
        class="btn rose full"
        type="button"
        :disabled="busy || webauthnMissing"
        @click="enroll"
      >
        {{ busy ? 'Ждём подтверждения…' : 'Завести ключ' }}
      </button>
      <p class="note">
        После ключа попросим войти заново: логином, паролем и ключом. Так будет каждый раз.
      </p>

      <button type="button" class="linkish" @click="leave">Выйти и вернуться позже</button>
    </div>
  </div>
</template>

<style scoped>
.wrap {
  min-height: 100vh;
  display: grid;
  place-items: start center;
  padding: var(--s-5) var(--s-4) var(--s-7);
}
.panel {
  width: 100%;
  max-width: 460px;
  padding: 28px 28px var(--s-5);
  margin-top: clamp(0px, 6vh, 56px);
}
.brand {
  font-family: var(--font-display);
  font-weight: 800;
  font-size: var(--t-h1);
  color: var(--primary-deep);
  letter-spacing: -0.03em;
  margin-bottom: var(--s-4);
}
.h {
  font-size: var(--t-h1);
  margin-bottom: var(--s-2);
  text-wrap: balance;
}
.lead,
.pre {
  line-height: 1.5;
  margin-bottom: 14px;
  max-width: 60ch;
}
.pre {
  padding: var(--s-3) 14px;
  border-radius: var(--r-md);
  background: var(--surface-sunk);
  font-size: var(--t-body);
}
.warnbox {
  padding: var(--s-3) 14px;
  margin-bottom: 14px;
  border: 1px solid var(--danger);
  border-radius: var(--r-md);
  background: var(--danger-tint);
  font-size: var(--t-body);
  line-height: 1.5;
}
.err {
  margin: 0 0 var(--s-3);
  color: var(--danger);
  font-size: var(--t-sm);
  line-height: 1.45;
}
.full {
  width: 100%;
  min-height: 46px;
}
.note {
  font-size: var(--t-cap);
  line-height: 1.45;
  color: var(--muted);
  margin: var(--s-3) 0 var(--s-4);
}
/* Текстовая кнопка, но с высотой тач-таргета (15 H5). */
.linkish {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  padding: 0;
  background: none;
  border: none;
  color: var(--muted);
  font-size: var(--t-sm);
  text-decoration: underline;
  text-underline-offset: 3px;
}
</style>
