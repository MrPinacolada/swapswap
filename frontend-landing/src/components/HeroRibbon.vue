<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import type { Item } from '../data/items'
import { pointsLabel } from '../lib/format'

// Ambient hero ribbon: real garment cards scroll right→left in an endless loop; every so often the
// belt eases to a stop, the card in the centre grows a touch, then shrinks back and the belt resumes
// (owner spec). Edges dissolve to transparent via a mask. Decorative → aria-hidden.
// Motion thresholds are the ux-researcher gate's (B-26): zoom ≤1.10×, pulse every 8-14s randomised,
// one card at a time, ease-out only (no bounce), reduced-motion → fully static. Loop speed is the
// owner's override — faster than the gate's 38-45s default (see LOOP_S).
const props = defineProps<{ items: Item[] }>()

// Doubled content → seamless loop: translate left by exactly one copy's width, then wrap (same
// technique as MarqueeStrip). The second copy hides the seam.
const cards = [...props.items, ...props.items]

const root = ref<HTMLElement | null>(null)
const track = ref<HTMLElement | null>(null)

// Cross-fade each photo in on load so a late image never hard-cuts mid-scroll (gate #9).
const onLoad = (e: Event): void => {
  ;(e.currentTarget as HTMLElement).classList.add('is-loaded')
}

const LOOP_S = 10 // one full copy traversal — owner-tuned fast scroll (gate default was 38-45s)
const PAUSE_MIN = 8000 // next pulse in 8-14s, randomised — never metronomic (gate must-not #7)
const PAUSE_MAX = 14000
const ZOOM = 1.08 // gate: ≤1.10×
// pulse timeline (ms): ease to stop → zoom in → hold → zoom out → ease back to speed
const T_DECEL = 500
const T_ZIN = 550
const T_HOLD = 650
const T_ZOUT = 550
const T_ACCEL = 500
const B1 = T_DECEL
const B2 = B1 + T_ZIN
const B3 = B2 + T_HOLD
const B4 = B3 + T_ZOUT
const B5 = B4 + T_ACCEL

const easeOut = (t: number): number => 1 - Math.pow(1 - t, 3) // ease-out cubic, no overshoot
const clamp01 = (t: number): number => (t < 0 ? 0 : t > 1 ? 1 : t)
const rand = (a: number, b: number): number => a + Math.random() * (b - a)

let cleanup: (() => void) | null = null

onMounted(() => {
  const trackEl = track.value
  const rootEl = root.value
  if (!trackEl || !rootEl) return

  // Reduced motion → static row, zero animation, zero zoom-pulse, ever (gate must-have #3).
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return

  let singleWidth = trackEl.scrollWidth / 2
  const ro = new ResizeObserver(() => {
    singleWidth = trackEl.scrollWidth / 2 || singleWidth
  })
  ro.observe(rootEl)

  let offset = 0
  let last = 0
  let raf = 0
  let running = false
  let pulseStart = 0 // performance timestamp of the active pulse, 0 = none
  let nextPulseAt = 0
  let zoomEl: HTMLElement | null = null

  // The card whose centre is nearest the ribbon's visual centre, chosen at full stop.
  const centreCard = (): HTMLElement | null => {
    const rb = rootEl.getBoundingClientRect()
    const cx = rb.left + rb.width / 2
    let best: HTMLElement | null = null
    let bestD = Infinity
    for (const el of Array.from(trackEl.children) as HTMLElement[]) {
      const r = el.getBoundingClientRect()
      const d = Math.abs(r.left + r.width / 2 - cx)
      if (d < bestD) {
        bestD = d
        best = el
      }
    }
    return best
  }

  const clearZoom = (): void => {
    if (zoomEl) {
      zoomEl.style.transform = ''
      zoomEl.style.zIndex = ''
      zoomEl = null
    }
  }

  const frame = (now: number): void => {
    if (!last) last = now
    const dt = Math.min(0.05, (now - last) / 1000) // cap dt so a background tab can't lurch the belt
    last = now

    let v = 1 // velocity multiplier (1 = full speed, 0 = stopped)
    if (pulseStart) {
      const e = now - pulseStart
      if (e < B1) {
        v = Math.pow(1 - e / T_DECEL, 3) // ease to a gentle stop (owner: «лента останавливается»)
      } else if (e < B4) {
        v = 0 // belt held still while the centre card grows and shrinks
        if (!zoomEl) zoomEl = centreCard() // pick the centred card at full stop
        let s = ZOOM
        if (e < B2) s = 1 + (ZOOM - 1) * easeOut(clamp01((e - B1) / T_ZIN))
        else if (e >= B3) s = 1 + (ZOOM - 1) * (1 - easeOut(clamp01((e - B3) / T_ZOUT)))
        if (zoomEl) {
          zoomEl.style.transform = `scale(${s})`
          zoomEl.style.zIndex = '2'
        }
      } else if (e < B5) {
        clearZoom()
        v = easeOut(clamp01((e - B4) / T_ACCEL)) // ease back up to speed
      } else {
        pulseStart = 0
        nextPulseAt = now + rand(PAUSE_MIN, PAUSE_MAX)
      }
    } else if (now >= nextPulseAt) {
      pulseStart = now
    }

    offset += (singleWidth / LOOP_S) * v * dt
    if (offset >= singleWidth) offset -= singleWidth
    trackEl.style.transform = `translate3d(${-offset}px,0,0)`

    raf = requestAnimationFrame(frame)
  }

  const play = (): void => {
    if (running) return
    running = true
    last = 0
    nextPulseAt = performance.now() + rand(PAUSE_MIN, PAUSE_MAX) // fresh schedule on becoming visible
    raf = requestAnimationFrame(frame)
  }
  const stop = (): void => {
    running = false
    cancelAnimationFrame(raf)
  }

  // Pause the loop while the hero is offscreen (perf), mirroring the retired WebGL scene.
  const io = new IntersectionObserver((es) => es.forEach((en) => (en.isIntersecting ? play() : stop())), {
    threshold: 0.01,
  })
  io.observe(rootEl)

  cleanup = () => {
    stop()
    io.disconnect()
    ro.disconnect()
    clearZoom()
  }
})

