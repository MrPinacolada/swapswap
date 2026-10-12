<script setup lang="ts">
import { computed } from 'vue'
import PhIcon from '../home/PhIcon.vue'
import { MARKS, RATE, type Mark, type RateTexts } from '../../lib/moodboard/content'
import { TEXT_MAX, type RateAnswer } from '../../lib/moodboard/model'

/**
 * Оценка «Нравится / Нейтрально / Не моё» и поле «что именно да, что нет» (ранбук 4.1).
 *
 * Подписи у кнопок вместо голых эмодзи (UX-гейт 10.10): эмодзи читаются по-разному, а «😐»
 * многие понимают как «не моё». Иконки из набора лендинга (Phosphor), не эмодзи-шрифт.
 *
 * Поле раскрывается после любой оценки: ранбук читает из «Не моё» и «а вот это да», поэтому
 * после «Не моё» оно тоже есть, просто необязательное.
 *
 * `change(value, typing)`: `typing` — человек набирает текст; родитель сохраняет с задержкой,
 * чтобы не слать PATCH на каждую букву. Клик по оценке и чипу уходит сразу.
 *
 * Без чипов (доски направлений, владелец 12.10) остаётся только текст: подпись и подсказка
 * встают прямо над полем, тексты приходят в `texts`.
 */
const props = withDefaults(
  defineProps<{
    name: string
    chips?: string[]
    modelValue: RateAnswer
    /** Показать ошибку «нужен чип или текст» (после попытки пройти дальше). */
    showError?: boolean
    texts?: RateTexts
  }>(),
  { chips: () => [], showError: false, texts: () => RATE },
)
const emit = defineEmits<{ change: [value: RateAnswer, typing: boolean] }>()

const required = computed(() => props.modelValue.mark === 'love' || props.modelValue.mark === 'meh')
const helpId = computed(() => `${props.name}-help`)
const hint = computed(() => (required.value ? props.texts.hintRequired : props.texts.hintOptional))

function setMark(mark: Mark) {
  emit('change', { ...props.modelValue, mark }, false)
}

function toggleChip(chip: string, on: boolean) {
  const chips = on
    ? [...props.modelValue.chips, chip]
    : props.modelValue.chips.filter((c) => c !== chip)
  emit('change', { ...props.modelValue, chips }, false)
}

function setText(text: string) {
  emit('change', { ...props.modelValue, text: text.slice(0, TEXT_MAX) }, true)
}

const iconOf = (m: (typeof MARKS)[number], on: boolean) =>
  m.icon === 'heart' && on ? 'heart-fill' : m.icon
</script>

<template>
  <div class="rate">
    <p v-if="texts.prompt" class="rate__prompt" aria-hidden="true">{{ texts.prompt }}</p>
    <fieldset class="rate__marks">
      <legend class="mb-sr">{{ texts.prompt ?? texts.legend }}</legend>
      <label v-for="m in MARKS" :key="m.value" class="rate__mark">
        <input
          type="radio"
          :name="`${name}-mark`"
          :value="m.value"
          :checked="modelValue.mark === m.value"
          @change="setMark(m.value)"
        />
        <span class="rate__face">
          <PhIcon class="rate__icon" :name="iconOf(m, modelValue.mark === m.value)" />
          <span>{{ m.label }}</span>
        </span>
      </label>
    </fieldset>

    <Transition name="rate-reveal">
      <div v-if="modelValue.mark" class="rate__comment">
        <fieldset v-if="chips.length" class="mb-field">
          <legend class="mb-label">{{ texts.commentLabel }}</legend>
          <p :id="helpId" class="mb-help">{{ hint }}</p>
          <ul class="mb-chips rate__chips">
            <li v-for="c in chips" :key="c" class="mb-chip">
              <input
                type="checkbox"
                :checked="modelValue.chips.includes(c)"
                @change="toggleChip(c, ($event.target as HTMLInputElement).checked)"
              />
              <span>{{ c }}</span>
            </li>
          </ul>
        </fieldset>
        <label class="mb-field">
          <span v-if="chips.length" class="mb-sr">{{ texts.textLabel }}</span>
          <template v-else>
            <span class="mb-label">{{ texts.commentLabel }}</span>
            <span class="mb-help">{{ hint }}</span>
          </template>
          <textarea
            class="mb-input"
            rows="3"
            :maxlength="TEXT_MAX"
            :value="modelValue.text"
            :placeholder="texts.placeholder"
            :aria-describedby="chips.length ? helpId : undefined"
            :aria-invalid="showError && required ? 'true' : undefined"
            @input="setText(($event.target as HTMLTextAreaElement).value)"
          />
          <span v-if="modelValue.text.length > 240" class="mb-counter">
            {{ modelValue.text.length }} / {{ TEXT_MAX }}
          </span>
        </label>
        <p v-if="showError && required" class="mb-error" role="alert">{{ texts.error }}</p>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.rate {
  display: grid;
  gap: 1.1rem;
}

.rate__prompt {
  margin-bottom: -0.35rem;
  font-weight: 600;
  color: var(--ink);
}

.rate__marks {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0.5rem;
  margin: 0;
  padding: 0;
  border: 0;
  min-width: 0;
}
.rate__mark {
  position: relative;
  display: flex;
}
.rate__mark input {
  position: absolute;
  inset: 0;
  z-index: 1;
  width: 100%;
  height: 100%;
  margin: 0;
  opacity: 0;
  cursor: pointer;
}
.rate__face {
  flex: 1;
  display: grid;
  justify-items: center;
  align-content: center;
  gap: 0.3rem;
  min-height: 72px;
  padding: 0.6rem 0.3rem;
  border-radius: var(--r-md);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
  color: var(--ink);
  font-size: var(--step--1);
  font-weight: 600;
  line-height: 1.2;
  text-align: center;
  transition: background var(--dur-1) var(--ease-out), color var(--dur-1) var(--ease-out),
    box-shadow var(--dur-1) var(--ease-out), transform var(--dur-1) var(--ease-out);
}
.rate__icon {
  font-size: 1.45rem;
  color: var(--primary-deep);
  transition: color var(--dur-1) var(--ease-out), transform var(--dur-2) var(--ease-out);
}
.rate__mark input:checked + .rate__face {
  background: var(--primary-deep);
  box-shadow: inset 0 0 0 1.5px var(--primary-deep), var(--shadow-accent);
  color: var(--surface);
}
.rate__mark input:checked + .rate__face .rate__icon {
  color: var(--surface);
  transform: scale(1.12);
}
.rate__mark input:focus-visible + .rate__face {
  outline: 2px solid var(--primary);
  outline-offset: 3px;
}
.rate__mark input:active + .rate__face {
  transform: scale(0.97);
}
@media (hover: hover) {
  .rate__mark input:not(:checked):hover + .rate__face {
    box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--primary-deep) 55%, transparent);
  }
}

.rate__comment {
  display: grid;
  gap: 0.9rem;
}

.rate-reveal-enter-active {
  transition: opacity var(--dur-2) var(--ease-out), transform var(--dur-2) var(--ease-out);
}
.rate-reveal-enter-from {
  opacity: 0;
  transform: translateY(8px);
}

@media (prefers-reduced-motion: reduce) {
  .rate__face,
  .rate__icon,
  .rate-reveal-enter-active {
    transition: none;
  }
  .rate__mark input:checked + .rate__face .rate__icon,
  .rate__mark input:active + .rate__face {
    transform: none;
  }
}
</style>
