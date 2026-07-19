<script setup lang="ts">
import MarkerText from './MarkerText.vue'
import { useLegalModal } from '../lib/useLegalModal'
import { APK_URL, APK_READY } from '../lib/apk'

const { open } = useLegalModal()
</script>

<template>
  <section id="download" class="cta">
    <div class="container cta__inner reveal">
      <p class="cta__kicker">Москва · Питер · Казань · по районам</p>
      <h2 class="cta__big">Твой шкаф<br />скажет <MarkerText>спасибо</MarkerText></h2>
      <p class="cta__lead">
        Вещи вернутся в жизнь, соседи будут рады, ты получишь баллы активности. Это не маркетплейс,
        это гардероб. Наш гардероб.
      </p>
      <a v-if="APK_READY" :href="APK_URL" class="btn btn--primary cta__btn">Скачать APK</a>
      <span v-else class="btn btn--primary cta__btn cta__btn--soon" aria-disabled="true">Скоро будет доступно</span>
      <p class="cta__micro">
        Android · ~60 МБ · 18+. Устанавливая, ты соглашаешься с
        <button type="button" class="cta__legal" @click="open('privacy')">Политикой конфиденциальности</button>
        и
        <button type="button" class="cta__legal" @click="open('tos')">Пользовательским соглашением</button>.
      </p>
    </div>
  </section>
</template>

<style scoped>
.cta { padding-block: clamp(3.5rem, 9vw, 7rem); overflow: clip; }
.cta__inner { text-align: center; display: grid; justify-items: center; }
.cta__kicker {
  font-family: var(--font-body);
  font-weight: 600;
  font-size: var(--step--1);
  color: var(--primary);
  text-transform: uppercase;
  letter-spacing: 0.06em;
}
.cta__big {
  font-family: var(--font-display);
  font-weight: 800;
  text-transform: uppercase;
  font-size: clamp(2.6rem, 1rem + 8vw, 6.5rem);
  line-height: 0.95;
  letter-spacing: -0.035em;
  margin-top: 1.1rem;
}
.cta__lead { margin-top: 1.4rem; max-width: 40ch; color: var(--muted); font-size: var(--step-1); }
.cta__btn { margin-top: 2rem; padding-inline: 2.6rem; }
/* QS-L25: no APK configured → disabled «soon» state, never an inert '#' link. */
.cta__btn--soon { opacity: 0.55; pointer-events: none; }
.cta__micro { margin-top: 1rem; font-size: var(--step--1); color: var(--muted); max-width: 46ch; line-height: 1.5; }
.cta__micro a { color: var(--primary-deep); }
.cta__legal {
  appearance: none;
  border: 0;
  background: none;
  padding: 0;
  font: inherit;
  color: var(--primary-deep);
  font-weight: 600;
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, var(--primary-deep) 35%, transparent);
  text-underline-offset: 3px;
  cursor: pointer;
  transition: text-decoration-color var(--dur-1) var(--ease-out);
}
.cta__legal:hover { text-decoration-color: var(--primary-deep); }
</style>
