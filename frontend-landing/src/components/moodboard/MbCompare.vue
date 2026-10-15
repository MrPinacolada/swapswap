<script setup lang="ts">
import MbOptions from './MbOptions.vue'
import {
  COMPARE_TEXT,
  COMPARISONS,
  COMPARISON_ANSWERS,
  CONFIDENCE,
  OBSERVATIONS,
} from '../../lib/moodboard/content'
import { TEXT_MAX, emptyComparison } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 5, сравнения у лица (v2.4 + модуль внешности v2.3): три быстрые пары QP-ORANGE,
 * QP-CHROMA, QP-VALUE и бытовые наблюдения. Всё по желанию: если тканей нет, экран
 * пропускается, мудборд всё равно будет.
 *
 * Квадраты на экране — иллюстрация оттенка, а не цифровой драпинг-тест (v2.4, шаг 5): человек
 * прикладывает к лицу свои ткани. Ответы самоотчёт, цветотип по ним не выводится.
 */
const store = useMood()
const s = store.state

function pair(id: string) {
  if (!s.comparisons[id]) s.comparisons[id] = emptyComparison()
  return s.comparisons[id]
}

function onAnswer(id: string, v: string | string[]) {
  pair(id).answer = String(v)
  store.saveSection('colors')
}

function onConfidence(id: string, v: string | string[]) {
  pair(id).confidence = String(v)
  store.saveSection('colors')
}

function onNoticed(id: string, e: Event) {
  pair(id).noticed = (e.target as HTMLInputElement).value.slice(0, TEXT_MAX)
  store.saveSection('colors', 800)
}

function onObservation(key: 'black' | 'white' | 'metal', v: string | string[]) {
  s.observations[key] = String(v)
  store.saveSection('colors')
}
</script>

<template>
  <div class="cmp">
    <div class="cmp__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ COMPARE_TEXT.title }}</h2>
      <p class="mb-lead">{{ COMPARE_TEXT.lead }}</p>
      <p class="mb-note">{{ COMPARE_TEXT.note }}</p>
    </div>

    <section v-for="(c, i) in COMPARISONS" :key="c.id" class="cmp__pair" :aria-label="`${c.left} или ${c.right}`">
      <p class="mb-count">{{ i + 1 }} из {{ COMPARISONS.length }}</p>
      <div class="cmp__sw">
        <figure class="cmp__side">
          <span class="cmp__chip" :style="{ background: c.leftHex }" aria-hidden="true"></span>
          <figcaption>
            <b>{{ COMPARE_TEXT.leftName }}</b>
            <span>{{ c.left }}</span>
          </figcaption>
        </figure>
        <figure class="cmp__side">
          <span class="cmp__chip" :style="{ background: c.rightHex }" aria-hidden="true"></span>
          <figcaption>
            <b>{{ COMPARE_TEXT.rightName }}</b>
            <span>{{ c.right }}</span>
          </figcaption>
        </figure>
      </div>
      <MbOptions
        :name="`cmp-${c.id}`"
        :legend="COMPARE_TEXT.where"
        :legend-hidden="false"
        :options="COMPARISON_ANSWERS"
        :model-value="s.comparisons[c.id]?.answer ?? null"
        @update:model-value="(v) => onAnswer(c.id, v)"
      />
      <template v-if="s.comparisons[c.id]?.answer">
        <label class="mb-field">
          <span class="mb-label">{{ COMPARE_TEXT.noticed }}</span>
          <input
            class="mb-input"
            type="text"
            :maxlength="TEXT_MAX"
            :placeholder="COMPARE_TEXT.noticedPlaceholder"
            :value="s.comparisons[c.id]?.noticed ?? ''"
            @input="onNoticed(c.id, $event)"
          />
        </label>
        <MbOptions
          :name="`cmp-${c.id}-conf`"
          :legend="COMPARE_TEXT.confidence"
          :legend-hidden="false"
          :options="CONFIDENCE"
          :model-value="s.comparisons[c.id]?.confidence ?? null"
          @update:model-value="(v) => onConfidence(c.id, v)"
        />
      </template>
    </section>

    <section class="cmp__obs" :aria-label="COMPARE_TEXT.obsTitle">
      <div class="cmp__head">
        <h3 class="cmp__title">{{ COMPARE_TEXT.obsTitle }}</h3>
        <p class="mb-help">{{ COMPARE_TEXT.obsLead }}</p>
      </div>
      <MbOptions
        v-for="o in OBSERVATIONS"
        :key="o.key"
        :name="`obs-${o.key}`"
        :legend="o.question"
        :legend-hidden="false"
        :options="o.options"
        :model-value="s.observations[o.key] ?? null"
        @update:model-value="(v) => onObservation(o.key, v)"
      />
    </section>
  </div>
</template>

<style scoped>
.cmp {
  display: grid;
  gap: clamp(1.4rem, 4vw, 1.8rem);
}
.cmp__head {
  display: grid;
  gap: 0.55rem;
}
.cmp__pair,
.cmp__obs {
  display: grid;
  gap: 0.9rem;
  padding-top: 1.1rem;
  border-top: 1px solid var(--line);
}
.cmp__sw {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.6rem;
}
.cmp__side {
  margin: 0;
  display: grid;
  gap: 0.45rem;
}
.cmp__chip {
  display: block;
  aspect-ratio: 4 / 3;
  border-radius: var(--r-md);
  box-shadow: inset 0 0 0 1px rgb(0 0 0 / 0.12);
}
.cmp__side figcaption {
  display: grid;
  gap: 0.1rem;
  font-size: var(--step--1);
  line-height: 1.3;
}
.cmp__side figcaption span {
  color: var(--muted);
}
.cmp__title {
  font-size: var(--step-1);
  font-weight: 700;
}
</style>
