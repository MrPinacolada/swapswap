<script setup lang="ts">
import { ref, watch } from 'vue'
import SwapMark from './SwapMark.vue'
import ArtImage from './ArtImage.vue'
import { useDownload } from '../../lib/useDownload'
import { GAG_MS, LINES_FRAMES, MARK_FRAMES, animateMark, useSectionMotion } from '../../lib/zineMotion'

/**
 * Первый экран главной, Why (концепт 2026-09-26): убеждение, вордмарк со swap-гэгом, «Скачать».
 *
 * Гэг играет три раза и останавливается; наведение мыши на вордмарк проигрывает его заново. Стартует
 * после сплэша (`ready`): под сплэшем первые рывки ушли бы в никуда.
 */
const props = defineProps<{ ready: boolean }>()

const HERO_ITERATIONS = 3
const root = ref<HTMLElement | null>(null)
const markCmp = ref<InstanceType<typeof SwapMark> | null>(null)
const download = useDownload('hero')

const markEl = () => markCmp.value?.$el as HTMLElement | undefined

const motion = useSectionMotion(
  root,
  () => {
    const mark = markEl()
    // На телефоне и планшете вордмарк скрыт (см. стили): крутить невидимое незачем.
    if (!mark || mark.offsetParent === null) return []
    const o = { duration: GAG_MS, iterations: HERO_ITERATIONS }
    const lines = mark.querySelector<HTMLElement>('[data-w="lines"]')
    return [
      mark.animate(MARK_FRAMES, o),
      ...(lines ? [lines.animate(LINES_FRAMES, o)] : []),
      ...animateMark(mark, { iterations: HERO_ITERATIONS }),
    ]
  },
  { autostart: false },
)

watch(
  () => props.ready,
  (r) => {
    if (r) motion.start()
  },
  { immediate: true },
)

/** Повтор гэга по наведению. Посреди рывка не дёргаем; закончился — ещё один проход. */
function replay() {
  const anims = motion.animations()
  if (!anims.length) return
  const d = GAG_MS
  const now = Number(anims[0].currentTime ?? 0)
  const t = (now % d) / d
  if (t > 0.08 && t < 0.72) return
  const done = anims[0].playState === 'finished'
  let at = done ? d * 2.09 : Math.floor(now / d) * d + d * 0.09 + (t > 0.72 ? d : 0)
  // Прыжок за конец последнего прохода просто закончил бы анимацию — играем последний заново.
  if (at >= d * HERO_ITERATIONS) at = d * (HERO_ITERATIONS - 1) + d * 0.09
  for (const a of anims) {
    a.currentTime = at
    if (a.playState === 'finished') a.play()
  }
}
</script>

<template>
  <section id="top" ref="root" class="hh">
    <div class="hh__grid">
      <div class="hh__copy">
        <p class="hh__kicker">Тиндер для твоего гардероба ♥</p>
        <SwapMark ref="markCmp" lines label="SWAP" class="hh__mark" @mouseenter="replay" />
        <h1 class="hh__title">Шкаф полный, а надеть нечего? <span>Свайпни это.</span></h1>
        <p class="hh__lead">
          Шопинг в приложении, которое знает твой вкус. Свайпай, собирай образы до покупки, а то, что
          не носишь, отдавай другим.
        </p>
        <div class="hh__actions">
          <a
            :href="download.href"
            :rel="download.external ? 'noopener' : undefined"
            class="hh__btn"
            @click="download.onClick"
          >Скачать</a>
          <span class="hh__note">Бесплатно · Android и iPhone</span>
        </div>
      </div>
      <div class="hh__art">
        <ArtImage
          name="hero-swap"
          alt="Героиня SWAP меняет местами платье и свитер"
          priority
          position="100% 50%"
          class="hh__img"
        />
      </div>
    </div>
  </section>
</template>

