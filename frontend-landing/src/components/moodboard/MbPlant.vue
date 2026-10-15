<script setup lang="ts">
import { computed } from 'vue'
import MbImage from './MbImage.vue'
import MbOptions from './MbOptions.vue'
import { PLANTS, PLANTS_TEXT, PLANT_REFINE, RELEVANCE_PLANT } from '../../lib/moodboard/content'
import { TEXT_MAX } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 8, одно выбранное растение (v2.4): что оно для тебя («это тоже я», «просто нравится»,
 * «хотела бы быть такой», «не моё») и что именно откликается. У «не моё» уточнения прячутся:
 * спрашивать, что откликается в том, что не откликается, странно.
 */
const props = defineProps<{ slug: string }>()
const store = useMood()
const s = store.state

const plant = computed(() => PLANTS.find((p) => p.slug === props.slug)!)
const answer = computed(() => s.plants[props.slug])
const pos = computed(() => {
  const picked = s.order.plants.filter((x) => s.plants[x])
  return { n: picked.indexOf(props.slug) + 1, total: picked.length }
})

function onRelevance(v: string | string[]) {
  const a = answer.value
  if (!a) return
  a.relevance = String(v)
  if (a.relevance === 'no') a.refine = []
  store.saveSection('plants')
}

function onRefine(v: string | string[]) {
  const a = answer.value
  if (!a) return
  a.refine = Array.isArray(v) ? v : [v]
  store.saveSection('plants')
}

function onText(e: Event) {
  const a = answer.value
  if (!a) return
  a.text = (e.target as HTMLInputElement).value.slice(0, TEXT_MAX)
  store.saveSection('plants', 800)
}
</script>

<template>
  <div v-if="answer" class="pt">
    <MbImage
      :src="`/mood-img/plant-${plant.slug}.jpg`"
      :alt="plant.name"
      ratio="4 / 3"
      eager
      class="pt__hero"
    />
    <div class="pt__head">
      <p v-if="pos.total > 1" class="mb-count">{{ pos.n }} из {{ pos.total }}</p>
      <h2 class="mb-h mb-focus" tabindex="-1">{{ plant.name }}</h2>
      <p class="mb-desc">{{ plant.desc }}</p>
    </div>

    <MbOptions
      :name="`plant-${plant.slug}`"
      :legend="PLANTS_TEXT.relevance"
      :legend-hidden="false"
      :options="RELEVANCE_PLANT"
      :model-value="answer.relevance"
      @update:model-value="onRelevance"
    />

    <template v-if="answer.relevance && answer.relevance !== 'no'">
      <div class="pt__group">
        <MbOptions
          :name="`plant-${plant.slug}-refine`"
          :legend="PLANTS_TEXT.refine"
          :legend-hidden="false"
          :options="PLANT_REFINE"
          :model-value="answer.refine"
          multiple
          @update:model-value="onRefine"
        />
        <p class="mb-help">{{ PLANTS_TEXT.refineHint }}</p>
      </div>
    </template>

    <label class="mb-field">
      <span class="mb-label">{{ PLANTS_TEXT.text }}</span>
      <input
        class="mb-input"
        type="text"
        :maxlength="TEXT_MAX"
        :placeholder="PLANTS_TEXT.textPlaceholder"
        :value="answer.text"
        @input="onText"
      />
    </label>
  </div>
</template>

<style scoped>
.pt {
  display: grid;
  gap: clamp(1.2rem, 4vw, 1.5rem);
}
.pt__hero {
  border-radius: var(--r-xl);
  max-height: 42vh;
  max-height: 42svh;
}
.pt__head {
  display: grid;
  gap: 0.45rem;
}
.pt__group {
  display: grid;
  gap: 0.5rem;
  padding-top: 1.1rem;
  border-top: 1px solid var(--line);
}
</style>
