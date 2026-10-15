<script setup lang="ts">
import { computed, reactive } from 'vue'
import MbImage from './MbImage.vue'
import MbOptions from './MbOptions.vue'
import { PLANTS, PLANTS_TEXT } from '../../lib/moodboard/content'
import { OWN_MAX, emptyPlant } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 8, галерея растений (v2.4): выбрать те, что интересны; смысл («это тоже я», «хотела бы
 * быть такой») задаётся на экранах выбранных. Оценивать все десять не нужно: прежняя оценка
 * каждого растения была самой длинной частью анкеты.
 *
 * «Ни одно» снимает выбор и своё растение, любой выбор снимает «Ни одно»: сервер не принимает
 * их вместе.
 */
const store = useMood()
const s = store.state
const noImage = reactive<Record<string, boolean>>({})

const list = computed(() =>
  s.order.plants.map((slug) => PLANTS.find((p) => p.slug === slug)).filter((p) => !!p),
)
const count = computed(() => Object.keys(s.plants).length)

function toggle(slug: string) {
  if (s.plants[slug]) delete s.plants[slug]
  else s.plants[slug] = emptyPlant()
  s.plantNone = false
  store.saveSection('plants')
}

function onOwn(e: Event) {
  s.plantOwn = (e.target as HTMLInputElement).value.slice(0, OWN_MAX)
  if (s.plantOwn.trim()) s.plantNone = false
  store.saveSection('plants', 800)
}

function onNone(v: string | string[]) {
  s.plantNone = Array.isArray(v) && v.includes('none')
  if (s.plantNone) {
    for (const slug of Object.keys(s.plants)) delete s.plants[slug]
    s.plantOwn = ''
  }
  store.saveSection('plants')
}
</script>

<template>
  <div class="pg">
    <div class="pg__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ PLANTS_TEXT.title }}</h2>
      <p class="mb-lead">{{ PLANTS_TEXT.lead }}</p>
    </div>
    <p class="pg__count" aria-live="polite">{{ PLANTS_TEXT.picked(count) }}</p>

    <ul class="pg__grid">
      <li v-for="p in list" :key="p!.slug">
        <button
          type="button"
          class="pg__card"
          :class="{ 'pg__card--bare': noImage[p!.slug] }"
          :aria-pressed="!!s.plants[p!.slug]"
          @click="toggle(p!.slug)"
        >
          <MbImage
            :src="`/mood-img/plant-${p!.slug}.jpg`"
            alt=""
            ratio="1 / 1"
            class="pg__img"
            @missing="noImage[p!.slug] = true"
          />
          <span class="pg__name">{{ p!.name }}</span>
          <span v-if="s.plants[p!.slug]" class="pg__tick" aria-hidden="true">
            <svg viewBox="0 0 16 16" width="14" height="14">
              <path d="M3.5 8.5l3 3 6-7" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
          </span>
        </button>
      </li>
    </ul>

    <label class="mb-field">
      <span class="mb-label">{{ PLANTS_TEXT.ownLabel }}</span>
      <input
        class="mb-input"
        type="text"
        :maxlength="OWN_MAX"
        :placeholder="PLANTS_TEXT.ownPlaceholder"
        :value="s.plantOwn"
        @input="onOwn"
      />
    </label>

    <MbOptions
      name="plants-none"
      :legend="PLANTS_TEXT.none"
      :options="[{ value: 'none', label: PLANTS_TEXT.none }]"
      :model-value="s.plantNone ? ['none'] : []"
      multiple
      @update:model-value="onNone"
    />
  </div>
</template>

<style scoped>
.pg {
  display: grid;
  gap: 1.1rem;
}
.pg__head {
  display: grid;
  gap: 0.55rem;
}
.pg__count {
  min-height: 1.3em;
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--muted);
}
.pg__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.75rem;
  padding: 0;
  margin: 0;
  list-style: none;
}
.pg__card {
  position: relative;
  display: grid;
  align-content: start;
  gap: 0.45rem;
  width: 100%;
  height: 100%;
  min-height: 64px;
  padding: 0.5rem 0.5rem 0.7rem;
  border: 0;
  border-radius: var(--r-lg);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
  color: var(--ink);
  text-align: left;
  transition: box-shadow var(--dur-1) var(--ease-out), background var(--dur-1) var(--ease-out);
}
.pg__card[aria-pressed='true'] {
  background: color-mix(in srgb, var(--primary-deep) 7%, var(--surface));
  box-shadow: inset 0 0 0 2px var(--primary-deep), var(--shadow-card);
}
.pg__img {
  border-radius: var(--r-md);
}
.pg__name {
  padding-inline: 0.3rem;
  font-weight: 700;
  line-height: 1.25;
}
.pg__card--bare .pg__name {
  padding-top: 0.4rem;
  padding-right: 2.2rem;
}
.pg__tick {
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
  box-shadow: 0 0 0 3px var(--surface);
}
@media (hover: hover) {
  .pg__card:not([aria-pressed='true']):hover {
    box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--primary-deep) 55%, transparent);
  }
}
@media (prefers-reduced-motion: reduce) {
  .pg__card {
    transition: none;
  }
}
</style>
