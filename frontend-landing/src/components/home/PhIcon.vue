<script setup lang="ts">
import { PH, type PhName } from './phosphor'

// Иконка Phosphor под currentColor; размер — через font-size родителя (1em), как у веб-шрифта
// иконок в макете.
defineProps<{ name: PhName }>()
</script>

<template>
  <!-- eslint-disable-next-line vue/no-v-html — пути статичные, из phosphor.ts -->
  <svg class="ph" viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false" v-html="PH[name]" />
</template>

<style scoped>
.ph { display: inline-block; width: 1em; height: 1em; flex: none; vertical-align: -0.125em; }
</style>
