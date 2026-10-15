<script setup lang="ts">
import { computed, ref } from 'vue'
import MbImage from './MbImage.vue'
import MbOptions from './MbOptions.vue'
import { ANIMALS_TEXT, animalBySlug } from '../../lib/moodboard/content'
import { ANIMAL_OWN_MAX, MAX_ME, MAX_WISH } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 5, выбор: сетка 12 карточек в порядке `metaphor_order` (бэк перемешал его для этой
 * заявки), на каждой «Это я» и «Хочу такой образ» (ранбук 4.3, схема редактора).
 *
 * Одно животное в одной категории: «хочу» по ранбуку отдельный желаемый образ и с текущим не
 * смешивается, поэтому отметка в одной категории снимает отметку в другой (уточнение типа
 * переезжает вместе с ней).
 *
 * Потолок по два: при достигнутом кнопка не выключается намертво (выключенную нельзя нажать и
 * узнать, почему она серая), а говорит, что делать.
 *
 * «Никого» (v2.4, шаг 7) снимает выбранных и своё животное; выбор животного снимает «Никого»:
 * бэк вместе их не принимает.
 */
const store = useMood()
const s = store.state

const animals = computed(() =>
  s.order.animals.map((slug) => animalBySlug(slug)).filter((a): a is NonNullable<typeof a> => !!a),
)
const noImage = ref<Record<string, boolean>>({})
const flash = ref<'me' | 'wish' | null>(null)

const isMe = (slug: string) => s.me.some((a) => a.slug === slug)
const isWish = (slug: string) => s.wish.some((a) => a.slug === slug)

function toggle(slug: string, role: 'me' | 'wish') {
  const list = role === 'me' ? s.me : s.wish
  const other = role === 'me' ? s.wish : s.me
  const max = role === 'me' ? MAX_ME : MAX_WISH
  const i = list.findIndex((a) => a.slug === slug)
  if (i >= 0) {
    list.splice(i, 1)
    flash.value = null
  } else {
    if (list.length >= max) {
      flash.value = role
      return
    }
    const j = other.findIndex((a) => a.slug === slug)
    const moved = j >= 0 ? other.splice(j, 1)[0] : null
    list.push(moved ?? { slug, catType: null, note: '' })
    flash.value = null
    s.animalNone = false
  }
  store.saveSection('animals')
}

function onOwn(e: Event) {
  s.animalOwn = (e.target as HTMLInputElement).value.slice(0, ANIMAL_OWN_MAX)
  if (s.animalOwn.trim()) s.animalNone = false
  store.saveSection('animals', 700)
}

function onNone(v: string | string[]) {
  s.animalNone = Array.isArray(v) && v.includes('none')
  if (s.animalNone) {
    s.me.splice(0)
    s.wish.splice(0)
    s.animalOwn = ''
    flash.value = null
  }
  store.saveSection('animals')
}

const blocked = (role: 'me' | 'wish', slug: string) =>
  role === 'me' ? s.me.length >= MAX_ME && !isMe(slug) : s.wish.length >= MAX_WISH && !isWish(slug)
</script>