onBeforeUnmount(() => cleanup?.())
</script>

<template>
  <div ref="root" class="ribbon" aria-hidden="true">
    <div ref="track" class="ribbon__track">
      <article v-for="(it, i) in cards" :key="i" class="rcard">
        <picture>
          <source type="image/avif" :srcset="it.photo.avif" />
          <img class="rcard__img" :src="it.photo.webp" alt="" fetchpriority="high" decoding="async" @load="onLoad" />
        </picture>
        <div class="rcard__shade"></div>
        <span class="pill pill--points rcard__pts">{{ pointsLabel(it.points) }}</span>
        <div class="rcard__meta">
          <p class="rcard__title">{{ it.title }}</p>
          <p class="rcard__geo">{{ it.geo }} · {{ it.dist }}</p>
        </div>
      </article>
    </div>
  </div>
</template>

<style scoped>
.ribbon {
  position: relative;
  height: 100%;
  overflow: hidden;
  /* «Края размыты через прозрачность» — fade both horizontal edges to transparent (gate #4). */
  -webkit-mask-image: linear-gradient(to right, transparent 0, #000 14%, #000 86%, transparent 100%);
  mask-image: linear-gradient(to right, transparent 0, #000 14%, #000 86%, transparent 100%);
}
.ribbon__track {
  display: flex;
  align-items: center;
  height: 100%;
  width: max-content;
  gap: clamp(14px, 1.4vw, 22px);
  will-change: transform;
}

/* Large card = photo fills it; only points-pill + one caption line (gate §3). Height < 100% leaves
   headroom so the ≤1.08× zoom never clips against the belt. */
.rcard {
  position: relative;
  flex: 0 0 auto;
  height: 80%;
  aspect-ratio: 3 / 4;
  border-radius: var(--r-xl);
  overflow: hidden;
  background: var(--surface-sunk);
  box-shadow: var(--shadow-card);
  border: 1px solid var(--line);
  transform-origin: center;
  will-change: transform;
}
/* <picture> — только переключатель формата (AVIF → WebP), своей коробки ему не положено: по
   умолчанию это inline, и любой будущий отступ/line-height на нём сдвинул бы карточку. */
.rcard picture {
  display: contents;
}
.rcard__img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0;
  transition: opacity 200ms var(--ease-out);
}
.rcard__img.is-loaded {
  opacity: 1;
}
.rcard__shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(to top, rgba(39, 33, 40, 0.62) 0, rgba(39, 33, 40, 0.1) 34%, transparent 56%);
}
.rcard__pts {
  position: absolute;
  top: 12px;
  left: 12px;
  box-shadow: var(--shadow-accent);
}
.rcard__meta {
  position: absolute;
  left: 13px;
  right: 13px;
  bottom: 11px;
  color: #fff;
}
.rcard__title {
  font-family: var(--font-body);
  font-weight: 600;
  font-size: var(--step-0);
  line-height: 1.15;
  text-shadow: 0 1px 6px rgba(0, 0, 0, 0.4);
}
.rcard__geo {
  margin-top: 1px;
  font-size: var(--step--1);
  opacity: 0.92;
  text-shadow: 0 1px 6px rgba(0, 0, 0, 0.4);
}

/* Mobile: drop the caption (unreadable small), keep the points-pill — the one field that must
   survive at small size (gate §5 / #10). */
@media (max-width: 880px) {
  .rcard__meta {
    display: none;
  }
  .ribbon__track {
    gap: 12px;
  }
}

/* Reduced motion: no scroll, no zoom (JS never starts); show photos immediately, no fade-in. */
@media (prefers-reduced-motion: reduce) {
  .rcard__img {
    opacity: 1;
    transition: none;
  }
}
</style>
