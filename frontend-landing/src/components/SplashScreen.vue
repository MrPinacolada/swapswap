<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

const emit = defineEmits<{ done: [] }>()

// Статичная выдержка, ПОТОМ анимация: swap-гэг, разрез, разъезд.
const SWAP_MS = 900   // swap gag
const SETTLE_MS = 120 // beat after the gag before the cut
const CUT_MS = 220    // cut line draws, then the split begins
const EXIT_MS = 560   // halves part, landing revealed

/**
 * Сколько держать статичный вордмарк перед гэгом — ЗАВИСИТ от того, сколько человек уже ждал
 * (owner-фидбэк 2026-08-22: «лендинг грузится очень долго на медленном инете»).
 *
 * Сплэш — компонент Vue, он появляется только после бандла. На быстрой сети это ~1с от начала
 * загрузки, и секунда выдержки читается как бренд-момент. На 3G бандл приезжает секунд через
 * пять, и те же 2.8 секунды церемонии поверх пятисекундного ожидания — уже не бренд-момент, а
 * издевательство: человек всё это время смотрел на загрузочный кадр из index.html и вордмарк
 * давно рассмотрел.
 *
 * Поэтому выдержка адаптивная: успели быстро — играем целиком, не успели — сразу к делу.
 */
function holdMs(): number {
  const mountedAt = typeof performance !== 'undefined' ? performance.now() : 0
  if (mountedAt > 2500) return 0   // ждали долго — гэг сразу, без паузы
  if (mountedAt > 1200) return 400 // средне — укороченная выдержка
  return 1000
}

const phase = ref<'swap' | 'cut' | 'exit'>('swap')
// Вордмарк виден сразу: верное начертание лежит в index.html инлайн-сабсетом ('SWAP Mark',
// 868 байт на четыре глифа), ждать загрузки шрифта больше нечего. Раньше здесь был гейт с
// таймером на 1200мс, и ровно он показывал системный шрифт на медленной сети.
const ready = ref(true)
const timers: number[] = []
const html = document.documentElement
let prevOverflow = ''
const DELAY_MS = holdMs()

onMounted(() => {
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  prevOverflow = html.style.overflow
  html.style.overflow = 'hidden' // lock scroll under the splash

  const finish = () => {
    html.style.overflow = prevOverflow
    emit('done')
  }

  if (reduce) {
    // No gag/slide — hold the wordmark through the delay, then a quiet crossfade.
    timers.push(window.setTimeout(() => (phase.value = 'exit'), DELAY_MS))
    timers.push(window.setTimeout(finish, DELAY_MS + 320))
    return
  }

  const cutAt = DELAY_MS + SWAP_MS + SETTLE_MS
  timers.push(window.setTimeout(() => (phase.value = 'cut'), cutAt))
  timers.push(window.setTimeout(() => (phase.value = 'exit'), cutAt + CUT_MS))
  timers.push(window.setTimeout(finish, cutAt + CUT_MS + EXIT_MS))
})

onBeforeUnmount(() => {
  timers.forEach(clearTimeout)
  html.style.overflow = prevOverflow // safety restore if torn down early
})
</script>

<template>
  <div class="splash" :class="[`is-${phase}`, { 'is-ready': ready }]" :style="{ '--splash-delay': DELAY_MS + 'ms' }" role="status" aria-label="Загрузка SWAPSWAP">
    <!-- Two doors carrying the hero field; the seam between them is the cut. -->
    <div class="splash__pane splash__pane--top" aria-hidden="true"></div>
    <div class="splash__pane splash__pane--bottom" aria-hidden="true"></div>

    <div class="splash__cut" aria-hidden="true"></div>

    <!-- Wordmark layer sits ABOVE both panes so the swap gag never clips on the seam. -->
    <div class="splash__mark" aria-hidden="true">
      <span class="sw sw--a">SWAP</span>
      <span class="sw sw--b">SWAP</span>
    </div>
  </div>
</template>

<style scoped>
.splash {
  position: fixed;
  inset: 0;
  z-index: 900; /* above header(200) / toast(600) — owns the screen while loading */
  overflow: hidden;
  /* container is transparent; the panes carry the paint that hides the landing */
}

/* ---- Doors. Each clips a full-viewport copy of the hero field, so the two halves
        share ONE continuous background and the seam is invisible until they part. ---- */
