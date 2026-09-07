<script setup lang="ts">
/**
 * Одна строка фильтров над всем, что она задаёт (dataviz: не по фильтру на график).
 * Внутрь кладутся `<label class="fld">Подпись <input/></label>` и `<label class="chk">`.
 * Submit — Enter в любом поле или кнопка; текст кнопки — `submitLabel`.
 */
withDefaults(defineProps<{ submitLabel?: string; busy?: boolean }>(), {
  submitLabel: 'Обновить',
  busy: false,
})
const emit = defineEmits<{ submit: [] }>()
</script>

<template>
  <form class="filterbar" @submit.prevent="emit('submit')">
    <slot />
    <div class="filterbar__actions">
      <slot name="actions">
        <button class="btn small" type="submit" :disabled="busy">{{ submitLabel }}</button>
      </slot>
    </div>
  </form>
</template>

<style scoped>
.filterbar {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: var(--s-3) var(--s-4);
}
.filterbar__actions {
  display: flex;
  align-items: center;
  gap: var(--s-2);
  min-height: 34px;
}
.filterbar :deep(.fld) {
  display: flex;
  flex-direction: column;
  gap: var(--s-1);
  font-size: var(--t-cap);
  font-weight: 600;
  color: var(--muted);
}
.filterbar :deep(.fld input),
.filterbar :deep(.fld select) {
  min-height: 34px;
  padding: 6px 10px;
  font-size: 14px;
}
.filterbar :deep(.fld.narrow input) {
  width: 96px;
}
.filterbar :deep(.fld.grow) {
  flex: 1 1 240px;
}
.filterbar :deep(.fld.wide) {
  flex: 1 1 320px;
  max-width: 480px;
}
</style>
