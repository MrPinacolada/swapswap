<script setup lang="ts">
import { startAuthentication } from '@simplewebauthn/browser'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { verifyBegin, verifyFinish } from '../api/passkeys'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'

// D-139 / 04-ux §6: два ЯВНЫХ режима, а не одна форма с опциональным полем. Флоу владельца
// (общий пароль) физически изолирован от нового пути (логин + пароль именной учётки).
// Последний выбранный режим — в localStorage: кто входит логином, тому не нужно каждый раз
// переключаться.
type Mode = 'shared' | 'personal'
const MODE_KEY = 'swap_admin_login_mode'

const route = useRoute()
const router = useRouter()

/** `?enrolled=1` — только что заведён первый ключ (PasskeyEnrollPage → logout → сюда): режим
 *  «Логин и пароль» принудительно, плюс пояснение, почему опять вход. */
const justEnrolled = computed(() => route.query.enrolled === '1')

function readMode(): Mode {
  try {
    return localStorage.getItem(MODE_KEY) === 'personal' ? 'personal' : 'shared'
  } catch {
    return 'shared'
  }
}
const mode = ref<Mode>(justEnrolled.value ? 'personal' : readMode())
watch(mode, (m) => {
  try {
    localStorage.setItem(MODE_KEY, m)
  } catch {
    /* приватный режим — не страшно */
  }
})

const login = ref('')
const password = ref('')
const busy = ref(false)

const canSubmit = computed(
  () => !!password.value && (mode.value === 'shared' || !!login.value.trim()),
)

function afterSession(): void {
  void router.push(auth.mustEnrollPasskey ? '/enroll-passkey' : '/events')
}

async function submit(): Promise<void> {
  if (!canSubmit.value || busy.value) return
  busy.value = true
  try {
    const who = mode.value === 'personal' ? login.value.trim().toLowerCase() : undefined
    if (await auth.login(password.value, who)) afterSession()
    // Иначе остаёмся на этом же экране вторым шагом: `auth.needsPasskey` теперь true.
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

// D-87. Отдельная кнопка, а не автозапуск в onMounted: браузер требует, чтобы
// `navigator.credentials.get()` шёл из пользовательского жеста — иначе Safari молча отдаёт
// NotAllowedError, и выглядит это как «ключ не работает».
async function useKey(): Promise<void> {
  const pending = auth.state.pending
  if (!pending || busy.value) return
  busy.value = true
  try {
    const optionsJSON = await verifyBegin(pending)
    const credential = await startAuthentication({ optionsJSON: optionsJSON as never })
    const { access_token } = await verifyFinish(pending, credential as never)
    auth.acceptSession(access_token)
    afterSession()
  } catch (e) {
    // Отмена диалога — не ошибка сервера и не повод пугать красным тостом.
    if (e instanceof Error && e.name === 'NotAllowedError') {
      toast.err(new Error('Подтверждение отменено.'))
    } else {
      toast.err(e)
    }
  } finally {
    busy.value = false
  }
}

function back(): void {
  auth.cancelPending()
  password.value = ''
}
</script>

<template>
  <div class="login">
    <form v-if="!auth.needsPasskey" class="card login-card" @submit.prevent="submit">
      <div class="brand">SWAP · CRM</div>
      <p class="muted">Внутренняя панель модерации</p>

      <p v-if="justEnrolled" class="notice">
        Ключ заведён. Теперь войди логином, паролем и ключом: с этого момента так будет всегда.
      </p>

      <!-- Сегментный переключатель — две кнопки-состояния (aria-pressed), не вкладки: панелей с
           содержимым у него нет, а `role=tab` без `tabpanel` и стрелок — полуслово (15 L6). -->
      <div class="tabs" role="group" aria-label="Способ входа">
        <button
          type="button"
          :aria-pressed="mode === 'shared'"
          :class="{ on: mode === 'shared' }"
          @click="mode = 'shared'"
        >
          Общий пароль
        </button>
        <button
          type="button"
          :aria-pressed="mode === 'personal'"
          :class="{ on: mode === 'personal' }"
          @click="mode = 'personal'"
        >
          Логин и пароль
        </button>
      </div>

      <div v-if="mode === 'personal'" class="field">
        <label for="login">Логин</label>
        <!-- inputmode=text: логин без «@», клавиша e-mail на мобильной клавиатуре лишняя (15 L12). -->
        <input
          id="login"
          v-model="login"
          type="text"
          autocomplete="username"
          autocapitalize="none"
          autocorrect="off"
          spellcheck="false"
          inputmode="text"
        />
      </div>
      <div class="field">
        <label for="pw">Пароль</label>
        <input id="pw" v-model="password" type="password" autocomplete="current-password" />
      </div>
      <button class="btn rose" type="submit" :disabled="busy || !canSubmit">
        {{ busy ? 'Вход…' : 'Войти' }}
      </button>
      <p v-if="mode === 'personal'" class="note">
        После пароля браузер попросит ключ входа: отпечаток, лицо или PIN. Если пароль забыт или
        ключ потерян, попроси владельца сбросить учётку.
      </p>
    </form>

    <div v-else class="card login-card">
      <div class="brand">SWAP · CRM</div>
      <p class="muted">Пароль принят. Остался ключ.</p>
      <button class="btn rose" type="button" :disabled="busy" @click="useKey">
        {{ busy ? 'Ждём ключ…' : 'Подтвердить ключом' }}
      </button>
      <button class="btn ghost wide" type="button" :disabled="busy" @click="back">
        Ввести пароль заново
      </button>
      <p class="note">
        Если обновить страницу, вход начнётся с пароля: подтверждение живёт только в этой
        вкладке и всего несколько минут.
      </p>
    </div>
  </div>
</template>

<style scoped>
.login {
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: 20px;
}
.login-card {
  width: 100%;
  max-width: 360px;
  padding: var(--s-6);
}
.brand {
  font-family: var(--font-display);
  font-weight: 800;
  font-size: var(--t-h1);
  color: var(--primary-deep);
  letter-spacing: -0.03em;
}
.login-card p {
  margin: var(--s-1) 0 22px;
}
.login-card .btn {
  width: 100%;
}
.wide {
  margin-top: 10px;
}
.note {
  margin: 18px 0 0 !important;
  font-size: var(--t-cap);
  line-height: 1.45;
  color: var(--muted);
}
.notice {
  margin: 0 0 var(--s-4) !important;
  padding: 10px var(--s-3);
  border-radius: var(--r-sm);
  background: var(--ok-tint);
  color: var(--ok);
  font-size: var(--t-sm);
  line-height: 1.45;
}
/* Сегментный переключатель: два состояния одного контрола, а не две ссылки. 40px: логин
   чаще всего с телефона (15 H5). */
.tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--s-1);
  padding: var(--s-1);
  margin-bottom: 18px;
  background: var(--surface-sunk);
  border-radius: var(--r-md);
}
.tabs button {
  min-height: 40px;
  border: none;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  font-size: var(--t-sm);
  font-weight: 600;
  transition:
    background var(--dur-1) var(--ease-out),
    color var(--dur-1) var(--ease-out);
}
.tabs button.on {
  background: var(--surface);
  color: var(--ink);
  box-shadow: 0 1px 2px rgba(44, 42, 38, 0.08);
}
@media (prefers-reduced-motion: reduce) {
  .tabs button {
    transition: none;
  }
}
</style>
