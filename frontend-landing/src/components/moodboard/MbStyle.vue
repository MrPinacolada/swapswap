<script setup lang="ts">
import { computed } from 'vue'
import MbBoard from './MbBoard.vue'
import MbOptions from './MbOptions.vue'
import {
  BOARD,
  DIRECTIONS,
  OCCASIONS,
  REACTIONS,
  REACTIONS_WITH_OCCASIONS,
  STYLE_TEXT,
  WEARING,
  boardSrc,
  type Reaction,
} from '../../lib/moodboard/content'
import { OWN_MAX, TEXT_MAX, emptyStyle } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 2, одно направление (v2.4): доска, одна реакция из пяти, для «мой стиль» и «хочу
 * попробовать» ещё «когда» и «уже ношу», и два поля «нравится / не нравится».
 *
 * «Мой стиль» и «красиво, но не для меня» — разные статусы для ChatGPT (self против
 * aesthetic_like), поэтому подписи под реакциями объясняют разницу прямо в строке. Поля текста
 * видны всегда: деталь можно отметить и у «не моё» (v2.4, шаг 2).
 */
const props = defineProps<{ n: number }>()
const store = useMood()
const s = store.state

const dir = computed(() => DIRECTIONS.find((d) => d.n === props.n)!)
const answer = computed(() => s.styles[props.n])
const reaction = computed(() => answer.value?.reaction ?? null)
const withOccasions = computed(() => !!reaction.value && REACTIONS_WITH_OCCASIONS.includes(reaction.value))

function row() {
  if (!s.styles[props.n]) s.styles[props.n] = emptyStyle()
  return s.styles[props.n]
}

function onReaction(v: string | string[]) {
  const a = row()
  a.reaction = String(v) as Reaction
  store.saveSection('styles')
}

function onOccasions(v: string | string[]) {
  row().occasions = Array.isArray(v) ? v : [v]
  store.saveSection('styles')
}

function onWearing(v: string | string[]) {
  row().wearing = String(v)
  store.saveSection('styles')
}

function onText(field: 'liked' | 'disliked' | 'occasionOther', e: Event) {
  const max = field === 'occasionOther' ? OWN_MAX : TEXT_MAX
  row()[field] = (e.target as HTMLInputElement | HTMLTextAreaElement).value.slice(0, max)
  store.saveSection('styles', 800)
}
</script>

<template>
  <div class="st">
    <MbBoard
      :key="`board-${dir.n}`"
      :src="boardSrc(dir.n)"
      :next="dir.n < DIRECTIONS.length ? boardSrc(dir.n + 1) : undefined"
      :title="dir.title"
      :desc="dir.desc"
      :alt="BOARD.alt(dir)"
    />

    <MbOptions
      :name="`style-${dir.n}`"
      :legend="STYLE_TEXT.reaction"
      :legend-hidden="false"
      :options="REACTIONS"
      :model-value="reaction"
      @update:model-value="onReaction"
    />

    <div v-if="withOccasions" class="st__more">
      <MbOptions
        :name="`style-${dir.n}-occ`"
        :legend="STYLE_TEXT.occasions"
        :legend-hidden="false"
        :options="OCCASIONS"
        :model-value="answer?.occasions ?? []"
        multiple
        @update:model-value="onOccasions"
      >
        <template #after-other>
          <label v-if="answer?.occasions.includes('other')" class="mb-field">
            <span class="mb-sr">{{ STYLE_TEXT.occasionOther }}</span>
            <input
              class="mb-input"
              type="text"
              :maxlength="OWN_MAX"
              :placeholder="STYLE_TEXT.occasionOther"
              :value="answer?.occasionOther ?? ''"
              @input="onText('occasionOther', $event)"
            />
          </label>
        </template>
      </MbOptions>
      <p class="mb-help st__hint">{{ STYLE_TEXT.occasionsHint }}</p>

      <template v-if="reaction === 'self_style'">
        <MbOptions
          :name="`style-${dir.n}-wear`"
          :legend="STYLE_TEXT.wearing"
          :legend-hidden="false"
          :options="WEARING"
          :model-value="answer?.wearing ?? null"
          @update:model-value="onWearing"
        />
        <p class="mb-help st__hint">{{ STYLE_TEXT.wearingHint }}</p>
      </template>
    </div>

    <div class="st__texts">
      <label class="mb-field">
        <span class="mb-label">{{ STYLE_TEXT.liked }}</span>
        <textarea
          class="mb-input"
          rows="2"
          :maxlength="TEXT_MAX"
          :placeholder="STYLE_TEXT.likedHint"
          :value="answer?.liked ?? ''"
          @input="onText('liked', $event)"
        ></textarea>
      </label>
      <label class="mb-field">
        <span class="mb-label">{{ STYLE_TEXT.disliked }}</span>
        <textarea
          class="mb-input"
          rows="2"
          :maxlength="TEXT_MAX"
          :placeholder="STYLE_TEXT.dislikedHint"
          :value="answer?.disliked ?? ''"
          @input="onText('disliked', $event)"
        ></textarea>
      </label>
      <p class="mb-help">{{ STYLE_TEXT.textsLead }}</p>
    </div>
  </div>
</template>

<style scoped>
.st {
  display: grid;
  gap: clamp(1.2rem, 4vw, 1.5rem);
}
.st__more,
.st__texts {
  display: grid;
  gap: 0.9rem;
  padding-top: 1.1rem;
  border-top: 1px solid var(--line);
}
/* Подсказка прижата к своей группе: отступ сетки делил бы её поровну с соседней. */
.st__hint {
  margin-top: -0.5rem;
}
</style>
