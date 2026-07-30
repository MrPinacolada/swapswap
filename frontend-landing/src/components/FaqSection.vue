<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'

// Owner 2026-07-24: полный новый список из 5, все старые выпилены (в т.ч. SEO-гео-вопрос от
// 2026-07-16 - если гео-SEO просядет, вернуть отдельным решением). Копия owner'а, пунктуация
// приведена к стилю лендинга (дефис с пробелами, не длинное тире).
const faqs = [
  { q: 'Как проходит встреча?', a: 'Когда хозяйка подтверждает, что отдаёт вещь тебе, открывается чат - там договариваетесь о времени и месте. Можно встретиться в одной из безопасных точек из нашего списка. Телефон и адрес давать не нужно, переписка идёт внутри приложения. Если человек не пришёл - можно пожаловаться.' },
  { q: 'Брать чужую одежду - это же негигиенично?', a: 'По правилам вещи выкладывают постиранными, а бельё и носки не принимаем вообще - даже новые с бирками. У каждой вещи указано состояние - можно смотреть только новые и почти новые. А при встрече смотришь вживую: не понравилось - не забираешь.' },
  { q: 'А если одежда окажется хуже, чем на фото?', a: 'У каждой вещи в карточке помечено состояние: новое, почти новое, хорошее или с историей. Состояние определяет хозяйка одежды, а приложение сверяет его по фото. В чате можно попросить ещё фото или видео, чтобы рассмотреть материал и вещь поближе.' },
  { q: 'Правда бесплатно?', a: 'Да. Комиссий нет, вещи не продаются и не покупаются. Баллы приходят, когда твою вещь забирают - их нельзя купить или передать другому.' },
  { q: 'А если мне нечего отдать?', a: 'Баллы дарим при регистрации - попробуешь, как это работает, и заберёшь первую вещь. А дальше наверняка найдётся: юбка, которую не знаешь с чем носить, или платье с одной свадьбы…' },
]

// FAQPage JSON-LD из ТОГО ЖЕ массива, что рендерится на странице (Google требует зеркальность
// разметки и видимого текста; единый источник исключает рассинхрон). SEO-гейт 2026-07-16.
let ld: HTMLScriptElement | null = null
onMounted(() => {
  ld = document.createElement('script')
  ld.type = 'application/ld+json'
  ld.textContent = JSON.stringify({
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: faqs.map((f) => ({
      '@type': 'Question',
      name: f.q,
      acceptedAnswer: { '@type': 'Answer', text: f.a },
    })),
  })
  document.head.appendChild(ld)
})
onUnmounted(() => ld?.remove())
</script>

<template>
  <section id="faq" class="section">
    <div class="container faq">
      <!-- Owner 2026-07-30: серый лид под заголовком снят — первый вопрос открыт по умолчанию
           и сам показывает, что ответы короткие. -->
      <header class="reveal">
        <h2>Что обычно спрашивают</h2>
      </header>
      <div class="faq__list">
        <details v-for="(f, i) in faqs" :key="i" class="qa reveal" :open="i === 0" :style="{ marginLeft: `${(i % 2) * 1.6}rem` }">
          <summary class="qa__q">
            <span>{{ f.q }}</span>
            <span class="qa__mark" aria-hidden="true"></span>
          </summary>
          <p class="qa__a">{{ f.a }}</p>
        </details>
      </div>
    </div>
  </section>
</template>

<style scoped>
.faq { max-width: 820px; }
.faq header { margin-bottom: clamp(1.6rem, 4vw, 2.4rem); }
.faq__list { display: grid; gap: 0.7rem; }
.qa {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  padding: 0.3rem 1.4rem;
  max-width: 680px;
}
.qa[open] { box-shadow: var(--shadow-card); }
.qa__q {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  padding: 1.05rem 0;
  font-family: var(--font-display);
  font-weight: 700;
  font-size: clamp(1.05rem, 0.95rem + 0.5vw, 1.35rem);
  letter-spacing: -0.01em;
  cursor: pointer;
  list-style: none;
}
.qa__q::-webkit-details-marker { display: none; }
.qa__mark { flex: none; position: relative; width: 18px; height: 18px; }
.qa__mark::before, .qa__mark::after {
  content: '';
  position: absolute;
  background: var(--accent-deep);
  border-radius: 2px;
  inset: 0;
  margin: auto;
}
.qa__mark::before { width: 100%; height: 2px; }
.qa__mark::after { width: 2px; height: 100%; transition: transform var(--dur-2) var(--ease-out); }
.qa[open] .qa__mark::after { transform: scaleY(0); }
.qa__a { padding: 0 0 1.1rem; color: var(--muted); max-width: 60ch; }
@media (max-width: 620px) {
  .qa { margin-left: 0 !important; }
}
</style>
