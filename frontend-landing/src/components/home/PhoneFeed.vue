<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import PhIcon from './PhIcon.vue'
import { EASE, GAG_MS, useSectionMotion } from '../../lib/zineMotion'
import dressAvif from '../../assets/deck-dress.avif'
import dressWebp from '../../assets/deck-dress.webp'
import jeansAvif from '../../assets/deck-jeans.avif'
import jeansWebp from '../../assets/deck-jeans.webp'

/**
 * Живая лента в экране нарисованного телефона (первая панель «Как», концепт 2026-09-26).
 * Повторяет мобилку: шапка с «SWAP Shop», карточка с чёрточками фото, цена, Try on, стеклянная
 * полоса снизу, кнопки «мимо / хочу», таб-бар. Карточки меняются местами в такт swap-гэгу.
 *
 * Экран свёрстан в «телефонных» 360×803 и масштабируется под ширину окна в рисунке, чтобы
 * пропорции интерфейса не зависели от ширины панели.
 */
const screen = ref<HTMLElement | null>(null)
const inner = ref<HTMLElement | null>(null)
const cards = ref<HTMLElement | null>(null)
let ro: ResizeObserver | null = null

const deck = [
  { key: 'b', avif: jeansAvif, webp: jeansWebp, title: 'Джинсы прямые', price: '4 590 ₽', dashes: 4 },
  { key: 'a', avif: dressAvif, webp: dressWebp, title: 'Платье миди', price: '7 999 ₽', dashes: 5 },
]

const FRONT = 'translate(0,0) rotate(0deg) scale(1)'
const BACK = 'translate(6%,-3%) rotate(4deg) scale(.94)'
const swapFrames = (from: string, to: string, zFrom: number, zTo: number): Keyframe[] => [
  { offset: 0, transform: from, zIndex: zFrom },
  { offset: 0.1, transform: from, zIndex: zFrom, easing: EASE },
  { offset: 0.24, transform: to, zIndex: zTo },
  { offset: 0.55, transform: to, zIndex: zTo, easing: EASE },
  { offset: 0.69, transform: from, zIndex: zFrom },
  { offset: 1, transform: from, zIndex: zFrom },
]

useSectionMotion(screen, () => {
  const c = cards.value
  const a = c?.querySelector<HTMLElement>('[data-c="a"]')
  const b = c?.querySelector<HTMLElement>('[data-c="b"]')
  const o = { duration: GAG_MS, iterations: Infinity }
  return [
    ...(a ? [a.animate(swapFrames(FRONT, BACK, 2, 1), o)] : []),
    ...(b ? [b.animate(swapFrames(BACK, FRONT, 1, 2), o)] : []),
  ]
})

onMounted(() => {
  const s = screen.value
  const i = inner.value
  if (!s || !i) return
  const fit = () => (i.style.transform = `scale(${s.clientWidth / 360})`)
  fit()
  if ('ResizeObserver' in window) {
    ro = new ResizeObserver(fit)
    ro.observe(s)
  }
})
onBeforeUnmount(() => ro?.disconnect())
</script>

