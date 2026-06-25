<script setup lang="ts">
import MarkerText from './MarkerText.vue'
</script>

<template>
  <section id="download" class="cta">
    <div class="container cta__inner reveal">
      <p class="cta__kicker">Москва · Питер · Казань — по районам</p>
      <h2 class="cta__big">Твой шкаф<br />скажет <MarkerText>спасибо</MarkerText></h2>
      <p class="cta__lead">
        Вещи вернутся в жизнь, соседи будут рады, ты получишь баллы активности. Это не маркетплейс —
        это гардероб. Наш гардероб.
      </p>
      <a href="#" class="btn btn--primary cta__btn">Забрать APK</a>
      <p class="cta__micro">
        Android · ~50 МБ · 18+. Устанавливая, ты соглашаешься с
        <a href="/privacy">Политикой конфиденциальности</a>.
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
.cta__micro { margin-top: 1rem; font-size: var(--step--1); color: var(--muted); }
.cta__micro a { color: var(--primary-deep); }
</style>
