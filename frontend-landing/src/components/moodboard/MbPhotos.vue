<script setup lang="ts">
import { reactive } from 'vue'
import MbImage from './MbImage.vue'
import MbOptions from './MbOptions.vue'
import MbPhotoSlot from './MbPhotoSlot.vue'
import { PHOTO_SLOTS, PHOTO_TEXT } from '../../lib/moodboard/content'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 6, фото (анкета v2.4): по желанию анфас и второй портрет или ¾. Без фото анкета и мудборд
 * всё равно получаются.
 *
 * Разрешение «использовать исходное фото в финальном мудборде» — отдельная галка, изначально
 * выключена (v2.4, шаг 6): без неё фото в пакет для мудборда не идёт, даже если загружено.
 * Разрешение на анализ внешности не спрашиваем: модуля анализа пока нет (спека v2-4 §2).
 *
 * У анфаса пара примеров владельца «Так хорошо / Так не подойдёт». Пока картинок нет, слот
 * показывает только строку: пустые рамки читались бы как сломанная страница.
 */
const store = useMood()

const missing = reactive<Record<string, boolean>>({})
const exampleSrc = (kind: string, which: 'good' | 'bad') => `/mood-img/photo-${kind}-${which}.jpg`
const pairVisible = (kind: string) => !(missing[`${kind}-good`] && missing[`${kind}-bad`])

function onPermission(v: string | string[]) {
  store.state.portraitUse = Array.isArray(v) && v.includes('yes')
  store.saveSection('photo')
}
</script>

<template>
  <div class="ph">
    <div class="ph__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ PHOTO_TEXT.title }}</h2>
      <p class="mb-lead">{{ PHOTO_TEXT.lead }}</p>
    </div>

    <section v-for="slot in PHOTO_SLOTS" :key="slot.kind" class="ph__slot" :aria-label="slot.title">
      <h3 class="ph__title">
        {{ slot.title }} <span class="ph__opt">{{ PHOTO_TEXT.optional }}</span>
      </h3>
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

    <div class="ph__perm">
      <MbOptions
        name="photo-permission"
        :legend="PHOTO_TEXT.permission"
        :options="[{ value: 'yes', label: PHOTO_TEXT.permission }]"
        :model-value="store.state.portraitUse ? ['yes'] : []"
        multiple
        @update:model-value="onPermission"
      />
      <p class="mb-help">{{ PHOTO_TEXT.permissionNote }}</p>
    </div>

    <p class="mb-note">{{ PHOTO_TEXT.privacy }}</p>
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
.ph__perm {
  display: grid;
  gap: 0.4rem;
  padding-top: 1.1rem;
  border-top: 1px solid var(--line);
}
</style>