<template>
  <div ref="screen" class="pf" aria-hidden="true">
    <div ref="inner" class="pf__inner">
      <div class="pf__status">
        <span>9:41</span>
        <span class="pf__status-icons"><PhIcon name="cell-signal-full" /><PhIcon name="wifi-high" /><PhIcon name="battery-full" /></span>
      </div>
      <div class="pf__bar">
        <div class="pf__brand">
          <span class="pf__word">SWAP</span><span class="pf__shop">Shop</span>
          <PhIcon name="caret-down" class="pf__caret" />
        </div>
        <PhIcon name="sliders-horizontal" class="pf__filter" />
      </div>
      <div class="pf__deck">
        <div ref="cards" class="pf__cards">
          <div v-for="c in deck" :key="c.key" :data-c="c.key" class="pf__card" :class="`pf__card--${c.key}`">
            <picture class="pf__photo">
              <source type="image/avif" :srcset="c.avif" />
              <img :src="c.webp" alt="" loading="lazy" decoding="async" width="480" height="624" />
            </picture>
            <div class="pf__dashes">
              <span v-for="n in c.dashes" :key="n" :class="{ 'is-on': n === 1 }"></span>
            </div>
            <div class="pf__top">
              <span class="pf__price">{{ c.price }}</span>
              <span class="pf__tryon"><PhIcon name="sparkle" />Try on</span>
            </div>
            <div class="pf__glass">
              <picture class="pf__glass-photo">
                <source type="image/avif" :srcset="c.avif" />
                <img :src="c.webp" alt="" loading="lazy" decoding="async" width="480" height="624" />
              </picture>
              <div class="pf__glass-tint"></div>
            </div>
            <div class="pf__info">
              <span class="pf__store">МАГАЗИН</span>
              <div class="pf__row">
                <span class="pf__title">{{ c.title }}</span>
                <span class="pf__more">Подробнее<PhIcon name="caret-right" /></span>
              </div>
            </div>
          </div>
        </div>
        <div class="pf__actions">
          <span class="pf__skip"><PhIcon name="x" /></span>
          <span class="pf__like"><PhIcon name="heart-fill" /></span>
        </div>
      </div>
      <div class="pf__tabs">
        <div class="pf__tab is-on"><PhIcon name="cards" /><span>Лента</span></div>
        <div class="pf__tab"><PhIcon name="heart" /><span>Избранное</span></div>
        <div class="pf__tab"><PhIcon name="coat-hanger" /><span>Гардероб</span></div>
        <div class="pf__tab"><PhIcon name="user" /><span>Профиль</span></div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* Окно экрана вписано в нарисованный телефон: координаты сняты с иллюстрации panel-phone. */
