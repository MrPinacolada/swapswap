<script setup lang="ts">
// Four-step install sequence. Numbers carry real meaning here (an ordered flow),
// so a true <ol> connected stepper is the right affordance, not decoration.
// Copy proactively defuses the Android "unknown source" warning at step 2/3 —
// install abandonment is the top funnel loss for a non-technical audience.
const steps = [
  {
    n: 1,
    text: 'Нажми «Скачать APK». Файл начнёт грузиться и появится в загрузках, как любой файл из интернета.',
  },
  {
    n: 2,
    text: 'Открой файл. Android предупредит, что приложение не из магазина. Это нормально, это настоящий SWAPSWAP.',
  },
  {
    n: 3,
    text: 'Разреши установку. Android подскажет сам: Настройки → Безопасность, или прямо в браузере, одной кнопкой.',
  },
  {
    n: 4,
    text: 'Установи и открой SWAPSWAP. Заходи по номеру телефона, никаких логинов и паролей.',
  },
]
</script>

<template>
  <ol class="steps">
    <li v-for="s in steps" :key="s.n" class="step">
      <span class="step__n" aria-hidden="true">{{ s.n }}</span>
      <p class="step__text">{{ s.text }}</p>
    </li>
  </ol>
</template>

<style scoped>
/* Connected vertical stepper — the line carries the eye down the path. */
.steps {
  --step-gap: clamp(1.1rem, 2.5vw, 1.7rem);
  position: relative;
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: var(--step-gap);
}
.step {
  position: relative;
  display: grid;
  grid-template-columns: 34px 1fr;
  gap: 1rem;
  align-items: start;
}
/* connector from each number to the next — none after the last, so the line stops at «4». */
.step:not(:last-child)::after {
  content: '';
  position: absolute;
  left: 16px;
  top: 17px;
  bottom: calc(-1 * (var(--step-gap) + 17px));
  width: 2px;
  background: color-mix(in srgb, var(--accent) 32%, var(--line));
}
/* Outline numerals — a quiet "instructions" stepper, not a third peak
   (keeps Points/Safety as the page's visual peaks). */
.step__n {
  position: relative;
  z-index: 1;
  width: 34px;
  height: 34px;
  display: grid;
  place-items: center;
  border-radius: var(--r-pill);
  background: var(--surface);
  color: var(--accent-deep); /* #a8425f on --surface ≈ 5.4:1 (AA) */
  box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--accent) 45%, var(--line));
  font-family: var(--font-display);
  font-weight: 700;
  font-size: var(--step-0);
}
.step__text {
  font-size: var(--step-0);
  padding-top: 0.45rem;
  color: var(--ink); /* #272128 on --bg = AAA */
}
</style>
