<script setup lang="ts">
import { onMounted, ref } from 'vue'

const props = defineProps<{ tone?: 'accent' | 'green' }>()
const el = ref<HTMLElement | null>(null)
const lit = ref(false)

onMounted(() => {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    lit.value = true
    return
  }
  if (!el.value || !('IntersectionObserver' in window)) {
    lit.value = true
    return
  }
  const io = new IntersectionObserver(
    ([e]) => {
      if (e.isIntersecting) {
        lit.value = true
        io.disconnect()
      }
    },
    { threshold: 0.7 },
  )
  io.observe(el.value)
})
</script>

<template>
  <mark ref="el" class="hl" :class="[{ lit }, `hl--${props.tone ?? 'accent'}`]"><slot /></mark>
</template>

<style scoped>
.hl {
  background-color: transparent; /* reset UA <mark> yellow — the highlight is the image below */
  background-repeat: no-repeat;
  background-position: 0 88%;
  background-size: 0% 36%;
  color: var(--ink);
  padding: 0 0.05em;
  transition: background-size 0.5s var(--ease-out);
  -webkit-box-decoration-break: clone;
  box-decoration-break: clone;
}
.hl--accent { background-image: linear-gradient(var(--accent), var(--accent)); }
.hl--green { background-image: linear-gradient(var(--primary-soft), var(--primary-soft)); }
.hl.lit { background-size: 100% 40%; }
@media (prefers-reduced-motion: reduce) {
  .hl { transition: none; }
}
</style>
