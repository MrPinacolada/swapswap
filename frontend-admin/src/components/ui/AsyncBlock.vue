<script setup lang="ts">
import type { Block } from './contracts'

/**
 * Обёртка блока с независимой загрузкой (useBlock). Четыре состояния:
 *  - данных нет, грузится → скелет (не спиннер посреди контента);
 *  - данных нет, ошибка → карточка с текстом и «Повторить» на месте блока;
 *  - данные есть, грузится → прежний рендер, приглушённый, с полоской сверху (раньше
 *    «Обновить» на странице денег ничего не показывало, и владелец жал второй раз);
 *  - данные есть, ошибка → прежние цифры остаются, над ними строка про неудачу.
 */
withDefaults(
  defineProps<{
    block: Block<unknown>
    /** Форма скелета: ряд плиток, таблица, график или абзац. */
    skeleton?: 'kpi' | 'table' | 'chart' | 'text'
    /** Контекст для плашки «показаны прошлые цифры» (15 M9): селектор снаружи уже показывает
     *  новое значение, а блок — старые данные; без «за август» плашка читается как «всё
     *  нормально, чуть подождать». Пример: «за август 2026». */
    staleLabel?: string
  }>(),
  { skeleton: 'table', staleLabel: undefined },
)
</script>

<template>
  <div v-if="block.data == null && block.loading" class="ab-skeleton" :class="skeleton" aria-busy="true">
    <template v-if="skeleton === 'kpi'">
      <div v-for="i in 4" :key="i" class="card sk-tile">
        <span class="sk sk-cap" /><span class="sk sk-kpi" /><span class="sk sk-line" />
      </div>
    </template>
    <div v-else class="card sk-block">
      <span class="sk sk-h" />
      <template v-if="skeleton === 'chart'"><span class="sk sk-chart" /></template>
      <template v-else-if="skeleton === 'text'"><span class="sk sk-line" /><span class="sk sk-line short" /></template>
      <template v-else>
        <span v-for="i in 4" :key="i" class="sk sk-row" />
      </template>
    </div>
  </div>

  <div v-else-if="block.data == null && block.error" class="card ab-error" role="alert">
    <p class="ab-error__title">Не удалось загрузить</p>
    <p class="ab-error__msg">{{ block.error }}</p>
    <button class="btn small ghost" type="button" @click="block.load()">Повторить</button>
  </div>

  <div
    v-else-if="block.data != null"
    class="ab"
    :class="{ refreshing: block.loading }"
    :aria-busy="block.loading || undefined"
  >
    <p v-if="block.error" class="ab-stale" role="status">
      Обновить не удалось: {{ block.error }}. Показаны прошлые цифры{{ staleLabel ? `, ${staleLabel}` : '' }}.
      <button class="ab-retry" type="button" @click="block.load()">Повторить</button>
    </p>
    <slot />
  </div>
</template>

<style scoped>
.ab {
  position: relative;
  min-width: 0;
  transition: opacity var(--dur-2) var(--ease-out);
}
.ab.refreshing {
  opacity: 0.55;
  pointer-events: none;
}
.ab.refreshing::before {
  content: '';
  position: absolute;
  inset: -6px 0 auto 0;
  height: 2px;
  border-radius: var(--r-pill);
  background: linear-gradient(90deg, transparent, var(--primary), transparent);
  background-size: 40% 100%;
  animation: slide 1s linear infinite;
}
@keyframes slide {
  from {
    background-position: -40% 0;
  }
  to {
    background-position: 140% 0;
  }
}
.ab-stale {
  margin-bottom: var(--s-3);
  padding: var(--s-2) var(--s-3);
  border-radius: var(--r-sm);
  background: var(--warn-tint);
  color: var(--warn);
  font-size: var(--t-sm);
}
.ab-retry {
  background: none;
  border: 0;
  padding: 0;
  margin-left: var(--s-2);
  color: inherit;
  font-weight: 700;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.ab-error {
  display: grid;
  justify-items: start;
  gap: var(--s-2);
  border-color: var(--bad-tint);
}
.ab-error__title {
  font-weight: 700;
  color: var(--bad);
}
.ab-error__msg {
  color: var(--muted);
  font-size: var(--t-sm);
  max-width: 68ch;
}

/* — skeleton — */
.ab-skeleton.kpi {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: var(--s-4);
}
.sk-tile,
.sk-block {
  display: grid;
  gap: var(--s-3);
  align-content: start;
}
.sk {
  display: block;
  border-radius: var(--r-sm);
  background: linear-gradient(90deg, var(--surface-sunk) 25%, var(--line) 50%, var(--surface-sunk) 75%);
  background-size: 200% 100%;
  animation: shimmer 1.4s ease-in-out infinite;
}
.sk-cap {
  height: 12px;
  width: 45%;
}
.sk-kpi {
  height: 32px;
  width: 55%;
}
.sk-line {
  height: 12px;
  width: 80%;
}
.sk-line.short {
  width: 50%;
}
.sk-h {
  height: 16px;
  width: 35%;
}
.sk-row {
  height: 14px;
}
.sk-chart {
  height: 120px;
}
@keyframes shimmer {
  from {
    background-position: 200% 0;
  }
  to {
    background-position: -200% 0;
  }
}
@media (prefers-reduced-motion: reduce) {
  .sk,
  .ab.refreshing::before {
    animation: none;
  }
}
</style>
