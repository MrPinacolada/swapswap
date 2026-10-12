<script setup lang="ts">
import MbOptions from './MbOptions.vue'
import { ANIMALS_TEXT, ANIMAL_FEATURES } from '../../lib/moodboard/content'
import { FEATURE_OTHER_MAX, MAX_FEATURES, TEXT_MAX } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/** Шаг 5, причина: до трёх визуальных признаков и «что именно узнаю» (ранбук 4.3, шаг 3). */
const store = useMood()
const s = store.state

function setFeatures(v: string | string[]) {
  s.features = (Array.isArray(v) ? v : [v]).slice(0, MAX_FEATURES)
  store.saveSection('animals')
}

function setOther(e: Event) {
  s.featureOther = (e.target as HTMLInputElement).value.slice(0, FEATURE_OTHER_MAX)
  store.saveSection('animals', 700)
}

function setText(e: Event) {
  s.animalText = (e.target as HTMLTextAreaElement).value.slice(0, TEXT_MAX)
  store.saveSection('animals', 700)
}
</script>

<template>
  <div class="aw">
    <div class="aw__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ ANIMALS_TEXT.reasonTitle }}</h2>
      <p class="mb-lead">{{ ANIMALS_TEXT.reasonLead }}</p>
    </div>

    <MbOptions
      name="animal-features"
      :legend="ANIMALS_TEXT.reasonTitle"
      :options="ANIMAL_FEATURES"
      :model-value="s.features"
      multiple
      :max="MAX_FEATURES"
      :limit-hint="ANIMALS_TEXT.reasonLimit"
      @update:model-value="setFeatures"
    >
      <label v-if="s.features.includes('other')" class="mb-field">
        <span class="mb-sr">{{ ANIMAL_FEATURES.find((f) => f.value === 'other')?.label }}</span>
        <input
          class="mb-input"
          type="text"
          :maxlength="FEATURE_OTHER_MAX"
          :placeholder="ANIMALS_TEXT.reasonOtherPlaceholder"
          :value="s.featureOther"
          @input="setOther"
        />
      </label>
    </MbOptions>

    <label class="mb-field">
      <span class="mb-label">{{ ANIMALS_TEXT.reasonTextLabel }}</span>
      <textarea
        class="mb-input"
        rows="3"
        :maxlength="TEXT_MAX"
        :placeholder="ANIMALS_TEXT.reasonTextPlaceholder"
        :value="s.animalText"
        @input="setText"
      />
    </label>
  </div>
</template>

<style scoped>
.aw {
  display: grid;
  gap: 1.1rem;
}
.aw__head {
  display: grid;
  gap: 0.55rem;
}
</style>
