<script setup lang="ts">
import type { Tone } from './contracts'

/**
 * Плитка с одной цифрой. `hero` — метрика №1 страницы (крупнее, ровно одна на экран);
 * `flat` — без рамки, для рядов внутри Section; `wide` — две колонки сетки (график внутри).
 * Цифра — Golos 700 с пропорциональными цифрами (не Unbounded, не tabular: это данные, а не
 * вордмарк). Тон красит цифру и ставит точку у подписи; порог всегда объяснён в `explain`,
 * чтобы цвет не был единственным носителем смысла.
 */
withDefaults(
  defineProps<{
    label: string
    value: string | number
    sub?: string
    tone?: Tone
    explain?: string
    hero?: boolean
    flat?: boolean
    wide?: boolean
  }>(),
  { sub: undefined, tone: undefined, explain: undefined, hero: false, flat: false, wide: false },
)
</script>

<template>
  <article class="stat" :class="[tone && `tone-${tone}`, { hero, flat, wide, card: !flat }]">
    <div class="stat__label">
      <span v-if="tone" class="stat__dot" aria-hidden="true" />
      {{ label }}
    </div>
    <div class="stat__value">{{ tone === 'na' ? '—' : value }}</div>
    <div v-if="sub || $slots.sub" class="stat__sub"><slot name="sub">{{ sub }}</slot></div>
    <div v-if="$slots.default" class="stat__body"><slot /></div>
    <p v-if="explain || $slots.explain" class="hint stat__explain"><slot name="explain">{{ explain }}</slot></p>
  </article>
</template>

<style scoped>
.stat {
  display: flex;
  flex-direction: column;
  gap: var(--s-1);
  min-width: 0;
}
.stat.card {
  padding: var(--s-4) 18px;
}
.stat.flat {
  padding: 0;
}
.stat.wide {
  grid-column: span 2;
}
.stat__label {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--t-cap);
  font-weight: 700;
  color: var(--muted);
}
.stat__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--muted);
  flex: none;
}
.stat__value {
  font-size: var(--t-kpi);
  font-weight: 700;
  line-height: 1.1;
  letter-spacing: -0.02em;
  color: var(--ink);
  overflow-wrap: anywhere;
}
.stat.hero .stat__value {
  font-size: var(--t-kpi-hero);
  letter-spacing: -0.03em;
}
.stat.flat .stat__value {
  font-size: 26px;
}
.stat__sub {
  font-size: var(--t-sm);
  color: var(--muted);
}
.stat__body {
  margin-top: var(--s-2);
}
.stat__explain {
  margin-top: var(--s-2);
  padding-top: var(--s-2);
  border-top: 1px solid var(--line);
}
.stat.flat .stat__explain {
  border-top: 0;
  padding-top: 0;
}
.tone-ok .stat__value,
.tone-ok .stat__dot {
  color: var(--ok);
  background-color: var(--ok);
}
.tone-warn .stat__value,
.tone-warn .stat__dot {
  color: var(--warn);
  background-color: var(--warn);
}
.tone-bad .stat__value,
.tone-bad .stat__dot {
  color: var(--bad);
  background-color: var(--bad);
}
.tone-na .stat__value {
  color: var(--muted);
}
.tone-ok .stat__value,
.tone-warn .stat__value,
.tone-bad .stat__value {
  background-color: transparent;
}
@media (max-width: 720px) {
  .stat.wide {
    grid-column: auto;
  }
  .stat.hero .stat__value {
    font-size: var(--t-kpi);
  }
}
</style>
