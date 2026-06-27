<script setup lang="ts">
import { useLegalModal } from '../lib/useLegalModal'

const { open } = useLegalModal()

const steps = [
  { n: 1, text: 'Нажми «Забрать APK», файл начнёт грузиться, как любой из интернета.' },
  { n: 2, text: 'Открой его в уведомлениях или в «Загрузках», найдёшь по названию SWAP.' },
  { n: 3, text: 'Андроид спросит: «точно ставим?» Да, точно. Это не вирус, просто приложение мимо магазина. Жми «Установить».' },
  { n: 4, text: 'Готово. Открывай и заходи по номеру телефона. Никаких логинов.' },
]
const badges = ['Подписано ключом', 'Данные в России · 152-ФЗ', 'Мимо магазина это норма']
</script>

<template>
  <section id="install" class="section">
    <div class="container">
      <div class="install">
        <div class="install__pitch reveal">
          <h2>Как скачать. <span class="q">Ничего страшного.</span></h2>
          <p class="lead">
            SWAP живёт мимо Google Play, как приложения российских банков. Это обычно и безопасно.
            Дальше по шагам.
          </p>
          <a href="#" class="btn btn--primary install__btn">Забрать APK</a>
          <p class="install__micro">Android · ~50 МБ · 18+ · без регистрации в магазине</p>
          <p class="install__consent">
            Скачивая приложение, вы соглашаетесь с
            <button type="button" class="install__legal" @click="open('privacy')">Политикой конфиденциальности</button>
            и
            <button type="button" class="install__legal" @click="open('tos')">Пользовательским соглашением</button>.
          </p>
          <ul class="badges">
            <li v-for="b in badges" :key="b">{{ b }}</li>
          </ul>
        </div>

        <ol class="steps reveal">
          <li v-for="s in steps" :key="s.n" class="step">
            <span class="step__n">{{ s.n }}</span>
            <p class="step__text">{{ s.text }}</p>
          </li>
        </ol>
      </div>

      <p class="install__note reveal">
        <strong>У тебя Xiaomi?</strong> Один раз разреши установку из неизвестных источников в
        настройках, и забудешь об этом. Каждую версию мы подписываем криптографическим ключом, как и
        приложения в магазинах: выйдем в RuStore и Google Play, перейдёшь туда ради удобства.
      </p>
    </div>
  </section>
</template>

<style scoped>
.install {
  display: grid;
  gap: clamp(2rem, 5vw, 4rem);
  align-items: start;
}
@media (min-width: 840px) {
  .install { grid-template-columns: 0.92fr 1.08fr; }
}

.install__pitch { max-width: 46ch; }
.install__pitch h2 { font-size: var(--step-3); }
.q { color: var(--accent-deep); }
.install__pitch .lead { margin-top: 0.9rem; }
.install__btn { margin-top: 1.6rem; padding-inline: 2rem; }
.install__micro { margin-top: 0.7rem; font-size: var(--step--1); color: var(--muted); }
.install__consent {
  margin-top: 0.55rem;
  max-width: 44ch;
  font-size: var(--step--1);
  line-height: 1.5;
  color: var(--muted); /* #6b5e64 on --bg = 5.27:1 (AA) */
}
.install__legal {
  appearance: none;
  border: 0;
  background: none;
  padding: 0;
  font: inherit;
  color: var(--primary-deep); /* on --bg = 5.73:1 */
  font-weight: 600;
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, var(--primary-deep) 35%, transparent);
  text-underline-offset: 3px;
  cursor: pointer;
  transition: text-decoration-color var(--dur-1) var(--ease-out);
}
.install__legal:hover { text-decoration-color: var(--primary-deep); }

.badges { list-style: none; padding: 0; margin: 1.5rem 0 0; display: flex; flex-wrap: wrap; gap: 0.5rem; }
.badges li {
  font-size: var(--step--1);
  font-weight: 600;
  padding: 0.42em 0.85em;
  border-radius: var(--r-pill);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
  color: var(--ink);
}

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
.step { position: relative; display: grid; grid-template-columns: 34px 1fr; gap: 1rem; align-items: start; }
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
/* Outline numerals — a quiet "instructions" stepper, not a third peak (keeps Points/Safety as the peaks). */
.step__n {
  position: relative;
  z-index: 1;
  width: 34px;
  height: 34px;
  display: grid;
  place-items: center;
  border-radius: var(--r-pill);
  background: var(--surface);
  color: var(--accent-deep);
  box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--accent) 45%, var(--line));
  font-family: var(--font-display);
  font-weight: 700;
  font-size: var(--step-0);
}
.step__text { font-size: var(--step-0); padding-top: 0.45rem; }

.install__note {
  margin-top: clamp(1.8rem, 4vw, 2.6rem);
  padding: 1.2rem 1.4rem;
  border-radius: var(--r-md);
  background: var(--surface-sunk);
  font-size: var(--step--1);
  max-width: 74ch;
}
</style>
