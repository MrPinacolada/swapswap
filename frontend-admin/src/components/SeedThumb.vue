<script setup lang="ts">
import { ref, watch } from 'vue'

// Битая или отсутствующая картинка не должна показываться иконкой сломанного файла: в дев-данных
// часть ключей ведёт в старый бакет, а в проде объект может быть просто удалён. Пустая плашка
// честнее и не притворяется поломкой интерфейса.
const props = defineProps<{ src: string | null }>()
const broken = ref(false)
watch(() => props.src, () => (broken.value = false))
</script>

<template>
  <img v-if="src && !broken" class="thumb" :src="src" alt="" @error="broken = true" />
  <span v-else class="thumb thumb--empty" aria-hidden="true" />
</template>

<style scoped>
.thumb {
  width: 44px;
  height: 44px;
  border-radius: var(--r-sm);
  object-fit: cover;
  display: block;
  flex-shrink: 0;
}
.thumb--empty {
  background: var(--surface-sunk);
}
</style>
