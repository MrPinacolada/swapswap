<script setup lang="ts">
import { startAuthentication } from '@simplewebauthn/browser'
import { ref } from 'vue'
import { useRouter } from 'vue-router'

import { verifyBegin, verifyFinish } from '../api/passkeys'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'

const router = useRouter()
const password = ref('')
const busy = ref(false)

async function submit(): Promise<void> {
  if (!password.value || busy.value) return
  busy.value = true
  try {
    if (await auth.login(password.value)) void router.push('/events')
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
    void router.push('/events')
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
      <div class="field">
        <label for="pw">Пароль</label>
        <input id="pw" v-model="password" type="password" autocomplete="current-password" />
      </div>
      <button class="btn rose" type="submit" :disabled="busy || !password">
        {{ busy ? 'Вход…' : 'Войти' }}
      </button>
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
        Если обновить страницу, вход начнётся с пароля — подтверждение живёт только в этой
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
  padding: 32px;
}
.brand {
  font-family: var(--font-display);
  font-weight: 800;
  font-size: 24px;
  color: var(--primary-deep);
  letter-spacing: -0.03em;
}
.login-card p {
  margin: 4px 0 22px;
}
.login-card .btn {
  width: 100%;
}
.wide {
  margin-top: 10px;
}
.note {
  margin: 18px 0 0 !important;
  font-size: 12.5px;
  line-height: 1.45;
  color: var(--muted);
}
</style>
