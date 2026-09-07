<script setup lang="ts">
import { computed } from 'vue'

// D-60: рукописный SVG-график (без chart-зависимости — license/вес). Дни по X, значение по Y.
// Одна серия — легенда не нужна (заголовок блока её называет); подписаны только максимум и
// последняя точка, остальное — в title-подсказке точки (dataviz: не число на каждой точке).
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
    <svg :viewBox="`0 0 ${W} ${H}`" preserveAspectRatio="none" role="img" :aria-label="`График по дням, ${points.length} точек`">
      <line :x1="PAD" :x2="W - PAD" :y1="H - PAD" :y2="H - PAD" class="baseline" />
      <polyline
        :points="polyline"
        fill="none"
        :stroke="stroke"
        stroke-width="2"
        stroke-linejoin="round"
        stroke-linecap="round"
        vector-effect="non-scaling-stroke"
      />
      <g v-for="p in scaled" :key="p.day">
        <circle :cx="p.x" :cy="p.y" r="3" :fill="stroke" class="dot" />
        <circle :cx="p.x" :cy="p.y" r="12" fill="transparent" class="hit">
          <title>{{ p.day }}: {{ p.value }}{{ suffix }}</title>
        </circle>
      </g>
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
.baseline {
  stroke: var(--line);
  stroke-width: 1;
  vector-effect: non-scaling-stroke;
}
.hit:hover + .dot,
.hit:hover {
  cursor: default;
}
.value-label {
  font: 700 var(--t-cap) var(--font-body);
  fill: var(--ink);
}
.axis {
  display: flex;
  justify-content: space-between;
  font-size: var(--t-cap);
  font-variant-numeric: tabular-nums;
  margin-top: var(--s-1);
}
.empty-chart {
  padding: var(--s-5) 0;
  text-align: center;
  font-size: var(--t-sm);
}
</style>
