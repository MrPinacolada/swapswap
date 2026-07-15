<script setup lang="ts">
import { computed } from 'vue'

// D-60: рукописный SVG-график (без chart-зависимости — license/вес). Дни по X, значение по Y.
const props = withDefaults(
  defineProps<{
    points: { day: string; value: number }[]
    stroke?: string
    /** Подпись значения — например «%». */
    suffix?: string
  }>(),
  { stroke: 'var(--primary)', suffix: '' },
)

const W = 560
const H = 120
const PAD = 8

const scaled = computed(() => {
  const pts = props.points
  if (!pts.length) return []
  const max = Math.max(...pts.map((p) => p.value), 1)
  const stepX = pts.length > 1 ? (W - PAD * 2) / (pts.length - 1) : 0
  return pts.map((p, i) => ({
    x: PAD + i * stepX,
    y: H - PAD - (p.value / max) * (H - PAD * 2),
    ...p,
  }))
})
const polyline = computed(() => scaled.value.map((p) => `${p.x},${p.y}`).join(' '))
const last = computed(() => scaled.value[scaled.value.length - 1] ?? null)
const maxPoint = computed(() =>
  scaled.value.length ? scaled.value.reduce((a, b) => (b.value > a.value ? b : a)) : null,
)
const firstDay = computed(() => props.points[0]?.day.slice(5) ?? '')
const lastDay = computed(() => props.points[props.points.length - 1]?.day.slice(5) ?? '')
</script>

<template>
  <div v-if="!points.length" class="empty-chart muted">Пока нет данных.</div>
  <div v-else class="chart">
    <svg :viewBox="`0 0 ${W} ${H}`" preserveAspectRatio="none" role="img">
      <polyline
        :points="polyline"
        fill="none"
        :stroke="stroke"
        stroke-width="2.5"
        stroke-linejoin="round"
        stroke-linecap="round"
      />
      <circle v-for="p in scaled" :key="p.day" :cx="p.x" :cy="p.y" r="3" :fill="stroke" />
      <text
        v-if="maxPoint"
        :x="Math.min(Math.max(maxPoint.x, 24), W - 24)"
        :y="Math.max(maxPoint.y - 8, 12)"
        text-anchor="middle"
        class="value-label"
      >
        {{ maxPoint.value }}{{ suffix }}
      </text>
    </svg>
    <div class="axis muted">
      <span>{{ firstDay }}</span>
      <span v-if="last">{{ last.value }}{{ suffix }} · {{ lastDay }}</span>
    </div>
  </div>
</template>

<style scoped>
.chart svg {
  width: 100%;
  height: 120px;
  display: block;
}
.value-label {
  font: 700 12px var(--font-body);
  fill: var(--ink);
}
.axis {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  margin-top: 4px;
}
.empty-chart {
  padding: 24px 0;
  text-align: center;
  font-size: 13px;
}
</style>
