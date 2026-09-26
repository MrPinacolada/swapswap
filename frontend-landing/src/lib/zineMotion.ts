import { onBeforeUnmount, onMounted, type Ref } from 'vue'

/**
 * Движение главной (концепт 2026-09-26): swap-гэг вордмарка, смена карточек в телефоне, бегущие
 * ленты. Всё на Web Animations API — только transform/opacity, композитор, без перерисовки.
 *
 * Правила из макета, которые здесь держатся:
 *  - вне экрана анимации на паузе (IntersectionObserver на секцию), иначе два десятка
 *    бесконечных анимаций жгут батарею телефона, пока человек читает FAQ;
 *  - prefers-reduced-motion — ничего не запускаем, страница статична и целиком видна;
 *  - кривая одна на всё: ease-out-expo, без отскоков.
 */
export const EASE = 'cubic-bezier(0.16, 1, 0.3, 1)'
/** Цикл гэга: слова меняются местами, держат паузу, возвращаются. */
export const GAG_MS = 4200

export function reducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** Слово вордмарка: рывок со скосом на место соседа, пауза, рывок обратно. dir = ±1. */
export function wordFrames(dir: 1 | -1): Keyframe[] {
  return [
    { offset: 0, transform: 'translate(0,0) skewX(0deg)' },
    { offset: 0.1, transform: 'translate(0,0) skewX(0deg)', easing: EASE },
    { offset: 0.15, transform: `translate(${dir * 0.08}em,${dir * 50}%) skewX(${-dir * 9}deg)`, easing: EASE },
    { offset: 0.24, transform: `translate(${dir * 0.16}em,${dir * 100}%) skewX(0deg)` },
    { offset: 0.55, transform: `translate(${dir * 0.16}em,${dir * 100}%) skewX(0deg)`, easing: EASE },
    { offset: 0.6, transform: `translate(${dir * 0.08}em,${dir * 50}%) skewX(${dir * 9}deg)`, easing: EASE },
    { offset: 0.69, transform: 'translate(0,0) skewX(0deg)' },
    { offset: 1, transform: 'translate(0,0) skewX(0deg)' },
  ]
}

/** Весь вордмарк героя качается в такт рывкам. */
export const MARK_FRAMES: Keyframe[] = [
  { offset: 0, transform: 'rotate(0deg)' },
  { offset: 0.1, transform: 'rotate(0deg)', easing: EASE },
  { offset: 0.15, transform: 'rotate(-2.5deg) translateX(-.02em)', easing: EASE },
  { offset: 0.26, transform: 'rotate(0deg)' },
  { offset: 0.55, transform: 'rotate(0deg)', easing: EASE },
  { offset: 0.6, transform: 'rotate(2deg) translateX(.02em)', easing: EASE },
  { offset: 0.71, transform: 'rotate(0deg)' },
  { offset: 1, transform: 'rotate(0deg)' },
]

/** Штрихи скорости слева от вордмарка — вспыхивают на каждом рывке. */
export const LINES_FRAMES: Keyframe[] = [
  { offset: 0, opacity: 0, transform: 'scaleX(0)' },
  { offset: 0.1, opacity: 0, transform: 'scaleX(0)', easing: EASE },
  { offset: 0.13, opacity: 1, transform: 'scaleX(1)' },
  { offset: 0.22, opacity: 0, transform: 'scaleX(1)' },
  { offset: 0.55, opacity: 0, transform: 'scaleX(0)', easing: EASE },
  { offset: 0.58, opacity: 1, transform: 'scaleX(1)' },
  { offset: 0.67, opacity: 0, transform: 'scaleX(1)' },
  { offset: 1, opacity: 0, transform: 'scaleX(1)' },
]

/** Анимации слов одного вордмарка (элементы [data-w="a"] и [data-w="b"] внутри mark). */
export function animateMark(mark: HTMLElement, opts: KeyframeAnimationOptions = {}): Animation[] {
  const out: Animation[] = []
  const o = { duration: GAG_MS, iterations: Infinity, ...opts }
  const a = mark.querySelector<HTMLElement>('[data-w="a"]')
  const b = mark.querySelector<HTMLElement>('[data-w="b"]')
  if (a) out.push(a.animate(wordFrames(1), o))
  if (b) out.push(b.animate(wordFrames(-1), o))
  return out
}

/**
 * Анимации секции живут, пока секция на экране (с запасом 80 px, как в макете).
 *
 * `build` вызывается на mount (или позже, через возвращённый `start`, если секции надо чего-то
 * дождаться — герою, например, конца сплэша). Закончившиеся анимации (гэг героя играет три раза и
 * стоп) не перезапускаются: `play()` трогает только то, что МЫ поставили на паузу.
 */
export function useSectionMotion(
  root: Ref<HTMLElement | null>,
  build: () => Animation[],
  { autostart = true }: { autostart?: boolean } = {},
) {
  let anims: Animation[] = []
  let io: IntersectionObserver | null = null
  let visible = true

  function sync() {
    for (const a of anims) {
      if (visible && a.playState === 'paused') a.play()
      else if (!visible && a.playState === 'running') a.pause()
    }
  }

  function start() {
    if (anims.length || reducedMotion()) return
    anims = build()
    sync()
  }

  onMounted(() => {
    if (root.value && 'IntersectionObserver' in window) {
      io = new IntersectionObserver(
        ([e]) => {
          visible = e.isIntersecting
          sync()
        },
        { rootMargin: '80px 0px' },
      )
      io.observe(root.value)
    }
    if (autostart) start()
  })

  onBeforeUnmount(() => {
    io?.disconnect()
    anims.forEach((a) => a.cancel())
    anims = []
  })

  return { start, animations: () => anims }
}
