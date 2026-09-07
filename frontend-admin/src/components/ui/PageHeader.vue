<script setup lang="ts">
/** Шапка страницы: заголовок (+ подзаголовок) слева, действия — группой справа. */
defineProps<{ title: string; subtitle?: string }>()
</script>

<template>
  <header class="page-head">
    <div class="ph-text">
      <h1>{{ title }}</h1>
      <p v-if="subtitle" class="ph-sub">{{ subtitle }}</p>
    </div>
    <div v-if="$slots.actions" class="ph-actions">
      <slot name="actions" />
    </div>
  </header>
</template>

<style scoped>
.ph-text {
  display: grid;
  gap: var(--s-1);
  min-width: 0;
}
.ph-sub {
  color: var(--muted);
  font-size: var(--t-sm);
  max-width: 68ch;
  text-wrap: pretty;
}
.ph-actions {
  display: flex;
  align-items: center;
  gap: var(--s-2);
  flex-wrap: wrap;
  min-width: 0;
  max-width: 100%;
}
@media (max-width: 720px) {
  .ph-actions {
    flex-basis: 100%;
  }
}
</style>
