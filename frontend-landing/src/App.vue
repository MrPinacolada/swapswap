<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import SiteHeader from './components/SiteHeader.vue'
import SiteFooter from './components/SiteFooter.vue'

// Главная SWAP 2.0 (28.10) — лента на весь экран со своим хромом (полоски, вордмарк, кнопка,
// документы в финальной карточке): общие шапка и подвал ей не нужны. Остальные страницы — с общими.
const route = useRoute()
const bare = computed(() => route.meta.chrome === 'feed')
</script>

<template>
  <a href="#main" class="skip-link">К содержимому</a>
  <SiteHeader v-if="!bare" />
  <main id="main">
    <RouterView />
  </main>
  <SiteFooter v-if="!bare" />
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
