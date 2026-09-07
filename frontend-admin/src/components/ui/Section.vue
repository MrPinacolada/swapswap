<script setup lang="ts">
/**
 * Блок страницы с заголовком, телом и пояснялкой снизу. `meta` — мелкая подпись после
 * заголовка («за всё время», «UTC-когорты»). `explain` печатается всегда, не тултипом.
 */
defineProps<{ title: string; explain?: string; meta?: string }>()
</script>

<template>
  <section class="card section">
    <header class="section__head">
      <h2 class="section__title">
        {{ title }}
        <span v-if="meta" class="section__meta">{{ meta }}</span>
      </h2>
      <div v-if="$slots.actions" class="section__actions"><slot name="actions" /></div>
    </header>
    <div class="section__body"><slot /></div>
    <p v-if="explain || $slots.explain" class="hint section__explain">
      <slot name="explain">{{ explain }}</slot>
    </p>
  </section>
</template>

<style scoped>
.section {
  display: flex;
  flex-direction: column;
  gap: var(--s-3);
  min-width: 0;
}
.section__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--s-3);
  flex-wrap: wrap;
}
.section__title {
  font-size: var(--t-h2);
}
.section__meta {
  margin-left: var(--s-1);
  font-size: var(--t-cap);
  font-weight: 400;
  color: var(--muted);
  white-space: nowrap;
}
.section__actions {
  display: flex;
  align-items: center;
  gap: var(--s-2);
}
.section__body {
  min-width: 0;
}
.section__explain {
  padding-top: var(--s-2);
  border-top: 1px solid var(--line);
}
</style>
