<script setup lang="ts">
import { ref, watch } from 'vue'

/**
 * Картинка анкеты из `public/mood-img/` (не `public/mood/`: папка с именем маршрута `/mood` в
 * сборке перехватывает адрес, и nginx по `try_files $uri/` отвечает 403 вместо страницы). Файлы
 * кладёт владелец, и пока их нет, экран обязан выглядеть нормально: на ошибке загрузки тег убирается целиком, родитель узнаёт об этом по
 * `missing` и может перестроиться (карточка без фото, только подпись).
 *
 * На проде отсутствующий файл nginx отдаёт как index.html со статусом 200, и браузер всё равно
 * поднимает `error`: HTML не декодируется как картинка. Так что проверка одна на оба случая.
 */
const props = withDefaults(
  defineProps<{ src: string; alt: string; ratio?: string; eager?: boolean }>(),
  { ratio: '4 / 3', eager: false },
)
const emit = defineEmits<{ missing: []; ready: [] }>()

const broken = ref(false)
watch(
  () => props.src,
  () => {
    broken.value = false
  },
)

function onError() {
  broken.value = true
  emit('missing')
}
</script>

<template>
  <img
    v-if="!broken"
    class="mb-img"
    :src="src"
    :alt="alt"
    :style="{ aspectRatio: ratio }"
    :loading="eager ? 'eager' : 'lazy'"
    decoding="async"
    @load="emit('ready')"
    @error="onError"
  />
</template>
