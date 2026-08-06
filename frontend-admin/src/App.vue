<script setup lang="ts">
import { computed, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'

import { auth } from './stores/auth'
import { toastState } from './stores/toast'

const route = useRoute()
const router = useRouter()
const showShell = computed(() => auth.isAuthed && route.path !== '/login')

// QS-M17 (B-65): a mid-session 401 (12h token expiry) calls auth.logout() from the api client, which
// nulls the token but triggers no navigation — router.beforeEach only fires on a route change, so the
// shell just unmounts and leaves the moderator on a chrome-less dead-end. Drive the redirect here.
watch(
  () => auth.isAuthed,
  (authed) => {
    if (!authed && route.path !== '/login') void router.push('/login')
  },
)

function logout(): void {
  auth.logout()
  void router.push('/login')
}
</script>

<template>
  <div v-if="showShell" class="shell">
    <nav class="sidebar">
      <div class="brand">SWAP · CRM</div>
      <RouterLink class="nav-link" to="/events">Эвенты</RouterLink>
      <RouterLink class="nav-link" to="/moderation">Модерация вещей</RouterLink>
      <RouterLink class="nav-link" to="/neuro-audit">Вердикты нейронки</RouterLink>
      <RouterLink class="nav-link" to="/deals">Споры</RouterLink>
      <RouterLink class="nav-link" to="/user-reports">Жалобы</RouterLink>
      <RouterLink class="nav-link" to="/feedback">Обратная связь</RouterLink>
      <RouterLink class="nav-link" to="/pickup-requests">Заявки на вывоз</RouterLink>
      <RouterLink class="nav-link" to="/analytics">Аналитика</RouterLink>
      <div class="nav-spacer" />
      <button type="button" class="nav-link logout" @click="logout">Выйти</button>
    </nav>
    <main class="main"><RouterView /></main>
  </div>
  <RouterView v-else />

  <div v-if="toastState.message" :key="toastState.key" class="toast" :class="{ err: toastState.err }">
    {{ toastState.message }}
  </div>
</template>

<style scoped>
.logout {
  background: none;
  border: none;
  text-align: left;
  font: inherit;
}
</style>
