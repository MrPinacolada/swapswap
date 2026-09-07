<script setup lang="ts">
/** Пустое состояние, которое объясняет, почему пусто и что сделать (слот — действие). */
defineProps<{ text: string; hint?: string }>()
</script>

<template>
  <div class="card es">
    <p class="es__text">{{ text }}</p>
    <p v-if="hint" class="hint es__hint">{{ hint }}</p>
    <div v-if="$slots.default" class="es__action"><slot /></div>
  </div>
</template>

<style scoped>
.es {
  display: grid;
  justify-items: center;
  gap: var(--s-2);
  padding: var(--s-6) var(--s-4);
  text-align: center;
}
.es__text {
  color: var(--ink);
  font-weight: 600;
}
.es__hint {
  text-align: center;
}
.es__action {
  margin-top: var(--s-2);
}
</style>
