<script setup lang="ts">
import { computed, ref } from 'vue'
import { COLORS, COLORS_TEXT, FAVORITE_COLORS_MAX } from '../../lib/moodboard/content'
import { COLOR_OWN_MAX, TEXT_MAX } from '../../lib/moodboard/model'
import { useMood } from '../../lib/moodboard/store'

/**
 * Шаг 5, любимые цвета (v2.4): до трёх оттенков из палитры или своими словами, отдельно от
 * наблюдений у лица (они на следующем экране). Плюс необязательный «цвет, которого не хочешь».
 *
 * Образец — кнопка-переключатель с подписью: цвет без названия не прочитать скринридеру и не
 * отличить на плохом экране. Потолок общий для палитры и своих оттенков; при достигнутом кнопка
 * не выключается намертво, а говорит, что делать.
 */
const store = useMood()
const s = store.state

const own = ref('')
const flash = ref(false)

const count = computed(() => s.favorites.length)
const isOn = (slug: string) => s.favorites.some((f) => f.slug === slug)
const ownPicks = computed(() => s.favorites.filter((f) => f.own))

function toggle(slug: string) {
  const i = s.favorites.findIndex((f) => f.slug === slug)
  if (i >= 0) {
    s.favorites.splice(i, 1)
    flash.value = false
  } else {
    if (count.value >= FAVORITE_COLORS_MAX) {
      flash.value = true
      return
    }
    s.favorites.push({ slug })
    flash.value = false
  }
  store.saveSection('colors')
}

function addOwn() {
  const text = own.value.trim().slice(0, COLOR_OWN_MAX)
  if (!text) return
  if (count.value >= FAVORITE_COLORS_MAX) {
    flash.value = true
    return
  }
  if (!s.favorites.some((f) => f.own === text)) s.favorites.push({ own: text })
  own.value = ''
  flash.value = false
  store.saveSection('colors')
}

function removeOwn(text: string) {
  const i = s.favorites.findIndex((f) => f.own === text)
  if (i >= 0) s.favorites.splice(i, 1)
  flash.value = false
  store.saveSection('colors')
}

function onAvoid(e: Event) {
  s.avoid = (e.target as HTMLTextAreaElement).value.slice(0, TEXT_MAX)
  store.saveSection('colors', 800)
}
</script>

<template>
  <div class="co">
    <div class="co__head">
      <h2 class="mb-h mb-focus" tabindex="-1">{{ COLORS_TEXT.title }}</h2>
      <p class="mb-lead">{{ COLORS_TEXT.lead }}</p>
    </div>

    <p class="co__count" aria-live="polite">{{ COLORS_TEXT.selectedLabel(count) }}</p>
    <p v-if="flash" class="mb-error" role="alert">{{ COLORS_TEXT.limit }}</p>

    <ul class="co__grid">
      <li v-for="c in COLORS" :key="c.value">
        <button
          type="button"
          class="co__sw"
          :aria-pressed="isOn(c.value)"
          :aria-disabled="count >= FAVORITE_COLORS_MAX && !isOn(c.value) ? 'true' : undefined"
          @click="toggle(c.value)"
        >
          <span class="co__dot" :style="{ background: c.hex }" aria-hidden="true"></span>
          <span class="co__name">{{ c.label }}</span>
        </button>
      </li>
    </ul>

    <div class="mb-field">
      <label class="mb-label" for="mb-color-own">{{ COLORS_TEXT.ownLabel }}</label>
      <div class="co__own">
        <input
          id="mb-color-own"
          v-model="own"
          class="mb-input"
          type="text"
          :maxlength="COLOR_OWN_MAX"
          :placeholder="COLORS_TEXT.ownPlaceholder"
          @keydown.enter.prevent="addOwn"
        />
        <button type="button" class="btn btn--ghost co__add" :disabled="!own.trim()" @click="addOwn">
          {{ COLORS_TEXT.ownAdd }}
        </button>
      </div>
      <ul v-if="ownPicks.length" class="mb-chips">
        <li v-for="f in ownPicks" :key="f.own" class="mb-chip co__chip">
          <span>{{ f.own }}</span>
          <button type="button" class="co__x" :aria-label="`Убрать «${f.own}»`" @click="removeOwn(f.own ?? '')">
            ×
          </button>
        </li>
      </ul>
    </div>

    <label class="mb-field co__avoid">
      <span class="mb-label">{{ COLORS_TEXT.avoid }}</span>
      <textarea
        class="mb-input"
        rows="2"
        :maxlength="TEXT_MAX"
        :placeholder="COLORS_TEXT.avoidPlaceholder"
        :value="s.avoid"
        @input="onAvoid"
      ></textarea>
    </label>
  </div>
</template>

<style scoped>
.co {
  display: grid;
  gap: 1.1rem;
}
.co__head {
  display: grid;
  gap: 0.6rem;
}
.co__count {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--muted);
}
/* Кружок сверху, подпись под ним: в строку «Терракотовый» и «Серебристый» на 390 px вылезали из
   плашки. 96 px — три колонки и на 360. */
.co__grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(96px, 1fr));
  gap: 0.5rem;
  padding: 0;
  margin: 0;
  list-style: none;
}
.co__sw {
  display: grid;
  justify-items: center;
  align-content: start;
  gap: 0.4rem;
  width: 100%;
  height: 100%;
  min-height: 76px;
  padding: 0.65rem 0.35rem 0.55rem;
  border: 0;
  border-radius: var(--r-md);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
  color: var(--ink);
  text-align: center;
  font-size: var(--step--1);
  font-weight: 500;
  line-height: 1.2;
  transition: box-shadow var(--dur-1) var(--ease-out), background var(--dur-1) var(--ease-out);
}
/* Выбор — рамкой и фоном, без жирного: жирная подпись шире и переносилась бы иначе. */
.co__sw[aria-pressed='true'] {
  background: color-mix(in srgb, var(--primary-deep) 7%, var(--surface));
  box-shadow: inset 0 0 0 2px var(--primary-deep), var(--shadow-card);
}
.co__sw[aria-disabled='true'] {
  cursor: not-allowed;
  opacity: 0.55;
}
.co__dot {
  width: 30px;
  height: 30px;
  border-radius: var(--r-pill);
  box-shadow: inset 0 0 0 1px rgb(0 0 0 / 0.14);
}
.co__name {
  max-width: 100%;
  overflow-wrap: anywhere;
  hyphens: auto;
}
.co__own {
  display: flex;
  gap: 0.5rem;
}
.co__own .mb-input {
  flex: 1;
  min-width: 0;
}
.co__add {
  flex: none;
  min-height: 48px;
  padding-inline: 1rem;
}
.co__chip {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
}
.co__x {
  display: grid;
  place-items: center;
  min-width: 32px;
  min-height: 32px;
  border: 0;
  background: none;
  color: var(--muted);
  font-size: 1.2rem;
  line-height: 1;
}
.co__avoid {
  padding-top: 0.4rem;
}
@media (hover: hover) {
  .co__sw:not([aria-pressed='true']):not([aria-disabled='true']):hover {
    box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--primary-deep) 55%, transparent);
  }
}
@media (prefers-reduced-motion: reduce) {
  .co__sw {
    transition: none;
  }
}
</style>
