<script setup lang="ts">
import { computed } from 'vue'

import type { FunnelStage } from '../../types'

// D-60: горизонтальная воронка. Ширина — от ПЕРВОЙ ступени (честный per-record dropoff,
// entity-joined по item_id/deal_id — в отличие от агрегатных ratio, у которых свой блок).
// Одна серия, ordered-категории — один цвет на все ступени (dataviz: не ramp по величине).
const props = withDefaults(
  defineProps<{ stages: FunnelStage[]; barColor?: string }>(),
  { barColor: 'var(--primary)' },
)

const base = computed(() => Math.max(props.stages[0]?.count ?? 0, 1))
function pct(stage: FunnelStage): number {
  return Math.round((stage.count / base.value) * 100)
}
</script>

<template>
  <div class="funnel">
    <div v-for="(s, i) in stages" :key="s.key" class="stage" :title="`${s.label}: ${s.count}`">
      <div class="label">
        <span>{{ s.label }}</span>
        <span class="nums">
          <strong>{{ s.count }}</strong>
          <span v-if="i > 0" class="muted"> · {{ pct(s) }}%</span>
        </span>
      </div>
      <div class="track">
        <div
          class="bar"
          :style="{
            transform: `scaleX(${Math.max(pct(s), s.count > 0 ? 3 : 0) / 100})`,
            background: barColor,
          }"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.funnel {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.label {
  display: flex;
  justify-content: space-between;
  gap: var(--s-2);
  font-size: var(--t-sm);
  margin-bottom: 3px;
}
.nums {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.track {
  height: 8px;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  overflow: hidden;
}
.bar {
  height: 100%;
  width: 100%;
  border-radius: var(--r-pill);
  transform-origin: left center;
  transition: transform var(--dur-2) var(--ease-out);
}
@media (prefers-reduced-motion: reduce) {
  .bar {
    transition: none;
  }
}
</style>
