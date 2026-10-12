<script setup lang="ts">
import { computed } from 'vue'
import { STEPS, STEPS_TOTAL, stepTitle } from '../../lib/moodboard/content'

/**
 * Прогресс анкеты: восемь отрезков по шагам, внутри шага «7 из 14», под полосой «ещё
 * примерно N минут». Отрезки, а не одна полоса: шаги очень разной длины (14 направлений против
 * одного экрана фото), и сплошная полоса на направлениях почти стояла бы на месте.
 */
const props = defineProps<{
  /** 1–8, 9 — экран отправки. */
  step: number
  /** Доля пройденного внутри текущего шага, 0–1. */
  fraction: number
  /** «7 из 14» или null, если в шаге один экран. */
  inStep: string | null
  minutes: string | null
}>()

const label = computed(() =>
  props.step > STEPS_TOTAL ? 'Отправка' : `Шаг ${props.step} из ${STEPS_TOTAL} · ${stepTitle(props.step)}`,
)

function fill(n: number): number {
  if (n < props.step) return 1
  if (n > props.step) return 0
  return Math.max(0.08, Math.min(1, props.fraction))
}

const valueNow = computed(() => Math.min(STEPS_TOTAL, props.step - 1 + Math.min(1, props.fraction)))
</script>

<template>
  <div class="prog">
    <div class="prog__top">
      <span class="prog__label">{{ label }}</span>
      <span v-if="inStep" class="prog__in">{{ inStep }}</span>
    </div>
    <div
      class="prog__bar"
      role="progressbar"
      :aria-label="label"
      :aria-valuemin="0"
      :aria-valuemax="STEPS_TOTAL"
      :aria-valuenow="Math.round(valueNow * 10) / 10"
      :aria-valuetext="inStep ? `${label}, ${inStep}` : label"
    >
      <span v-for="s in STEPS" :key="s.n" class="prog__seg">
        <span class="prog__fill" :style="{ transform: `scaleX(${fill(s.n)})` }"></span>
      </span>
    </div>
    <p v-if="minutes" class="prog__min">{{ minutes }}</p>
  </div>
</template>

<style scoped>
.prog {
  display: grid;
  gap: 0.45rem;
}
.prog__top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 1rem;
  font-size: var(--step--1);
  line-height: 1.3;
}
.prog__label {
  font-weight: 600;
  color: var(--ink);
}
.prog__in {
  flex: none;
  font-weight: 600;
  color: var(--primary-deep);
  font-variant-numeric: tabular-nums;
}
.prog__bar {
  display: grid;
  grid-template-columns: repeat(8, minmax(0, 1fr));
  gap: 4px;
}
.prog__seg {
  height: 5px;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  overflow: hidden;
}
.prog__fill {
  display: block;
  height: 100%;
  background: var(--primary-deep);
  transform-origin: left center;
  transition: transform var(--dur-3) var(--ease-out);
}
.prog__min {
  font-size: 0.8rem;
  color: var(--muted);
  line-height: 1.3;
}

@media (prefers-reduced-motion: reduce) {
  .prog__fill {
    transition: none;
  }
}
</style>
