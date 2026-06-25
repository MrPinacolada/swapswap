<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { items } from '../data/items'
import MarqueeStrip from './MarqueeStrip.vue'

const marquee = [
  'Хамовники', 'Петроградка', 'Вахитовский', 'Одежда даром', 'Войковская',
  'Обувь', 'Адмиралтейский', 'Сумки', 'Приморский', 'Вторая жизнь вещей',
  'Ново-Савиновский', 'Только свойское', 'Тверской',
]

const canvas = ref<HTMLCanvasElement | null>(null)
let scene: { destroy: () => void } | null = null

onMounted(async () => {
  if (!canvas.value) return
  try {
    const { createCards } = await import('../webgl/cards') // lazy: off the critical path
    scene = createCards(
      canvas.value,
      items.map((i) => i.photo),
    )
  } catch {
    /* no WebGL → wordmark + copy still carry the hero */
  }
})
onBeforeUnmount(() => scene?.destroy())
</script>

<template>
  <section id="top" class="hero">
    <!-- Wordmark = the spine, footer-kindred: giant SWAP/SWAP bleeding off the right.
         Its readable left half carries the 1-1-pause swap gag; the bleeding right half
         sits behind the morphing cards (figure/ground depth, like Points/Safety). -->
    <div class="mark" aria-label="swapswap">
      <span class="mark__w mark__w--a">SWAP</span>
      <span class="mark__w mark__w--b">SWAP</span>
    </div>

    <canvas ref="canvas" class="hero__canvas" aria-hidden="true"></canvas>
    <div class="hero__scrim" aria-hidden="true"></div>

    <span class="eyebrow hero__eyebrow">Гардеробный своп · только одежда</span>

    <div class="hero__body">
      <div class="hero__copy">
        <h1 class="hero__sub">Свайпни лишнее — <em>отдай даром</em></h1>
        <p class="lead hero__lead">
          Лишняя одежда годами пылится в шкафу. Здесь она за вечер находит того, кому нужна — рядом,
          в твоём районе. Москва, СПб, Казань.
        </p>
        <div class="hero__cta">
          <a href="#download" class="btn btn--primary">Скачать приложение</a>
          <p class="hero__micro">Бесплатно · Android · ~50 МБ. <a href="#install">Как установить ↓</a></p>
        </div>
      </div>
    </div>

    <div class="hero__marq"><MarqueeStrip :items="marquee" /></div>
  </section>
</template>

<style scoped>
.hero {
  position: relative;
  isolation: isolate;
  overflow: clip;
  height: 100svh;
  min-height: 640px;
  /* centred content band so the wordmark + cards stay locked together on wide screens */
  --bandX: max(0px, calc((100% - 1320px) / 2));
  background:
    radial-gradient(56% 48% at 76% 38%, color-mix(in srgb, var(--primary-soft) 18%, transparent), transparent 60%),
    var(--bg);
}

/* Cards are the field BEHIND the wordmark; the word stays fully readable in front, the ring
   emerges from behind its right edge (figure/ground, like the white cards on Points/Safety). */
.hero__canvas { position: absolute; inset: 0; width: 100%; height: 100%; z-index: 1; }

/* ---- Wordmark (the spine), upper band ---- */
.mark {
  position: absolute;
  top: clamp(5rem, 12vh, 9rem);
  left: var(--bandX);
  margin: 0;
  padding-inline: var(--gutter);
  width: max-content;
  z-index: 2; /* in front of the cards so letters never get covered */
  pointer-events: none;
}
.mark__w {
  display: block;
  font-family: var(--font-display);
  font-weight: 800;
  text-transform: uppercase;
  line-height: 0.84;
  letter-spacing: -0.045em;
  /* width-driven, but capped by height (17vh/line) so a short laptop can't collide with the copy */
  font-size: min(clamp(3rem, 1rem + 12vw, 11rem), 17vh);
  color: var(--ink);
  will-change: transform;
}
.mark__w--b { color: var(--accent-deep); margin-left: 0.16em; }

/* 1-1-pause swap gag — preserved verbatim. */
@keyframes wm-a {
  0%, 9% { transform: translateY(0); }
  18% { transform: translateY(100%); }
  27%, 100% { transform: translateY(0); }
}
@keyframes wm-b {
  0%, 9% { transform: translateY(0); }
  18% { transform: translateY(-100%); }
  27%, 100% { transform: translateY(0); }
}
@media (prefers-reduced-motion: no-preference) {
  .mark__w--a { animation: wm-a 3s var(--ease-out) infinite; }
  .mark__w--b { animation: wm-b 3s var(--ease-out) infinite; }
}

/* Soft wash so the lower-left copy stays legible over any cards; leaves the upper wordmark untouched. */
.hero__scrim {
  position: absolute;
  inset: 0;
  z-index: 1;
  pointer-events: none;
  background: linear-gradient(to top, var(--bg) 2%, color-mix(in srgb, var(--bg) 55%, transparent) 28%, transparent 52%);
}

.eyebrow.hero__eyebrow {
  position: absolute;
  top: clamp(4.8rem, 10vh, 6rem);
  left: var(--bandX);
  padding-inline: var(--gutter);
  z-index: 3;
}

/* Copy = clearly secondary, lower-left over the scrim. */
.hero__body {
  position: absolute;
  left: var(--bandX);
  right: var(--bandX);
  bottom: clamp(3.4rem, 10vh, 6.5rem);
  padding-inline: var(--gutter);
  z-index: 3;
}
.hero__copy { max-width: 34ch; min-width: 0; }
.hero__sub {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-2);
  line-height: 1.12;
  letter-spacing: -0.01em;
}
.hero__sub em { font-style: normal; color: var(--primary-deep); }
.hero__lead { margin-top: 0.9rem; max-width: 36ch; color: var(--ink); }
.hero__cta { margin-top: 1.4rem; }
.hero__micro { margin-top: 0.7rem; font-size: var(--step--1); color: var(--muted); }

.hero__marq { position: absolute; left: 0; right: 0; bottom: 0; z-index: 4; }

@media (max-width: 880px) {
  .mark { top: clamp(5.6rem, 12vh, 7rem); }
  .mark__w { font-size: clamp(2.7rem, 13vw, 5rem); }
  .hero__copy { max-width: 100%; }
}

/* Short viewports (low laptops, landscape phones): compact the whole hero so the giant
   wordmark and the copy never collide — keep all content, just at smaller scale. */
@media (max-height: 740px) {
  .mark { top: clamp(4rem, 8.5vh, 6rem); }
  .mark__w { font-size: min(clamp(2.6rem, 9vw, 7rem), 13vh); }
  .hero__sub { font-size: var(--step-1); }
  .hero__lead { margin-top: 0.6rem; font-size: var(--step--1); max-width: 44ch; }
  .hero__cta { margin-top: 1rem; }
  .hero__body { bottom: clamp(2.8rem, 7vh, 4.5rem); }
}
</style>
