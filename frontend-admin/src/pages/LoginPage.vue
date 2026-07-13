<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'

import { auth } from '../stores/auth'
import { toast } from '../stores/toast'

const router = useRouter()
const password = ref('')
const busy = ref(false)

async function submit(): Promise<void> {
  if (!password.value || busy.value) return
  busy.value = true
  try {
    await auth.login(password.value)
    void router.push('/events')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="login">
    <form class="card login-card" @submit.prevent="submit">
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
</style>
