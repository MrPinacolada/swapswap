<script setup lang="ts">
import { computed } from 'vue'
import MbOptions from './MbOptions.vue'
import { PICK_HINT, S2_WHERE, SELF, SELF_TEXT, type SelfKey } from '../../lib/moodboard/content'
import { OWN_MAX, TEXT_MAX, emptySelf } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 3, один вопрос S1–S7 (v2.4). Вопросы независимые: никаких полюсов и итоговых «типов».
 *
 * Исключающие варианты («Затрудняюсь», «Ничего из перечисленного») снимают остальные, а любой
 * другой вариант снимает исключающий: так человек не упирается в отказ сервера, а ответ остаётся
 * однозначным. S5 — один вариант, радио.
 */
const props = defineProps<{ qkey: SelfKey }>()
const store = useMood()
const s = store.state

const q = computed(() => SELF.find((x) => x.key === props.qkey)!)
const answer = computed(() => s.self[props.qkey])
const single = computed(() => q.value.max === 1)
const picked = computed(() => answer.value?.options ?? [])

const hint = computed(() => {
  if (single.value) return PICK_HINT.one
  return q.value.max ? PICK_HINT.upTo(q.value.max) : PICK_HINT.any
})

const showWhere = computed(
  () => props.qkey === 'S2' && picked.value.some((v) => !q.value.exclusive.includes(v)),
)

function row() {
  if (!s.self[props.qkey]) s.self[props.qkey] = emptySelf()
  return s.self[props.qkey]!
}

function onOptions(v: string | string[]) {
  const a = row()
  if (!Array.isArray(v)) {
    a.options = [v]
  } else {
    const added = v.find((x) => !a.options.includes(x))
    a.options =
      added && q.value.exclusive.includes(added)
        ? [added]
        : v.filter((x) => !q.value.exclusive.includes(x))
  }
  if (!a.options.length || a.options.every((x) => q.value.exclusive.includes(x))) a.where = []
  store.saveSection('self_answers')
}

function onWhere(v: string | string[]) {
  row().where = Array.isArray(v) ? v : [v]
  store.saveSection('self_answers')
}

function onText(field: 'own' | 'tooMuch', e: Event) {
  const max = field === 'own' ? OWN_MAX : TEXT_MAX
  row()[field] = (e.target as HTMLInputElement | HTMLTextAreaElement).value.slice(0, max)
  store.saveSection('self_answers', 800)
}
</script>

<template>
  <div class="sf">
    <div class="sf__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ q.text }}</h2>
      <p class="mb-help">{{ hint }}</p>
      <p v-if="qkey === 'S1'" class="mb-help">{{ SELF_TEXT.lead }}</p>
      <p v-if="qkey === 'S6'" class="mb-help">{{ SELF_TEXT.s6Note }}</p>
    </div>

    <MbOptions
      :name="qkey"
      :legend="q.text"
      :options="q.options"
      :model-value="single ? (picked[0] ?? null) : picked"
      :multiple="!single"
      :max="q.max ?? 0"
      :limit-hint="q.max ? PICK_HINT.limit(q.max) : ''"
      :exclusive="q.exclusive"
      @update:model-value="onOptions"
    >
      <template #after-own>
        <label v-if="picked.includes('own')" class="mb-field">
          <span class="mb-sr">{{ SELF_TEXT.ownLabel }}</span>
          <input
            class="mb-input"
            type="text"
            :maxlength="OWN_MAX"
            :placeholder="q.ownPlaceholder"
            :value="answer?.own ?? ''"
            @input="onText('own', $event)"
          />
        </label>
      </template>
    </MbOptions>

    <MbOptions
      v-if="showWhere"
      name="S2-where"
      :legend="SELF_TEXT.s2Where"
      :legend-hidden="false"
      :options="S2_WHERE"
      :model-value="answer?.where ?? []"
      multiple
      @update:model-value="onWhere"
    />

    <label v-if="qkey === 'S7'" class="mb-field sf__more">
      <span class="mb-label">{{ SELF_TEXT.s7TooMuch }}</span>
      <textarea
        class="mb-input"
        rows="2"
        :maxlength="TEXT_MAX"
        :placeholder="SELF_TEXT.s7Placeholder"
        :value="answer?.tooMuch ?? ''"
        @input="onText('tooMuch', $event)"
      ></textarea>
    </label>
  </div>
</template>

<style scoped>
.sf {
  display: grid;
  gap: clamp(1.1rem, 4vw, 1.4rem);
}
.sf__head {
  display: grid;
  gap: 0.5rem;
}
.sf__more {
  padding-top: 0.4rem;
}
</style>
