<script setup lang="ts">
import { computed } from 'vue'
import MbImage from './MbImage.vue'
import MbOptions from './MbOptions.vue'
import {
  ATMOSPHERES,
  PLACES_TEXT,
  PLACE_MAIN,
  RELEVANCE_PLACE,
  spaceBySlug,
} from '../../lib/moodboard/content'
import { OWN_MAX, type PlaceState } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 4, одно выбранное место (v2.4): разновидность, «про меня» или «просто нравится», своя
 * атмосфера и что здесь главное. Атмосфера у каждого места своя: общая на все места смешивала
 * лес и город в один свет.
 */
const props = defineProps<{ space: string }>()
const store = useMood()
const s = store.state

const sp = computed(() => spaceBySlug(props.space)!)
const place = computed(() => s.places.find((p) => p.space === props.space))

function set<K extends keyof PlaceState>(key: K, value: PlaceState[K], debounce = 0) {
  const p = place.value
  if (!p) return
  p[key] = value
  store.saveSection('places', debounce)
}

const one = (v: string | string[]) => String(v)
const many = (v: string | string[]) => (Array.isArray(v) ? v : [v])
const text = (e: Event) => (e.target as HTMLInputElement).value.slice(0, OWN_MAX)
</script>

<template>
  <div v-if="place" class="pl">
    <MbImage :src="`/mood-img/space-${sp.slug}.jpg`" alt="" ratio="16 / 9" eager class="pl__img" />
    <div class="pl__head">
      <p class="mb-count">{{ sp.label }}</p>
      <h2 class="mb-h mb-focus" tabindex="-1">{{ sp.varietyTitle }}</h2>
    </div>

    <MbOptions
      :name="`place-${sp.slug}-variety`"
      :legend="sp.varietyTitle"
      :options="[...sp.varieties, { value: 'own', label: PLACES_TEXT.own }]"
      :model-value="place.variety"
      @update:model-value="(v) => set('variety', one(v))"
    >
      <template #after-own>
        <label v-if="place.variety === 'own'" class="mb-field">
          <span class="mb-sr">{{ PLACES_TEXT.own }}</span>
          <input
            class="mb-input"
            type="text"
            :maxlength="OWN_MAX"
            :placeholder="PLACES_TEXT.ownPlaceholder"
            :value="place.own"
            @input="set('own', text($event), 800)"
          />
        </label>
      </template>
    </MbOptions>

    <div class="pl__group">
      <MbOptions
        :name="`place-${sp.slug}-rel`"
        :legend="PLACES_TEXT.relevance"
        :legend-hidden="false"
        :options="RELEVANCE_PLACE"
        :model-value="place.relevance"
        @update:model-value="(v) => set('relevance', one(v))"
      />
    </div>

    <div class="pl__group">
      <MbOptions
        :name="`place-${sp.slug}-atmo`"
        :legend="PLACES_TEXT.atmosphere"
        :legend-hidden="false"
        :options="ATMOSPHERES"
        :model-value="place.atmosphere"
        @update:model-value="(v) => set('atmosphere', one(v))"
      >
        <template #after-own>
          <label v-if="place.atmosphere === 'own'" class="mb-field">
            <span class="mb-sr">{{ PLACES_TEXT.atmosphereOwn }}</span>
            <input
              class="mb-input"
              type="text"
              :maxlength="OWN_MAX"
              :placeholder="PLACES_TEXT.atmosphereOwn"
              :value="place.atmosphereOwn"
              @input="set('atmosphereOwn', text($event), 800)"
            />
          </label>
        </template>
      </MbOptions>
    </div>

    <div class="pl__group">
      <MbOptions
        :name="`place-${sp.slug}-main`"
        :legend="PLACES_TEXT.main"
        :legend-hidden="false"
        :options="PLACE_MAIN"
        :model-value="place.main"
        multiple
        @update:model-value="(v) => set('main', many(v))"
      >
        <template #after-other>
          <label v-if="place.main.includes('other')" class="mb-field">
            <span class="mb-sr">{{ PLACES_TEXT.mainOther }}</span>
            <input
              class="mb-input"
              type="text"
              :maxlength="OWN_MAX"
              :placeholder="PLACES_TEXT.mainOther"
              :value="place.mainOther"
              @input="set('mainOther', text($event), 800)"
            />
          </label>
        </template>
      </MbOptions>
      <p class="mb-help">{{ PLACES_TEXT.mainHint }}</p>
    </div>
  </div>
</template>

<style scoped>
.pl {
  display: grid;
  gap: clamp(1.2rem, 4vw, 1.5rem);
}
.pl__img {
  border-radius: var(--r-xl);
}
.pl__head {
  display: grid;
  gap: 0.35rem;
}
.pl__group {
  display: grid;
  gap: 0.5rem;
  padding-top: 1.1rem;
  border-top: 1px solid var(--line);
}
</style>
