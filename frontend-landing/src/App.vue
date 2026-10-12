<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import SiteHeader from './components/SiteHeader.vue'
import SiteFooter from './components/SiteFooter.vue'
import HomeHeader from './components/home/HomeHeader.vue'
import HomeFooter from './components/home/HomeFooter.vue'

// Главная (концепт 2026-09-26) носит свои шапку и подвал: рваный край и тёмный комикс-подвал.
// Остальные страницы, включая прежнюю главную на /darom, — с общими, как были.
const route = useRoute()
const zine = computed(() => route.meta.chrome === 'zine')
// Сфокусированные потоки (анкета /mood): шапка общая, подвала нет, реквизиты внутри страницы.
const focus = computed(() => route.meta.chrome === 'focus')
</script>

<template>
  <a href="#main" class="skip-link">К содержимому</a>
  <HomeHeader v-if="zine" />
  <SiteHeader v-else />
  <main id="main">
    <RouterView />
  </main>
  <HomeFooter v-if="zine" />
  <SiteFooter v-else-if="!focus" />
</template>

<style scoped>
.skip-link {
  position: absolute;
  left: -9999px;
  top: 0;
  background: var(--primary-deep);
  color: #fff;
  padding: 0.6rem 1rem;
  border-radius: 0 0 var(--r-sm) 0;
  z-index: var(--z-toast);
}
.skip-link:focus { left: 0; }
</style>