<template>
  <div class="ag">
    <div class="ag__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ ANIMALS_TEXT.title }}</h2>
      <p class="mb-lead">{{ ANIMALS_TEXT.lead }}</p>
      <p class="mb-note">{{ ANIMALS_TEXT.hint }}</p>
    </div>

    <p class="ag__count" aria-live="polite">{{ ANIMALS_TEXT.count(s.me.length, s.wish.length) }}</p>
    <p v-if="flash" class="mb-error" role="alert">
      {{ flash === 'me' ? ANIMALS_TEXT.limitMe : ANIMALS_TEXT.limitWish }}
    </p>

    <ul class="ag__grid">
      <li
        v-for="a in animals"
        :key="a.slug"
        class="ag__card"
        :class="{ 'ag__card--me': isMe(a.slug), 'ag__card--wish': isWish(a.slug), 'ag__card--bare': noImage[a.slug] }"
      >
        <div class="ag__media">
          <MbImage
            :src="`/mood-img/animal-${a.slug}.jpg`"
            :alt="a.name"
            ratio="1 / 1"
            @missing="noImage[a.slug] = true"
          />
        </div>
        <p class="ag__name">{{ a.name }}</p>
        <div class="ag__acts" role="group" :aria-label="a.name">
          <button
            type="button"
            class="ag__tog"
            :aria-pressed="isMe(a.slug)"
            :aria-disabled="blocked('me', a.slug) ? 'true' : undefined"
            @click="toggle(a.slug, 'me')"
          >
            {{ ANIMALS_TEXT.me }}
          </button>
          <button
            type="button"
            class="ag__tog"
            :aria-pressed="isWish(a.slug)"
            :aria-disabled="blocked('wish', a.slug) ? 'true' : undefined"
            @click="toggle(a.slug, 'wish')"
          >
            {{ ANIMALS_TEXT.wish }}
          </button>
        </div>
      </li>
    </ul>

    <label class="mb-field">
      <span class="mb-label">{{ ANIMALS_TEXT.ownLabel }}</span>
      <input
        class="mb-input"
        type="text"
        :maxlength="ANIMAL_OWN_MAX"
        :placeholder="ANIMALS_TEXT.ownPlaceholder"
        :value="s.animalOwn"
        @input="onOwn"
      />
    </label>

    <MbOptions
      name="animals-none"
      :legend="ANIMALS_TEXT.none"
      :options="[{ value: 'none', label: ANIMALS_TEXT.none }]"
      :model-value="s.animalNone ? ['none'] : []"
      multiple
      @update:model-value="onNone"
    />
  </div>
</template>

<style scoped>
.ag {
  display: grid;
  gap: 1.1rem;
}
.ag__head {
  display: grid;
  gap: 0.7rem;
}
.ag__count {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--primary-deep);
  font-variant-numeric: tabular-nums;
}

.ag__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.75rem;
  padding: 0;
  margin: 0;
  list-style: none;
}

.ag__card {
  display: grid;
  align-content: start;
  gap: 0.5rem;
  padding: 0.5rem 0.5rem 0.6rem;
  border-radius: var(--r-lg);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
  transition: box-shadow var(--dur-1) var(--ease-out);
}
.ag__card--me,
.ag__card--wish {
  box-shadow: inset 0 0 0 2px var(--primary-deep), var(--shadow-card);
}
.ag__media :deep(.mb-img) {
  border-radius: var(--r-md);
}
.ag__card--bare .ag__media {
  display: none;
}
.ag__name {
  padding-inline: 0.3rem;
  font-weight: 700;
  line-height: 1.2;
}
.ag__card--bare .ag__name {
  padding-top: 0.5rem;
  font-size: var(--step-1);
}
.ag__acts {
  display: grid;
  gap: 0.5rem;
}
.ag__tog {
  min-height: 48px;
  padding: 0.4rem 0.5rem;
  border: 0;
  border-radius: var(--r-btn);
  background: var(--surface-sunk);
  color: var(--ink);
  font-size: 0.86rem;
  font-weight: 600;
  line-height: 1.2;
  transition: background var(--dur-1) var(--ease-out), color var(--dur-1) var(--ease-out);
}
.ag__tog[aria-pressed='true'] {
  background: var(--primary-deep);
  color: var(--surface);
}
.ag__tog[aria-pressed='true']::before {
  content: '✓ ';
}
.ag__tog[aria-disabled='true'] {
  color: color-mix(in srgb, var(--ink) 55%, transparent);
  cursor: not-allowed;
}
@media (hover: hover) {
  .ag__tog:not([aria-pressed='true']):not([aria-disabled='true']):hover {
    background: color-mix(in srgb, var(--primary-deep) 12%, var(--surface-sunk));
  }
}

@media (prefers-reduced-motion: reduce) {
  .ag__card,
  .ag__tog {
    transition: none;
  }
}
</style>
