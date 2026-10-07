<script setup lang="ts">
import { computed } from 'vue'

import { parseCaption } from '../../lib/autopost'

/**
 * Превью поста так, как его увидят в канале: фото сверху, подпись под ним, одна кнопка-ссылка
 * под сообщением (§5). Подпись рендерится текстовыми узлами (parseCaption), без v-html.
 */
const props = defineProps<{
  caption: string
  imageUrl?: string | null
  button: string
  /** Приглушить превью, пока едет новое (сервер ещё не ответил). */
  stale?: boolean
}>()

const segments = computed(() => parseCaption(props.caption))
</script>

<template>
  <figure class="tg" :class="{ stale }" aria-label="Так пост будет выглядеть в Telegram">
    <div class="tg__bubble">
      <img v-if="imageUrl" :src="imageUrl" alt="" class="tg__photo" loading="lazy" />
      <div v-else class="tg__photo tg__photo--empty" aria-hidden="true">креатив</div>
      <figcaption class="tg__caption">
        <template v-if="segments.length">
          <span
            v-for="(seg, i) in segments"
            :key="i"
            :class="{ b: seg.b, i: seg.i, u: seg.u, s: seg.s }"
            >{{ seg.text }}</span
          >
        </template>
        <span v-else class="tg__empty">Подпись пустая</span>
      </figcaption>
    </div>
    <div class="tg__button" aria-hidden="true">{{ button }} ↗</div>
  </figure>
</template>

<style scoped>
/* Цвета Telegram здесь намеренные: это превью чужого интерфейса, а не элемент CRM. Голубой фон
   канала и белый пузырь сразу отделяют «как увидят подписчики» от остальной страницы. */
.tg {
  --tg-bg: #c9d9e6;
  --tg-bubble: #ffffff;
  --tg-ink: #000000;
  --tg-btn: rgba(32, 52, 72, 0.5);
  display: grid;
  gap: 4px;
  padding: var(--s-4);
  border-radius: var(--r-md);
  background: var(--tg-bg);
  transition: opacity var(--dur-1) var(--ease-out);
}
.tg.stale {
  opacity: 0.6;
}
.tg__bubble {
  max-width: 340px;
  border-radius: 14px;
  overflow: hidden;
  background: var(--tg-bubble);
  box-shadow: 0 1px 1px rgba(0, 0, 0, 0.12);
}
.tg__photo {
  width: 100%;
  aspect-ratio: 4 / 5;
  object-fit: cover;
  background: #e8edf1;
}
.tg__photo--empty {
  display: grid;
  place-items: center;
  color: #7a8a99;
  font-size: var(--t-cap);
}
.tg__caption {
  padding: 8px 10px 10px;
  color: var(--tg-ink);
  font-family: -apple-system, system-ui, 'Segoe UI', Roboto, sans-serif;
  font-size: 14px;
  line-height: 1.38;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.tg__empty {
  color: #8a96a3;
}
.b {
  font-weight: 700;
}
.i {
  font-style: italic;
}
.u {
  text-decoration: underline;
}
.s {
  text-decoration: line-through;
}
.u.s {
  text-decoration: underline line-through;
}
.tg__button {
  max-width: 340px;
  padding: 9px 12px;
  border-radius: 10px;
  background: var(--tg-btn);
  color: #fff;
  font-family: -apple-system, system-ui, 'Segoe UI', Roboto, sans-serif;
  font-size: 14px;
  font-weight: 500;
  text-align: center;
}
@media (prefers-reduced-motion: reduce) {
  .tg {
    transition: none;
  }
}
</style>
