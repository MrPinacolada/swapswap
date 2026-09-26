<script setup lang="ts">
/**
 * Вордмарк SWAP/SWAP главной: два слова лесенкой, второе со сдвигом 0.16em. Цвета и кегль — от
 * родителя (`color` у слова a, `--mark-b` у слова b, font-size у корня). Анимирует родитель через
 * lib/zineMotion (слова помечены data-w, как в макете), здесь только разметка.
 */
withDefaults(defineProps<{ lines?: boolean; label?: string }>(), { lines: false, label: '' })
</script>

<template>
  <div class="mark" :role="label ? 'img' : undefined" :aria-label="label || undefined" :aria-hidden="label ? undefined : 'true'">
    <span data-w="a" class="mark__w mark__w--a">SWAP</span>
    <span data-w="b" class="mark__w mark__w--b">SWAP</span>
    <span v-if="lines" data-w="lines" class="mark__lines" aria-hidden="true">
      <span></span><span></span><span></span>
    </span>
  </div>
</template>

<style scoped>
.mark {
  position: relative;
  width: max-content;
  max-width: 100%;
  font-family: var(--font-display);
  font-weight: 800;
  line-height: 0.84;
  letter-spacing: -0.045em;
}
.mark__w { display: block; position: relative; will-change: transform; }
.mark__w--a { z-index: 2; }
.mark__w--b { z-index: 1; margin-left: 0.16em; color: var(--mark-b, var(--accent-deep)); }
/* Штрихи скорости: слева от слов, видны только во время рывка (opacity 0 в покое). */
.mark__lines {
  position: absolute;
  left: -0.6em;
  top: 20%;
  width: 0.45em;
  height: 60%;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  align-items: flex-end;
  opacity: 0;
  transform: scaleX(0);
  transform-origin: right;
  z-index: 3;
}
.mark__lines span { display: block; height: 0.05em; border-radius: 0.03em; background: var(--ink); }
.mark__lines span:nth-child(1) { width: 100%; }
.mark__lines span:nth-child(2) { width: 65%; background: var(--accent-deep); }
.mark__lines span:nth-child(3) { width: 85%; }
</style>
