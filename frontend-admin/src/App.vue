<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'

import { auth } from './stores/auth'
import { toastState } from './stores/toast'

const route = useRoute()
const router = useRouter()
const showShell = computed(() => auth.isAuthed && route.path !== '/login')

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
      <RouterLink class="nav-link" to="/deals">Споры</RouterLink>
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
