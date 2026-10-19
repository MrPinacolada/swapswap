<script setup lang="ts">
import { reactive, ref } from 'vue'
import MbImage from './MbImage.vue'
import { PLACES_TEXT, SPACES, type SpaceSlug } from '../../lib/moodboard/content'
import { MAX_PLACES } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 4, места (v2.4): шесть картинок, ноль, одно или два. У каждого выбранного места дальше свой
 * экран: разновидность, «про меня» или «нравится», своя атмосфера, что главное. Номер на карточке
 * — порядок выбора: так же идут экраны мест.
 */
const store = useMood()
const s = store.state
const noImage = reactive<Record<string, boolean>>({})
const flash = ref(false)

const order = (slug: SpaceSlug) => s.places.findIndex((x) => x.space === slug)

function toggle(slug: SpaceSlug) {
  const i = order(slug)
  if (i >= 0) {
    s.places.splice(i, 1)
    flash.value = false
  } else {
    if (s.places.length >= MAX_PLACES) {
      flash.value = true
      return
    }
    s.places.push({
      space: slug,
      variety: null,
      own: '',
      relevance: null,
      atmosphere: null,
      atmosphereOwn: '',
      main: [],
      mainOther: '',
    })
    flash.value = false
  }
  store.saveSection('places')
}
</script>

<template>
  <div class="sp">
    <div class="sp__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ PLACES_TEXT.title }}</h2>
      <p class="mb-lead">{{ PLACES_TEXT.lead }}</p>
    </div>
    <p v-if="flash" class="mb-error" role="alert">{{ PLACES_TEXT.limit }}</p>

    <ul class="sp__grid">
      <li v-for="sp in SPACES" :key="sp.slug">
        <button
          type="button"
          class="sp__card"
          :class="{ 'sp__card--bare': noImage[sp.slug] }"
          :aria-pressed="order(sp.slug) >= 0"
          :aria-disabled="s.places.length >= MAX_PLACES && order(sp.slug) < 0 ? 'true' : undefined"
          @click="toggle(sp.slug)"
        >
          <MbImage
            :src="`/mood-img/space-${sp.slug}.jpg`"
            alt=""
            ratio="4 / 3"
            class="sp__img"
            @missing="noImage[sp.slug] = true"
          />
          <span class="sp__text">
            <span class="sp__label">{{ sp.label }}</span>
            <span class="sp__sub">{{ sp.sub }}</span>
          </span>
          <span v-if="order(sp.slug) >= 0" class="sp__n" aria-hidden="true">{{ order(sp.slug) + 1 }}</span>
        </button>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.sp {
  display: grid;
  gap: 1.1rem;
}
.sp__head {
  display: grid;
  gap: 0.55rem;
}
.sp__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.75rem;
  padding: 0;
  margin: 0;
  list-style: none;
}
.sp__card {
  position: relative;
  display: grid;
  align-content: start;
  gap: 0.5rem;
  width: 100%;
  height: 100%;
  min-height: 96px;
  padding: 0.5rem 0.5rem 0.75rem;
  border: 0;
  border-radius: var(--r-lg);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
  color: var(--ink);
  text-align: left;
  transition: box-shadow var(--dur-1) var(--ease-out), background var(--dur-1) var(--ease-out);
}
.sp__card[aria-pressed='true'] {
  background: color-mix(in srgb, var(--primary-deep) 7%, var(--surface));
  box-shadow: inset 0 0 0 2px var(--primary-deep), var(--shadow-card);
}
.sp__card[aria-disabled='true'] {
  cursor: not-allowed;
}
.sp__card[aria-disabled='true'] .sp__text,
.sp__card[aria-disabled='true'] .sp__img {
  opacity: 0.55;
}
.sp__img {
  border-radius: var(--r-md);
}
.sp__text {
  display: grid;
  gap: 0.15rem;
  padding-inline: 0.3rem;
  line-height: 1.25;
}
.sp__card--bare .sp__text {
  padding-top: 0.4rem;
  padding-right: 2.2rem;
}
.sp__label {
  font-weight: 700;
}
.sp__sub {
  font-size: var(--step--1);
  color: var(--muted);
}
.sp__n {
  position: absolute;
  top: 0.9rem;
  right: 0.9rem;
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: var(--r-pill);
  background: var(--primary-deep);
  color: var(--surface);
  font-family: var(--font-display);
  font-weight: 800;
  font-size: 0.9rem;
  box-shadow: 0 0 0 3px var(--surface);
}
@media (hover: hover) {
  .sp__card:not([aria-pressed='true']):not([aria-disabled='true']):hover {
    box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--primary-deep) 55%, transparent);
  }
}
@media (prefers-reduced-motion: reduce) {
  .sp__card {
    transition: none;
  }
}
</style>