.splash__pane {
  position: absolute;
  left: 0;
  right: 0;
  height: 50%;
  overflow: hidden;
  transition: transform var(--dur-3) var(--ease-out);
  will-change: transform;
}
.splash__pane--top { top: 0; }
.splash__pane--bottom { bottom: 0; }
.splash__pane::before {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  height: 100vh; /* full field, positioned so top+bottom line up across the seam */
  background:
    radial-gradient(56% 48% at 76% 38%, color-mix(in srgb, var(--primary-soft) 18%, transparent), transparent 60%),
    var(--bg);
}
.splash__pane--top::before { top: 0; }
.splash__pane--bottom::before { bottom: 0; }

.splash.is-exit .splash__pane--top { transform: translateY(-101%); }
.splash.is-exit .splash__pane--bottom { transform: translateY(101%); }

/* ---- The cut: a thin lit blade drawn across the seam right before the split. ---- */
.splash__cut {
  position: absolute;
  top: 50%;
  left: 50%;
  width: min(74vw, 720px);
  height: 2px;
  transform: translate(-50%, -50%) scaleX(0);
  transform-origin: center;
  background: var(--accent-deep);
  box-shadow: 0 0 14px color-mix(in srgb, var(--accent) 55%, transparent);
  opacity: 0;
  z-index: 3;
  transition: transform 240ms var(--ease-out), opacity 200ms var(--ease-out);
}
.splash.is-cut .splash__cut { transform: translate(-50%, -50%) scaleX(1); opacity: 1; }
.splash.is-exit .splash__cut { transform: translate(-50%, -50%) scaleX(1); opacity: 0; transition: opacity 220ms var(--ease-out); }

/* ---- Wordmark — the hero spine, stacked tight so the cut runs between the two SWAPs. ---- */
.splash__mark {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  z-index: 2;
  pointer-events: none;
  opacity: 0; /* held until the font is loaded (.is-ready) so no fallback glyphs flash */
  transition: opacity 240ms var(--ease-out);
}
.splash.is-ready .splash__mark { opacity: 1; }
.sw {
  display: block;
  /* 'SWAP Mark' — инлайн-сабсет из index.html (4 глифа, 868 байт). Стоит ПЕРВЫМ, чтобы кадр
     сплэша совпал с загрузочным кадром байт-в-байт по начертанию: иначе в момент mount'а Vue
     слово перерисовалось бы другим шрифтом, и подмена стала бы видна. */
  font-family: 'SWAP Mark', var(--font-display);
  font-weight: 800;
  text-transform: uppercase;
  line-height: 0.84;
  letter-spacing: -0.045em;
  font-size: min(clamp(2.8rem, 1rem + 11vw, 9.5rem), 21vh);
  color: var(--ink);
  will-change: transform;
  transition: transform var(--dur-3) var(--ease-out);
}
.sw--b { color: var(--accent-deep); margin-left: 0.16em; }

/* Swap gag — the same trade-places move as the hero, played once. No fill, so it
   reverts to the (identical) base transform and hands off cleanly to the exit transition. */
@keyframes splash-a {
  0%, 18% { transform: translateY(0); }
  50% { transform: translateY(100%); }
  82%, 100% { transform: translateY(0); }
}
@keyframes splash-b {
  0%, 18% { transform: translateY(0); }
  50% { transform: translateY(-100%); }
  82%, 100% { transform: translateY(0); }
}
@media (prefers-reduced-motion: no-preference) {
  .sw--a { animation: splash-a 900ms var(--ease-out) var(--splash-delay); }
  .sw--b { animation: splash-b 900ms var(--ease-out) var(--splash-delay); }
}

/* The split: top SWAP flies up, bottom SWAP flies down, each tracking its door off-screen. */
.splash.is-exit .sw--a { transform: translateY(-54vh); }
.splash.is-exit .sw--b { transform: translateY(54vh); }

/* ---- Reduced motion: no gag, no slide — show the wordmark, then a quiet crossfade. ---- */
@media (prefers-reduced-motion: reduce) {
  .sw--a, .sw--b { animation: none; }
  .splash { transition: opacity 320ms var(--ease-out); }
  .splash.is-exit { opacity: 0; }
  .splash.is-exit .splash__pane--top,
  .splash.is-exit .splash__pane--bottom,
  .splash.is-exit .sw--a,
  .splash.is-exit .sw--b { transform: none; }
}
</style>
