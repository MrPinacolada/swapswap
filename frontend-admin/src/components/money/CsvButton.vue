<script setup lang="ts">
import { ref } from 'vue'

import { downloadCsv } from '../../lib/money'
import { toast } from '../../stores/toast'

/** Кнопка «Скачать CSV» — одна на каждую вкладку ввода (06 §4). UTF-8 с BOM, `;`, CRLF —
 *  русский Excel открывает двойным кликом, без «импорта». */
const props = defineProps<{ path: string; filename: string }>()
const busy = ref(false)

async function go(): Promise<void> {
  if (busy.value) return
  busy.value = true
  try {
    await downloadCsv(props.path, props.filename)
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <button class="btn small ghost" type="button" :disabled="busy" @click="go">
    {{ busy ? 'Готовим…' : 'Скачать CSV' }}
  </button>
</template>