.pf {
  position: absolute;
  left: 30.7%;
  top: 8.7%;
  width: 32.7%;
  height: 73%;
  transform: rotate(-10deg);
  border-radius: 13px;
  overflow: hidden;
  background: var(--bg);
}
.pf__inner {
  position: absolute;
  left: 0;
  top: 0;
  width: 360px;
  height: 803px;
  transform-origin: 0 0;
  display: flex;
  flex-direction: column;
  background: var(--bg);
  color: var(--ink);
  font-family: var(--font-body);
  line-height: 1.2;
}
.pf__status {
  height: 30px;
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 22px;
  font-size: 13px;
  font-weight: 600;
}
.pf__status-icons { display: flex; gap: 5px; font-size: 14px; }
.pf__bar { height: 56px; flex: none; display: flex; align-items: center; justify-content: space-between; padding: 0 18px; }
.pf__brand { display: flex; align-items: center; gap: 6px; }
.pf__word { font-family: var(--font-display); font-weight: 800; font-size: 21px; line-height: 26px; letter-spacing: -0.6px; }
.pf__shop {
  transform: translateY(-3px);
  background: var(--btn-bg);
  border-radius: 5px;
  padding: 0 7px;
  font-family: var(--font-display);
  font-weight: 800;
  font-size: 13px;
  line-height: 18px;
  color: #fff;
}
.pf__caret { font-size: 16px; color: var(--muted); }
.pf__filter { font-size: 24px; }
.pf__deck { position: relative; flex: 1; margin: 4px 12px 44px; }
.pf__cards { position: absolute; inset: 0; }
.pf__card {
  position: absolute;
  inset: 0;
  border-radius: 24px;
  overflow: hidden;
  background: var(--surface);
  box-shadow: 0 10px 30px -12px rgba(44, 42, 38, 0.3);
}
.pf__card--a { z-index: 2; }
.pf__card--b { z-index: 1; transform: translate(6%, -3%) rotate(4deg) scale(0.94); }
.pf__photo { position: absolute; inset: 0; }
.pf__photo img { width: 100%; height: 100%; object-fit: cover; object-position: top; }
.pf__dashes { position: absolute; top: 9px; left: 0; right: 0; display: flex; justify-content: center; gap: 5px; }
.pf__dashes span { width: 16px; height: 3px; border-radius: 2px; background: rgba(255, 255, 255, 0.38); }
.pf__dashes span.is-on { background: rgba(255, 255, 255, 0.95); }
.pf__top { position: absolute; top: 22px; left: 14px; right: 14px; display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
.pf__price { background: var(--btn-bg); color: #fff; border-radius: 999px; padding: 6.5px 14px 7.5px; font-weight: 700; font-size: 14px; }
/* Бейдж примерки как в мобилке (TryOnBadge): стекло и радужная кайма. */
.pf__tryon {
  height: 32px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0 13px 0 11px;
  border-radius: 999px;
  border: 1px solid transparent;
  background:
    linear-gradient(rgba(255, 255, 255, 0.62), rgba(255, 255, 255, 0.62)) padding-box,
    linear-gradient(90deg, #3cc9c3, #4fbf6a, #8b5cf6, #e0449b) border-box;
  font-weight: 500;
  font-size: 14px;
  line-height: 18px;
  color: var(--ink);
}
/* Стеклянная полоса: размытая копия нижних 144 px фото (карточка 605 высотой → сдвиг −461). */
.pf__glass {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 144px;
  overflow: hidden;
  -webkit-mask-image: linear-gradient(to bottom, transparent 0, #000 40px);
  mask-image: linear-gradient(to bottom, transparent 0, #000 40px);
}
.pf__glass-photo { position: absolute; left: 0; top: -461px; width: 100%; height: 605px; }
.pf__glass-photo img { width: 100%; height: 100%; object-fit: cover; object-position: top; filter: blur(3px); }
.pf__glass-tint { position: absolute; inset: 0; background: rgba(39, 33, 40, 0.1); }
.pf__info { position: absolute; left: 0; right: 0; bottom: 46px; padding: 0 18px; display: flex; flex-direction: column; }
.pf__store,
.pf__title { text-shadow: 0 1px 6px rgba(0, 0, 0, 0.45); }
.pf__store { font-weight: 600; font-size: 12px; line-height: 15px; letter-spacing: 0.36px; color: rgba(255, 255, 255, 0.82); }
.pf__row { margin-top: 3px; display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.pf__title { min-width: 0; font-weight: 700; font-size: 20px; line-height: 25px; color: #fff; }
.pf__more {
  flex: none;
  height: 32px;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 0 10px;
  border-radius: 999px;
  border: 1.5px solid rgba(255, 255, 255, 0.85);
  color: rgba(255, 255, 255, 0.85);
  font-weight: 600;
  font-size: 12px;
}
.pf__actions { position: absolute; left: 0; right: 0; bottom: -34px; display: flex; justify-content: center; align-items: center; gap: 26px; z-index: 5; }
.pf__skip,
.pf__like { border-radius: 999px; display: grid; place-items: center; }
.pf__skip { width: 62px; height: 62px; background: var(--surface); border: 1.5px solid var(--line); font-size: 28px; box-shadow: 0 10px 24px -12px rgba(124, 51, 80, 0.35); }
.pf__like { width: 68px; height: 68px; background: var(--accent); font-size: 30px; color: #fff; box-shadow: var(--shadow-accent); }
.pf__tabs {
  height: 64px;
  flex: none;
  background: var(--surface);
  border-top: 1px solid var(--line);
  display: flex;
  justify-content: space-around;
  align-items: center;
}
.pf__tab { display: flex; flex-direction: column; align-items: center; gap: 3px; color: var(--muted); font-size: 24px; }
.pf__tab span { font-size: 11px; font-weight: 500; }
.pf__tab.is-on { color: var(--primary-deep); }
.pf__tab.is-on span { font-weight: 600; }
</style>
