<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import PhIcon from './PhIcon.vue'

// Вопросы главной (концепт 2026-09-26): записки в контуре, открыт один вопрос за раз, первый —
// сразу. Вопросы общие, про приложение целиком (owner 2026-09-26: в макете они были про запуск
// Shop). Факты сверены с продуктом: платная только примерка (/pricing), кнопка заявки «Хочу
// забрать», бельё и носки не принимаем (FAQ прежней главной, /darom).
const faqs = [
  { q: 'Что такое SWAP?', a: 'Приложение для гардероба. Вещи выбираешь свайпом в трёх лентах: одежда из магазинов, детское и вещи, которые люди отдают даром. Понравившееся кладёшь в гардероб и собираешь из него образы.' },
  { q: 'Это бесплатно?', a: 'Да, приложение бесплатное. В SWAP Даром вещи отдают и забирают без денег. В Shop и Kids покупаешь на сайте магазина по его цене, SWAP к ней ничего не добавляет. Платная только примерка, её цену видно заранее.' },
  { q: 'Как работают баллы?', a: 'Баллы приходят, когда твою вещь забрали, и немного дарим при регистрации. На них забираешь вещи в SWAP Даром. Это не деньги: их нельзя купить или передать, а за покупки в магазинах баллов нет.' },
  { q: 'Как забрать вещь даром?', a: 'Нажми «Хочу забрать». Когда хозяйка согласится отдать вещь тебе, откроется чат: там договариваетесь о времени и месте. Телефон и адрес давать не нужно.' },
  { q: 'Что можно отдать?', a: 'Одежду, обувь, сумки и аксессуары, взрослые и детские. Вещь должна быть чистой. Бельё и носки не принимаем, даже новые.' },
  { q: 'Как работает примерка?', a: 'Сфотографируйся один раз, и одежду из ленты можно примерить на себя, а потом собрать с ней образ в гардеробе. Цену примерки видно заранее.' },
]
// Записки лежат вразнобой; открытая выпрямляется.
const ROTS = ['-0.6deg', '0.5deg', '-0.3deg', '0.7deg', '-0.5deg', '0.4deg']

const open = ref(0)
const toggle = (i: number) => (open.value = open.value === i ? -1 : i)

// FAQPage JSON-LD из ТОГО ЖЕ массива, что на странице: поисковики требуют, чтобы разметка
// совпадала с видимым текстом (тот же приём, что в FaqSection прежней главной).
let ld: HTMLScriptElement | null = null
onMounted(() => {
  ld = document.createElement('script')
  ld.type = 'application/ld+json'
  ld.textContent = JSON.stringify({
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: faqs.map((f) => ({ '@type': 'Question', name: f.q, acceptedAnswer: { '@type': 'Answer', text: f.a } })),
  })
  document.head.appendChild(ld)
})
onUnmounted(() => ld?.remove())
</script>

<template>
  <section id="faq" class="faq">
    <div class="faq__inner">
      <h2 class="faq__title">Что обычно спрашивают</h2>
      <div class="faq__list">
        <div
          v-for="(f, i) in faqs"
          :key="f.q"
          class="note"
          :class="{ 'is-open': open === i }"
          :style="{ '--rot': open === i ? '0deg' : ROTS[i] }"
        >
          <button
            :id="`faq-q-${i}`"
            type="button"
            class="note__q"
            :aria-expanded="open === i"
            :aria-controls="`faq-a-${i}`"
            @click="toggle(i)"
          >
            <span>{{ f.q }}</span>
            <span class="note__icon" aria-hidden="true"><PhIcon :name="open === i ? 'minus' : 'plus'" /></span>
          </button>
          <p v-show="open === i" :id="`faq-a-${i}`" class="note__a" role="region" :aria-labelledby="`faq-q-${i}`">{{ f.a }}</p>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.faq { scroll-margin-top: 92px; padding: clamp(80px, 10vw, 128px) var(--gutter); }
.faq__inner { max-width: 820px; margin: 0 auto; }
.faq__title { font-size: clamp(32px, 4vw, 50px); line-height: 1.05; letter-spacing: -0.02em; }
.faq__list { margin-top: 36px; display: grid; gap: 16px; }
.note {
  background: var(--surface);
  border: 2.5px solid var(--zine-ink);
  border-radius: 16px;
  box-shadow: 4px 4px 0 var(--zine-ink);
  transform: rotate(var(--rot));
  transition: transform var(--dur-2) var(--ease-out), box-shadow var(--dur-2) var(--ease-out);
}
.note.is-open { box-shadow: 5px 5px 0 var(--accent); }
.note__q {
  appearance: none;
  border: 0;
  background: none;
  color: inherit;
  text-align: left;
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 24px;
  font-weight: 700;
  font-size: clamp(18px, 1.6vw, 21px);
  line-height: 1.3;
  /* Внутренний радиус записки (r-md минус рамка): по нему идёт фокус-кольцо кнопки. */
  border-radius: calc(var(--r-md) - 2px);
}
.note__icon {
  flex: none;
  width: 36px;
  height: 36px;
  border-radius: 999px;
  border: 2px solid var(--zine-ink);
  background: var(--surface);
  display: grid;
  place-items: center;
  font-size: 18px;
  color: var(--ink);
}
.note.is-open .note__icon { background: var(--accent); }
.note__a { padding: 0 24px 22px; font-size: 16px; line-height: 1.6; color: var(--muted); max-width: 62ch; }
@media (prefers-reduced-motion: reduce) {
  .note { transition: none; }
}
</style>
