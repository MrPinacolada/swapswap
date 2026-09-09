<script setup lang="ts">
import { items } from '../data/items'
import { MARQUEE_WORDS } from '../data/marquee'
import HeroRibbon from './HeroRibbon.vue'
import MarqueeStrip from './MarqueeStrip.vue'
// «и iPhone» показываем ТОЛЬКО когда ссылка на App Store реально прописана (VITE_APP_STORE_URL).
// Иначе строка обещала бы то, чего на странице нет: ниже в этом случае стоит «Скоро в App Store».
import { APP_STORE_READY } from '../lib/stores'

// Слова ленты — общий модуль с футерной MarqueeStrip (owner 2026-07-19: наборы не должны
// разъезжаться), история выбора слов — в data/marquee.ts.
const marquee = MARQUEE_WORDS
</script>

<template>
  <section id="top" class="hero">
    <div class="hero__ribbon"><HeroRibbon :items="items" /></div>
    <div class="hero__scrim" aria-hidden="true"></div>

    <!-- eyebrow + giant wordmark + copy grouped as one vertically-centred block (no top/bottom split). -->
    <div class="hero__content">
      <!-- Owner 2026-08-27: хвост «— бесплатное приложение для обмена одеждой» срезан — eyebrow
           это крючок, а не описание; «бесплатно» уже стоит в микрокопии под кнопкой, SEO-запрос
           несут <title> и H1. -->
      <span class="eyebrow hero__eyebrow">Тиндер для твоего гардероба</span>

      <div class="mark" aria-label="swapswap">
        <span class="mark__w mark__w--a">SWAP</span>
        <span class="mark__w mark__w--b">SWAP</span>
      </div>

      <div class="hero__copy">
        <!-- H1 ведёт ключом «отдай … даром» (SEO-гейт); вторая нога — «забери» (owner 2026-07-17:
             баланс отдачи и находки). Полный запрос «отдать вещи даром» несёт <title>. -->
        <h1 class="hero__sub">Отдай, что <em>не носишь</em> Забери, <em>что понравится</em></h1>
        <!-- Тиндер-мотив: сетап в eyebrow, панчлайн «никаких свиданий» здесь — само слово
             «Тиндер» в лиде больше не повторяется (чище и по ритму, и по legal). Города — SEO-якорь,
             короткой строкой, чтобы влезали в 36ch без сироты. nbsp клеит предлоги (рус. типографика),
             .nb держит «Санкт-Петербург» от разрыва по дефису. -->
        <p class="lead hero__lead">
         Разбери шкаф - и собери новый образ, ничего не покупая.
        </p>
        <div class="hero__cta">
          <a href="#download" class="btn btn--primary">Скачать приложение</a>
          <p class="hero__micro">
            Бесплатно · Android<template v-if="APP_STORE_READY"> и iPhone</template>.
            <a href="#install">Как установить ↓</a>
          </p>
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

/* Ambient card ribbon — a peek into the feed. RIGHT band, mid-height strip, behind the wordmark
   (z1); the word stays fully readable in front (z2). Its own mask fades the left edge toward the
   wordmark so it recedes rather than butting a hard edge. */
.hero__ribbon {
  position: absolute;
  z-index: 1;
  top: 50%;
  right: 0;
  left: 42%;
  height: min(58vh, 560px);
  transform: translateY(-50%);
}
.hero__scrim {
  position: absolute;
  inset: 0;
  z-index: 1;
  pointer-events: none;
  background: linear-gradient(to top, var(--bg) 2%, color-mix(in srgb, var(--bg) 55%, transparent) 26%, transparent 50%);
}

/* The whole left block, centred vertically — eyebrow, wordmark and copy sit close together. */
.hero__content {
  position: absolute;
  top: 50%;
  left: var(--bandX);
  right: var(--bandX);
  transform: translateY(-50%);
  padding-inline: var(--gutter);
  z-index: 2;
}
.eyebrow.hero__eyebrow { display: inline-block; }

/* ---- Wordmark (the spine) ---- */
.mark { margin: clamp(0.7rem, 2vh, 1.3rem) 0 0; width: max-content; pointer-events: none; }
.mark__w {
  display: block;
  font-family: var(--font-display);
  font-weight: 800;
  text-transform: uppercase;
  line-height: 0.84;
  letter-spacing: -0.045em;
  /* width-driven, capped by height so a short laptop can't collide with the copy */
  font-size: min(clamp(3rem, 1rem + 12vw, 11rem), 15.5vh);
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

/* Copy = secondary, sits right under the wordmark. */
.hero__copy { margin-top: clamp(1.4rem, 3.5vh, 2.6rem); max-width: 34ch; min-width: 0; }
.hero__sub {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-2);
  line-height: 1.12;
  letter-spacing: -0.01em;
}
.hero__sub em { font-style: normal; color: var(--primary-deep); }
.hero__lead { margin-top: 0.9rem; max-width: 36ch; color: var(--ink); text-wrap: pretty; }
.hero__lead .nb { white-space: nowrap; }
.hero__cta { margin-top: 1.4rem; }
.hero__micro { margin-top: 0.7rem; font-size: var(--step--1); color: var(--muted); }

.hero__marq { position: absolute; left: 0; right: 0; bottom: 0; z-index: 4; }

@media (max-width: 880px) {
  .mark__w { font-size: clamp(2.7rem, 13vw, 5rem); }
  .hero__copy { max-width: 100%; }
  /* На узком экране блоки не накладываются, а идут потоком — колонкой. Раньше и текст, и лента
     были position:absolute с фиксированными отступами, поэтому на длинной копии они наезжали
     друг на друга: микро-строка под кнопкой ложилась поверх карточек (owner 2026-08-02).
     Абсолютным позиционированием высоту контента не измерить, поэтому лечится только потоком. */
  .hero {
    height: auto;
    min-height: 100svh;
    display: flex;
    flex-direction: column;
  }
  .hero__content {
    position: static;
    order: 1;
    top: auto;
    transform: none;
    padding-top: clamp(64px, 10vh, 112px);
  }
  .hero__ribbon {
    position: static;
    order: 2;
    top: auto;
    bottom: auto;
    left: auto;
    right: auto;
    height: clamp(178px, 28vh, 240px);
    margin-top: clamp(16px, 3vh, 32px);
    transform: none;
  }
  /* Скрим гасил ленту ПОД текстом; в потоке они не перекрываются, и он только мутит кадры. */
  .hero__scrim { display: none; }
  /* Маркиза прижимается к низу экрана, но уже как элемент потока — на длинной копии она
     уезжает вниз вместе с содержимым, а не режет его. */
  .hero__marq { position: static; order: 3; margin-top: auto; }
}

/* Short viewports: compact the block so the centred group never collides with the marquee. */
@media (max-height: 740px) {
  .mark__w { font-size: min(clamp(2.6rem, 9vw, 7rem), 13vh); }
  .mark { margin-top: 0.5rem; }
  .hero__sub { font-size: var(--step-1); }
  .hero__lead { margin-top: 0.6rem; font-size: var(--step--1); max-width: 44ch; }
  .hero__cta { margin-top: 1rem; }
  .hero__copy { margin-top: 1rem; }
}
</style>
