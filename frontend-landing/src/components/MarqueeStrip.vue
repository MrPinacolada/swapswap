<script setup lang="ts">
defineProps<{ items: string[]; reverse?: boolean; tone?: 'accent' | 'deep' }>()
</script>

<template>
  <div class="marq" :class="[{ 'marq--rev': reverse }, `marq--${tone ?? 'accent'}`]" aria-hidden="true">
    <div class="marq__track">
      <span v-for="(it, i) in [...items, ...items]" :key="i" class="marq__item">
        {{ it }}<span class="marq__sep">/</span>
      </span>
    </div>
  </div>
</template>

<style scoped>
.marq {
  overflow: hidden;
  white-space: nowrap;
  border-block: 1px solid color-mix(in srgb, var(--ink) 12%, transparent);
}
.marq--accent { background: var(--accent); color: var(--on-accent); }
.marq--deep { background: var(--primary-deep); color: var(--on-deep); }
.marq__track {
  display: inline-flex;
  align-items: center;
  padding-block: 0.7rem;
  animation: marq 42s linear infinite;
  will-change: transform;
}
.marq--rev .marq__track { animation-direction: reverse; }
.marq__item {
  font-family: var(--font-display);
  font-weight: 700;
  text-transform: uppercase;
  font-size: clamp(0.8rem, 0.7rem + 0.5vw, 1.05rem);
  letter-spacing: 0.01em;
  display: inline-flex;
  align-items: center;
}
.marq__sep { margin: 0 0.9rem; opacity: 0.55; font-weight: 800; }
@keyframes marq {
  from { transform: translateX(0); }
  to { transform: translateX(-50%); }
}
@media (prefers-reduced-motion: reduce) {
  .marq__track { animation: none; }
}
</style>
