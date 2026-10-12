<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import MbImage from './MbImage.vue'
import MbPhotoSlot from './MbPhotoSlot.vue'
import { PHOTO_SLOTS, PHOTO_TEXT } from '../../lib/moodboard/content'
import { heightValue } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 3: три обязательных слота, одно-два любимых фото и рост (спека §3а).
 *
 * Вместо требований в лоб («без макияжа») у каждого слота пара примеров владельца «Так хорошо /
 * Так не подойдёт» и одна мягкая строка о том, зачем. Пока картинок нет, слот показывает только
 * строку: пустые рамки под несуществующие примеры читались бы как сломанная страница.
 */
const store = useMood()

/** Какие картинки-примеры не загрузились: пара прячется, только если нет обеих. */
const missing = reactive<Record<string, boolean>>({})
const exampleSrc = (kind: string, which: 'good' | 'bad') => `/mood-img/photo-${kind}-${which}.jpg`
const pairVisible = (kind: string) => !(missing[`${kind}-good`] && missing[`${kind}-bad`])

const showFav2 = computed(() => !!store.state.photos.fav1 || !!store.state.photos.fav2)

const heightTouched = ref(false)
const heightError = computed(
  () => heightTouched.value && store.state.height.trim() !== '' && heightValue(store.state) === null,
)

function onHeight(e: Event) {
  const raw = (e.target as HTMLInputElement).value.replace(/\D/g, '').slice(0, 3)
  store.state.height = raw
  const n = heightValue(store.state)
  if (n !== null) store.saveHeight(n, 600)
}
</script>

<template>
  <div class="ph">
    <div class="ph__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ PHOTO_TEXT.title }}</h2>
      <p class="mb-lead">{{ PHOTO_TEXT.lead }}</p>
    </div>

    <section v-for="slot in PHOTO_SLOTS" :key="slot.kind" class="ph__slot" :aria-label="slot.title">
      <h3 class="ph__title">{{ slot.title }}</h3>
      <div v-if="slot.examples && pairVisible(slot.kind)" class="ph__ex">
        <figure v-show="!missing[`${slot.kind}-good`]" class="ph__fig">
          <MbImage
            :src="exampleSrc(slot.kind, 'good')"
            :alt="PHOTO_TEXT.exampleAlt(slot.title, true)"
            ratio="3 / 4"
            class="ph__img"
            @missing="missing[`${slot.kind}-good`] = true"
          />
          <figcaption class="ph__cap ph__cap--good">{{ PHOTO_TEXT.good }}</figcaption>
        </figure>
        <figure v-show="!missing[`${slot.kind}-bad`]" class="ph__fig">
          <MbImage
            :src="exampleSrc(slot.kind, 'bad')"
            :alt="PHOTO_TEXT.exampleAlt(slot.title, false)"
            ratio="3 / 4"
            class="ph__img"
            @missing="missing[`${slot.kind}-bad`] = true"
          />
          <figcaption class="ph__cap">{{ PHOTO_TEXT.bad }}</figcaption>
        </figure>
      </div>
      <p class="ph__line">{{ slot.line }}</p>
      <MbPhotoSlot :kind="slot.kind" :title="slot.title" />
    </section>

    <section class="ph__slot" :aria-label="PHOTO_TEXT.favTitle">
      <h3 class="ph__title">
        {{ PHOTO_TEXT.favTitle }} <span class="ph__opt">{{ PHOTO_TEXT.optional }}</span>
      </h3>
      <p class="ph__line">{{ PHOTO_TEXT.favLine }}</p>
      <MbPhotoSlot kind="fav1" :title="PHOTO_TEXT.favTitle" />
      <template v-if="showFav2">
        <p class="ph__more">{{ PHOTO_TEXT.favMore }}</p>
        <MbPhotoSlot kind="fav2" :title="PHOTO_TEXT.favSecond" />
      </template>
    </section>

    <p class="mb-note">{{ PHOTO_TEXT.privacy }}</p>

    <label class="mb-field ph__height">
      <span class="mb-label">{{ PHOTO_TEXT.heightLabel }}</span>
      <span class="ph__hwrap">
        <input
          class="mb-input ph__hin"
          type="text"
          inputmode="numeric"
          pattern="[0-9]*"
          maxlength="3"
          autocomplete="off"
          placeholder="165"
          :value="store.state.height"
          :aria-invalid="heightError ? 'true' : undefined"
          :aria-describedby="heightError ? 'mb-height-err' : undefined"
          @input="onHeight"
          @blur="heightTouched = true"
        />
        <span class="ph__unit">{{ PHOTO_TEXT.heightUnit }}</span>
      </span>
      <span v-if="heightError" id="mb-height-err" class="mb-error">{{ PHOTO_TEXT.heightError }}</span>
    </label>
  </div>
</template>

<style scoped>
.ph {
  display: grid;
  gap: clamp(1.4rem, 4vw, 1.8rem);
}
.ph__head {
  display: grid;
  gap: 0.6rem;
}
.ph__slot {
  display: grid;
  gap: 0.7rem;
  padding-top: 1.1rem;
  border-top: 1px solid var(--line);
}
.ph__title {
  font-size: var(--step-1);
  font-weight: 700;
}
.ph__opt {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--muted);
}
.ph__ex {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.6rem;
  max-width: 26rem;
}
.ph__fig {
  margin: 0;
  display: grid;
  gap: 0.35rem;
}
.ph__img {
  border-radius: var(--r-sm);
}
.ph__cap {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--muted);
}
.ph__cap--good {
  color: var(--primary-deep);
}
.ph__line {
  color: var(--ink);
  max-width: 48ch;
}
.ph__more {
  margin-top: 0.3rem;
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--muted);
}
.ph__height {
  max-width: 12rem;
}
.ph__hwrap {
  position: relative;
  display: block;
}
.ph__hin {
  padding-right: 2.6rem;
  font-variant-numeric: tabular-nums;
}
.ph__unit {
  position: absolute;
  right: 0.9rem;
  top: 50%;
  transform: translateY(-50%);
  color: var(--muted);
  pointer-events: none;
}
</style>
