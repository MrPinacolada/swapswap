<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import SwapMark from './SwapMark.vue'
import { animateMark, useSectionMotion } from '../../lib/zineMotion'

/**
 * Две скотч-ленты навстречу под первым экраном (концепт 2026-09-26): розовая с вордмарками и
 * словами, тёмная «ХОЧУ ♥ / МИМО ✕». Декорация, для скринридера скрыта целиком.
 *
 * Скролл разгоняет ленты: скорость прокрутки поднимает playbackRate, и он плавно спадает обратно
 * к 1. Пересчёт идёт в rAF и только пока есть что спадать: в покое не крутится ни один кадр.
 */
const WORDS = ['одежда', 'обувь', 'сумки', 'аксессуары', 'детское', 'даром']
// Половина ленты повторена дважды: сдвиг на -50% возвращает её в ту же картинку без шва.
const half = WORDS.flatMap((w) => [{ mark: true, text: '' }, { mark: false, text: w }])
const strip = [...half, ...half]
const tape = Array.from({ length: 16 }, (_, i) => (i % 2 ? { text: 'МИМО ✕', want: false } : { text: 'ХОЧУ ♥', want: true }))

const root = ref<HTMLElement | null>(null)
const stripEl = ref<HTMLElement | null>(null)
const tapeEl = ref<HTMLElement | null>(null)
let slides: Animation[] = []

useSectionMotion(root, () => {
  const out: Animation[] = []
  stripEl.value?.querySelectorAll<HTMLElement>('.tapes__mark').forEach((m) => out.push(...animateMark(m)))
  if (stripEl.value)
    out.push(stripEl.value.animate([{ transform: 'translateX(0)' }, { transform: 'translateX(-50%)' }], { duration: 38000, iterations: Infinity }))
  if (tapeEl.value)
    out.push(tapeEl.value.animate([{ transform: 'translateX(-50%)' }, { transform: 'translateX(0)' }], { duration: 30000, iterations: Infinity }))
  slides = out.slice(-2)
  return out
})

let boost = 1
let rate = 1
let lastY = 0
let raf = 0

function tick() {
  boost = 1 + (boost - 1) * 0.92
  rate += (boost - rate) * 0.18
  const settled = boost < 1.01 && Math.abs(rate - 1) < 0.01
  if (settled) rate = 1
  slides.forEach((a) => (a.playbackRate = rate))
  raf = settled ? 0 : requestAnimationFrame(tick)
}

function onScroll() {
  const y = window.scrollY
  boost = Math.min(Math.max(boost, 1 + Math.abs(y - lastY) / 5), 9)
  lastY = y
  if (!raf && slides.length) raf = requestAnimationFrame(tick)
}

onMounted(() => {
  lastY = window.scrollY
  window.addEventListener('scroll', onScroll, { passive: true })
})
onBeforeUnmount(() => {
  window.removeEventListener('scroll', onScroll)
  cancelAnimationFrame(raf)
})
</script>

<template>
  <div ref="root" class="tapes" aria-hidden="true">
    <div class="tapes__pink">
      <div ref="stripEl" class="tapes__track tapes__track--pink">
        <template v-for="(s, i) in strip" :key="i">
          <SwapMark v-if="s.mark" class="tapes__mark" />
          <span v-else class="tapes__word">{{ s.text }}</span>
        </template>
      </div>
    </div>
    <div class="tapes__dark">
      <div ref="tapeEl" class="tapes__track tapes__track--dark">
        <span v-for="(t, i) in tape" :key="i" class="tapes__tag" :class="{ 'tapes__tag--want': t.want }">{{ t.text }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* Ленты шире экрана на 20 px с каждой стороны и повёрнуты. Режем их здесь, а не надеемся на
   overflow у body: на телефоне браузер всё равно раздвигает страницу под самый широкий элемент, и
   вся она съезжала вбок (owner 2026-09-26, iPhone 16). Поля сверху и снизу — место под углы
   повёрнутых лент (на 2560 px угол уходит на ~41 px), отрицательные отступы возвращают раскладку
   как была. Прозрачные поля заходят на соседей — клики сквозь них пропускаем. */
.tapes {
  position: relative;
  overflow: hidden;
  padding-block: 48px;
  margin-block: -48px;
  pointer-events: none;
}
.tapes__pink,
.tapes__dark {
  position: relative;
  overflow: hidden;
  border-block: 3px solid var(--zine-ink);
  margin-inline: -20px;
}
.tapes__pink { background: var(--accent); color: var(--ink); transform: rotate(-1.2deg); margin-top: 18px; z-index: 5; }
.tapes__dark { background: var(--ink); transform: rotate(1.8deg); margin-top: -30px; z-index: 4; }
.tapes__track { display: flex; width: max-content; align-items: center; }
.tapes__track--pink { gap: 36px; padding: 14px 0; }
.tapes__track--dark { gap: 28px; padding: 12px 0; transform: translateX(-50%); }
.tapes__mark { font-size: 30px; color: var(--ink); --mark-b: var(--surface); }
.tapes__word,
.tapes__tag {
  font-family: var(--font-display);
  font-weight: 800;
  letter-spacing: -0.03em;
  white-space: nowrap;
}
.tapes__word { font-size: 30px; }
.tapes__tag { font-size: 24px; color: var(--on-deep); }
.tapes__tag--want { color: var(--accent); }
</style>