<style scoped>
.hh { scroll-margin-top: 71px; position: relative; overflow: hidden; background: var(--bg); color: var(--ink); }
.hh__grid {
  position: relative;
  max-width: 1320px;
  margin: 0 auto;
  display: flex;
  flex-wrap: wrap;
  align-items: stretch;
  min-height: min(820px, calc(100svh - 71px));
}
.hh__copy {
  flex: 1 1 460px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: clamp(48px, 8vh, 96px) var(--gutter) clamp(56px, 8vh, 96px);
  position: relative;
  z-index: 2;
}
.hh__kicker {
  font-family: var(--font-hand);
  font-size: clamp(22px, 2.2vw, 30px);
  line-height: 1.3;
  color: var(--accent-deep);
  transform: rotate(-2deg);
  transform-origin: left;
}
.hh__mark {
  margin-top: 18px;
  cursor: pointer;
  transform-origin: 30% 60%;
  font-size: clamp(64px, 10.5vw, 168px);
  color: var(--ink);
}
.hh__title {
  margin-top: clamp(28px, 4vh, 44px);
  font-family: var(--font-body);
  font-weight: 700;
  font-size: clamp(30px, 3.3vw, 48px);
  line-height: 1.08;
  letter-spacing: -0.015em;
  max-width: 15ch;
}
.hh__title span { color: var(--accent-deep); }
.hh__lead {
  margin-top: 18px;
  font-size: clamp(17px, 1.3vw, 20px);
  line-height: 1.55;
  color: var(--muted);
  max-width: 38ch;
}
.hh__actions { margin-top: 32px; display: flex; flex-wrap: wrap; align-items: center; gap: 14px 22px; }
.hh__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 56px;
  padding: 0 36px;
  border-radius: var(--r-btn);
  background: var(--btn-bg);
  color: #fff;
  text-decoration: none;
  font-weight: 600;
  font-size: 17px;
  box-shadow: var(--shadow-float);
  transition: background var(--dur-1) var(--ease-out), transform var(--dur-1) var(--ease-out);
}
.hh__btn:hover { background: var(--btn-bg-hover); color: #fff; transform: translateY(-2px); }
.hh__note { font-size: 14px; color: var(--muted); }
/* Текст держит сетку 1320, а картинка выходит за неё вправо до рамки 1480 (owner 2026-09-26):
   до 1480 окна она стоит в край экрана, шире — останавливается на 80 px за сеткой, а не уезжает
   к краю монитора, иначе ломается соосность с шапкой. Уже 1320 отступ нулевой. */
.hh__art {
  flex: 1 1 560px;
  min-width: 0;
  margin-left: auto;
  margin-right: min(0px, (1320px - min(100vw, 1480px)) / 2);
  position: relative;
  min-height: 520px;
}
/* Левый край картинки рваный, как оторванная полоса бумаги. */
.hh__img {
  position: absolute;
  inset: 0;
  clip-path: polygon(
    5% 0, 100% 0, 100% 100%, 3% 100%, 0 96%, 2.5% 91%, 0.5% 86%, 3% 80%, 1% 74%, 4% 68%, 1.5% 62%,
    3.5% 56%, 0 50%, 2.5% 44%, 1% 38%, 4% 32%, 1.5% 26%, 3% 20%, 0.5% 14%, 3.5% 8%, 1.5% 4%
  );
}

/* Телефон и планшет — колонки встают друг под друга (owner 2026-09-26: «неконсистентная каша»).
   Было: большой отступ, рукописная строка, гигантский вордмарк, заголовок, подводка, а картинка
   уезжала под край экрана. Стало: картинка первой, во всю ширину, с рваным НИЗОМ (как края
   остальных секций), под ней текст одним блоком. Вордмарк здесь не рисуем: в шапке тот же SWAP/SWAP
   выше на 60 px, а гэг только что сыграл сплэш. 1019 — там колонки 460 + 560 перестают влезать. */
@media (max-width: 1019px) {
  .hh__grid { flex-direction: column; min-height: 0; }
  .hh__art {
    order: -1;
    flex: none;
    width: 100%;
    margin: 0;
    min-height: 0;
    /* Квадрат на телефоне (мобильный кроп 940×941 виден целиком), на планшете не выше 58 % экрана. */
    height: min(100vw, 58svh);
  }
  .hh__img {
    clip-path: polygon(
      0 0, 100% 0, 100% 95%, 94% 98.5%, 88% 95.5%, 81% 99%, 74% 95%, 67% 98%, 60% 94.5%, 53% 98.5%,
      46% 95%, 39% 99%, 32% 95.5%, 25% 98%, 18% 94.5%, 11% 98.5%, 5% 95.5%, 0 97.5%
    );
  }
  .hh__copy { flex: none; padding: 20px var(--gutter) 44px; }
  .hh__mark { display: none; }
  .hh__title { margin-top: 16px; }
}
/* Узкий телефон: кнопка во всю ширину, подпись под ней. */
@media (max-width: 520px) {
  .hh__actions { flex-direction: column; align-items: stretch; gap: 12px; margin-top: 24px; }
  .hh__note { text-align: center; }
}
</style>
