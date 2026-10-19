<script setup lang="ts">
import { computed, reactive } from 'vue'
import MbImage from './MbImage.vue'
import { ANIMALS_TEXT, CAT_TYPES, animalBySlug } from '../../lib/moodboard/content'
import { ANIMAL_OWN_MAX, type AnimalState } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 5, уточнение: один экран на каждое отмеченное животное, пропускаемый (ранбук 4.3).
 * У кошки шесть типов с картинками плюс «другая порода / мой тип», у остальных одно поле с
 * подсказкой из таблицы редактора. Редактор: не заставлять выбирать из готового, если человек
 * видит иной образ, поэтому свободный текст есть везде.
 */
const props = defineProps<{ slug: string; role: 'me' | 'wish' }>()
const store = useMood()

const animal = computed(() => animalBySlug(props.slug))
const pick = computed<AnimalState | undefined>(() =>
  (props.role === 'me' ? store.state.me : store.state.wish).find((a) => a.slug === props.slug),
)
const noImage = reactive<Record<string, boolean>>({})

function setCat(value: string) {
  if (!pick.value) return
  pick.value.catType = value
  store.saveSection('animals')
}

function setNote(e: Event) {
  if (!pick.value) return
  pick.value.note = (e.target as HTMLInputElement).value.slice(0, ANIMAL_OWN_MAX)
  store.saveSection('animals', 700)
}
</script>

<template>
  <div v-if="animal && pick" class="ar">
    <div class="ar__head">
      <span class="ar__tag">{{ ANIMALS_TEXT.refineTag[role] }}</span>
      <h2 class="mb-h mb-focus" tabindex="-1">{{ animal.refineTitle }}</h2>
      <p class="mb-lead">{{ ANIMALS_TEXT.refineLead }}</p>
    </div>

    <fieldset v-if="slug === 'koshka'" class="ar__cats">
      <legend class="mb-sr">{{ animal.refineTitle }}</legend>
      <label
        v-for="c in CAT_TYPES"
        :key="c.value"
        class="ar__cat"
        :class="{ 'ar__cat--bare': noImage[c.value] }"
      >
        <input
          type="radio"
          name="cat-type"
          :value="c.value"
          :checked="pick.catType === c.value"
          @change="setCat(c.value)"
        />
        <span class="ar__catBox" aria-hidden="true"></span>
        <MbImage
          :src="`/mood-img/cat-${c.value}.jpg`"
          alt=""
          ratio="1 / 1"
          class="ar__catImg"
          @missing="noImage[c.value] = true"
        />
        <span class="ar__catText">
          <span class="ar__catLabel">{{ c.label }}</span>
          <span class="ar__catSub">{{ c.sub }}</span>
        </span>
      </label>
      <label class="mb-row ar__own">
        <input
          type="radio"
          name="cat-type"
          value="own"
          :checked="pick.catType === 'own'"
          @change="setCat('own')"
        />
        <span class="mb-row__box" aria-hidden="true"></span>
        <span class="mb-row__dot" aria-hidden="true"></span>
        <span class="mb-row__text">{{ ANIMALS_TEXT.catOwn }}</span>
      </label>
      <label v-if="pick.catType === 'own'" class="mb-field">
        <span class="mb-sr">{{ ANIMALS_TEXT.catOwn }}</span>
        <input
          class="mb-input"
          type="text"
          :maxlength="ANIMAL_OWN_MAX"
          :placeholder="ANIMALS_TEXT.catOwnPlaceholder"
          :value="pick.note"
          @input="setNote"
        />
      </label>
    </fieldset>

    <label v-else class="mb-field">
      <span class="mb-label">{{ ANIMALS_TEXT.refineLabel }}</span>
      <input
        class="mb-input"
        type="text"
        :maxlength="ANIMAL_OWN_MAX"
        :placeholder="animal.hint"
        :value="pick.note"
        @input="setNote"
      />
    </label>
  </div>
</template>

<style scoped>
.ar {
  display: grid;
  gap: 1.1rem;
}
.ar__head {
  display: grid;
  gap: 0.55rem;
  justify-items: start;
}
.ar__tag {
  padding: 0.3em 0.75em;
  border-radius: var(--r-pill);
  background: var(--primary-deep);
  color: var(--surface);
  font-size: var(--step--1);
  font-weight: 600;
  line-height: 1.2;
}

.ar__cats {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.75rem;
  margin: 0;
  padding: 0;
  border: 0;
  min-width: 0;
}
.ar__cat {
  position: relative;
  display: grid;
  align-content: start;
  gap: 0.45rem;
  padding: 0.5rem 0.5rem 0.7rem;
  cursor: pointer;
}
.ar__cat input {
  position: absolute;
  inset: 0;
  z-index: 2;
  width: 100%;
  height: 100%;
  margin: 0;
  opacity: 0;
  cursor: pointer;
}
.ar__catBox {
  position: absolute;
  inset: 0;
  border-radius: var(--r-lg);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
  transition: box-shadow var(--dur-1) var(--ease-out), background var(--dur-1) var(--ease-out);
}
.ar__cat input:checked ~ .ar__catBox {
  background: color-mix(in srgb, var(--primary-deep) 7%, var(--surface));
  box-shadow: inset 0 0 0 2px var(--primary-deep), var(--shadow-card);
}
.ar__cat input:focus-visible ~ .ar__catBox {
  outline: 2px solid var(--primary);
  outline-offset: 3px;
}
.ar__catImg {
  position: relative;
  border-radius: var(--r-md);
}
.ar__catText {
  position: relative;
  display: grid;
  gap: 0.1rem;
  padding-inline: 0.3rem;
  line-height: 1.25;
}
.ar__cat--bare .ar__catText {
  min-height: 72px;
  align-content: center;
}
.ar__catLabel {
  font-weight: 700;
}
.ar__catSub {
  font-size: var(--step--1);
  color: var(--muted);
}
.ar__own {
  grid-column: 1 / -1;
}
.ar__cats > .mb-field {
  grid-column: 1 / -1;
}

@media (prefers-reduced-motion: reduce) {
  .ar__catBox {
    transition: none;
  }
}
</style>
