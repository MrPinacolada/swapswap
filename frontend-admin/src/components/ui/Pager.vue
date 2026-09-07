<script setup lang="ts">
/** Постраничная навигация каталогов/истории (offset-пагинация, CLAUDE.md §13). */
const props = withDefaults(
  defineProps<{
    page: number
    hasNext: boolean
    hasPrev?: boolean
    /** Всего страниц, если известно — печатается «стр. 2 из 7». */
    pages?: number
    disabled?: boolean
  }>(),
  { hasPrev: undefined, pages: undefined, disabled: false },
)
const emit = defineEmits<{ change: [page: number] }>()

function prevAllowed(): boolean {
  return props.hasPrev ?? props.page > 1
}
</script>

<template>
  <nav class="pager" aria-label="Страницы">
    <button
      class="btn small ghost"
      type="button"
      :disabled="disabled || !prevAllowed()"
      @click="emit('change', page - 1)"
    >
      ← Назад
    </button>
    <span class="pager__pos muted">стр. {{ page }}<template v-if="pages"> из {{ pages }}</template></span>
    <button
      class="btn small ghost"
      type="button"
      :disabled="disabled || !hasNext"
      @click="emit('change', page + 1)"
    >
      Вперёд →
    </button>
  </nav>
</template>

<style scoped>
.pager {
  display: flex;
  align-items: center;
  gap: var(--s-4);
}
.pager__pos {
  font-size: var(--t-sm);
  font-variant-numeric: tabular-nums;
}
</style>
