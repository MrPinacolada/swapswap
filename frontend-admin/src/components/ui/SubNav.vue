<script setup lang="ts">
import { RouterLink, useRoute } from 'vue-router'

import type { SubNavItem } from './contracts'

/**
 * Навигация внутри раздела: Обзор · Себестоимость · Образы дня · Сырые события. Пункты с `to`
 * — ссылки (активен при точном совпадении пути), без `to` — переключатели `modelValue`
 * (вкладки внутри одной страницы, как в «Деньгах» FE-M). Сегментный контрол, а не три
 * призрачные кнопки: он читается как «где я сейчас», а не как «куда ещё можно уйти».
 */
const props = defineProps<{ items: SubNavItem[]; modelValue?: string; ariaLabel?: string }>()
const emit = defineEmits<{ 'update:modelValue': [key: string] }>()
const route = useRoute()

function isActive(item: SubNavItem): boolean {
  if (item.to) return route.path === item.to
  return props.modelValue === item.key
}
</script>

<template>
  <nav class="subnav" :aria-label="ariaLabel ?? 'Разделы'">
    <template v-for="item in items" :key="item.key">
      <RouterLink
        v-if="item.to"
        :to="item.to"
        class="subnav__item"
        :class="{ active: isActive(item) }"
        :aria-current="isActive(item) ? 'page' : undefined"
      >
        <span>{{ item.label }}</span>
        <span v-if="item.badge != null && item.badge !== 0" class="subnav__badge">{{ item.badge }}</span>
      </RouterLink>
      <button
        v-else
        type="button"
        class="subnav__item"
        :class="{ active: isActive(item) }"
        :aria-pressed="isActive(item)"
        @click="emit('update:modelValue', item.key)"
      >
        <span>{{ item.label }}</span>
        <span v-if="item.badge != null && item.badge !== 0" class="subnav__badge">{{ item.badge }}</span>
      </button>
    </template>
  </nav>
</template>

<style scoped>
.subnav {
  display: flex;
  gap: 2px;
  padding: 3px;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  max-width: 100%;
  width: max-content;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  scrollbar-width: none;
}
.subnav::-webkit-scrollbar {
  display: none;
}
.subnav__item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
  padding: 0 14px;
  border: 0;
  border-radius: var(--r-pill);
  background: transparent;
  color: var(--muted);
  font-size: var(--t-sm);
  font-weight: 600;
  white-space: nowrap;
  text-decoration: none;
  transition:
    background-color var(--dur-1) var(--ease-out),
    color var(--dur-1) var(--ease-out);
}
.subnav__item:hover {
  color: var(--ink);
}
.subnav__item.active {
  background: var(--surface);
  color: var(--ink);
  box-shadow: var(--shadow-card);
}
.subnav__badge {
  min-width: 18px;
  padding: 0 6px;
  border-radius: var(--r-pill);
  background: var(--accent-tint);
  color: var(--accent-deep);
  font-size: 11px;
  line-height: 18px;
  text-align: center;
}
@media (max-width: 720px) {
  .subnav {
    width: 100%;
  }
  /* Тач-таргет (15 H5): 34px → 40px на телефоне. */
  .subnav__item {
    min-height: 40px;
  }
}
</style>
