<script setup lang="ts">
import { SOCIALS } from '../data/socials'

/**
 * Соцсети с логотипами (owner 2026-08-27) — один компонент на оба места:
 * футер (`labels` — чип с глифом + подпись) и шапка (`icons` — только чипы, компактнее).
 *
 * Глифы нарисованы инлайном под currentColor: внешние спрайты/CDN лендингу ни к чему, а
 * три пути дешевле шрифт-иконок. VK набран текстом в чипе — это монограмма в нашем стиле,
 * а не попытка перерисовать чужой логотип по памяти.
 */
const props = withDefaults(defineProps<{ variant?: 'labels' | 'icons' }>(), {
  variant: 'labels',
})
</script>

<template>
  <nav class="soc" :class="`soc--${props.variant}`" aria-label="Мы в соцсетях">
    <a
      v-for="s in SOCIALS"
      :key="s.id"
      :href="s.url"
      class="soc__item"
      target="_blank"
      rel="noopener noreferrer"
      :aria-label="s.label"
    >
      <span class="soc__chip" aria-hidden="true">
        <svg v-if="s.id === 'tg'" viewBox="0 0 24 24" class="soc__glyph" fill="currentColor">
          <path
            d="M21.6 3.3 2.9 10.6c-1.1.44-1.05 1.55.08 1.9l4.55 1.42 1.72 5.27c.3.92 1.35 1.13 1.98.4l2.32-2.66 4.6 3.4c.83.6 1.9.16 2.12-.87l2.97-14.3c.24-1.15-.83-2.05-1.66-1.86ZM8.6 13.2l8.9-5.55c.42-.26.85.3.5.63l-7.3 6.6-.28 3.1-1.82-4.78Z"
          />
        </svg>
        <svg v-else-if="s.id === 'ig'" viewBox="0 0 24 24" class="soc__glyph" fill="none">
          <rect x="3.5" y="3.5" width="17" height="17" rx="5" stroke="currentColor" stroke-width="1.9" />
          <circle cx="12" cy="12" r="4.1" stroke="currentColor" stroke-width="1.9" />
          <circle cx="16.9" cy="7.1" r="1.25" fill="currentColor" />
        </svg>
        <span v-else class="soc__vk">VK</span>
      </span>
      <span v-if="props.variant === 'labels'" class="soc__label"
        >{{ s.label }}<sup v-if="s.mark" class="soc__mark">{{ s.mark }}</sup></span
      >
    </a>
  </nav>
</template>

<style scoped>
.soc { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 1.4rem; }
.soc--icons { gap: 0.5rem; }
.soc__item {
  display: inline-flex;
  align-items: center;
  gap: 0.55rem;
  color: var(--ink);
  text-decoration: none;
  font-weight: 500;
  font-size: var(--step--1);
  transition: color var(--dur-1) var(--ease-out);
}
.soc__chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: var(--r-sm);
  background: color-mix(in srgb, var(--ink) 6%, transparent);
  border: 1px solid color-mix(in srgb, var(--line) 80%, transparent);
  transition:
    background var(--dur-1) var(--ease-out),
    border-color var(--dur-1) var(--ease-out);
}
.soc--icons .soc__chip { width: 30px; height: 30px; }
.soc__glyph { width: 18px; height: 18px; }
.soc--icons .soc__glyph { width: 16px; height: 16px; }
.soc__vk {
  font-family: var(--font-display);
  font-weight: 800;
  font-size: 11px;
  letter-spacing: -0.02em;
  line-height: 1;
}
.soc--icons .soc__vk { font-size: 10px; }
.soc__mark { color: var(--muted); font-size: 0.72em; margin-left: 1px; }
.soc__item:hover { color: var(--primary-deep); }
.soc__item:hover .soc__chip {
  background: color-mix(in srgb, var(--primary-deep) 10%, transparent);
  border-color: color-mix(in srgb, var(--primary-deep) 35%, transparent);
}
</style>
