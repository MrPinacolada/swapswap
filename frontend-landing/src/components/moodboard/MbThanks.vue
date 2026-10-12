<script setup lang="ts">
import MbCollage from './MbCollage.vue'
import { THANKS } from '../../lib/moodboard/content'

/**
 * Финал. После отправки больше ничего: анкету не открыть и не посмотреть (спека §1). Блок про
 * приложение без просьб (гейт PM 10.10; ранбук 9: любая просьба портит метрику про сторис).
 * Ссылка обычная, не RouterLink: метки визита ловит captureUtm() на полной загрузке страницы.
 */
</script>

<template>
  <div class="th">
    <MbCollage compact />
    <h2 class="th__h mb-focus" tabindex="-1">{{ THANKS.title }}</h2>
    <p class="th__t">{{ THANKS.text }}</p>

    <aside class="th__app" aria-labelledby="mb-thanks-app">
      <h3 id="mb-thanks-app" class="th__appH">{{ THANKS.appTitle }}</h3>
      <p class="th__appT">{{ THANKS.appText }}</p>
      <a class="btn btn--ghost th__link" :href="THANKS.appHref">{{ THANKS.appLink }}</a>
    </aside>
  </div>
</template>

<style scoped>
.th {
  display: grid;
  gap: 1rem;
  padding-top: 0.4rem;
}
.th__h {
  font-family: var(--font-display);
  font-weight: 800;
  font-size: clamp(1.8rem, 1.3rem + 2.2vw, 2.6rem);
  line-height: 1.02;
  letter-spacing: -0.03em;
}
.th__h:focus {
  outline: none;
}
.th__t {
  font-size: var(--step-1);
  line-height: 1.45;
}
.th__app {
  display: grid;
  gap: 0.5rem;
  justify-items: start;
  margin-top: clamp(1.2rem, 4vw, 2rem);
  padding: clamp(1.1rem, 4vw, 1.5rem);
  border-radius: var(--r-xl);
  background: var(--surface);
  box-shadow: var(--shadow-card);
}
.th__appH {
  font-size: var(--step-1);
  font-weight: 700;
}
.th__appT {
  color: var(--muted);
  max-width: 40ch;
}
.th__link {
  margin-top: 0.4rem;
  text-decoration: none;
}
</style>
