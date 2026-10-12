<script setup lang="ts">
import { COLLAGE_WORDS } from '../../lib/moodboard/content'

/**
 * Коллаж из рваных бумажных обрывков со словами анкеты: лиса, шалфей, кашемир. Это и есть
 * обещание страницы в миниатюре (ранбук собирает мудборд из рваных фрагментов), и он не зависит
 * от картинок, которых пока нет. Чистый декор: скринридеру не читается.
 *
 * Обрывки в потоке (flex-wrap), а не абсолютом: длина слов разная, и на узком экране абсолютные
 * координаты наползали бы друг на друга. Наклон и сдвиг задаёт индекс, порядок стабилен.
 */
withDefaults(defineProps<{ compact?: boolean }>(), { compact: false })

const TONES = ['paper', 'sunk', 'rose', 'deep', 'paper', 'ink', 'sunk', 'rose'] as const
const TILT = [-3, 2.2, -1.4, 3.2, -2.4, 1.6, -3.4, 2.6]
const LIFT = [4, -6, 8, -2, 6, -8, 2, -4]
</script>

<template>
  <div class="col" :class="{ 'col--compact': compact }" aria-hidden="true">
    <!-- Обёртка несёт наклон и тень: clip-path рваного края срезал бы box-shadow самого
         обрывка, а drop-shadow на обёртке ложится уже по рваному контуру. -->
    <span
      v-for="(w, i) in COLLAGE_WORDS"
      :key="w"
      class="col__piece"
      :style="{
        '--tilt': `${TILT[i % TILT.length]}deg`,
        '--lift': `${LIFT[i % LIFT.length]}px`,
        '--i': i,
      }"
      ><span
        class="col__scrap"
        :class="[`col__scrap--${TONES[i % TONES.length]}`, { 'col__scrap--hand': i % 3 === 1 }]"
        >{{ w }}</span
      ></span
    >
  </div>
</template>

<style scoped>
.col {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  align-items: center;
  gap: 0.3rem 0.15rem;
  padding: 0.6rem 0.2rem 0.9rem;
  max-width: 30rem;
  margin-inline: auto;
}
.col--compact {
  max-width: 24rem;
}

.col__piece {
  display: inline-block;
  transform: translateY(var(--lift)) rotate(var(--tilt));
  filter: drop-shadow(0 6px 10px rgba(124, 51, 80, 0.14)) drop-shadow(0 1px 1px rgba(44, 42, 38, 0.08));
}
.col__scrap {
  display: inline-block;
  padding: 0.55em 0.95em 0.6em;
  font-weight: 600;
  font-size: clamp(0.95rem, 0.85rem + 0.6vw, 1.2rem);
  line-height: 1;
  white-space: nowrap;
  /* Рваный край: неровный многоугольник вместо прямоугольника. */
  clip-path: polygon(
    0% 8%, 6% 0%, 14% 5%, 23% 1%, 31% 6%, 42% 0%, 52% 4%, 61% 0%, 72% 5%, 81% 1%, 90% 6%, 100% 2%,
    98% 50%, 100% 94%, 91% 100%, 80% 95%, 69% 100%, 58% 96%, 47% 100%, 36% 95%, 25% 100%, 14% 96%,
    5% 100%, 0% 92%, 2% 50%
  );
}
.col--compact .col__scrap {
  font-size: clamp(0.85rem, 0.8rem + 0.4vw, 1.02rem);
}
.col__scrap--hand {
  font-family: var(--font-hand);
  font-weight: 400;
  font-size: clamp(1.1rem, 1rem + 0.7vw, 1.4rem);
}
.col--compact .col__scrap--hand {
  font-size: clamp(1rem, 0.92rem + 0.5vw, 1.2rem);
}

.col__scrap--paper {
  background: var(--surface);
  color: var(--ink);
}
.col__scrap--sunk {
  background: var(--surface-sunk);
  color: var(--ink);
}
.col__scrap--rose {
  background: var(--accent);
  color: var(--on-accent);
}
.col__scrap--deep {
  background: var(--primary-deep);
  color: var(--on-deep);
}
.col__scrap--ink {
  background: var(--ink);
  color: var(--surface);
}

@media (prefers-reduced-motion: no-preference) {
  .col__piece {
    animation: scrap-in var(--dur-3) var(--ease-out) both;
    animation-delay: calc(var(--i) * 55ms + 80ms);
  }
}
@keyframes scrap-in {
  from {
    opacity: 0;
    transform: translateY(calc(var(--lift) + 14px)) rotate(calc(var(--tilt) * 2.2));
  }
}
</style>
