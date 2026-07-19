<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'

const faqs = [
  { q: 'А если всё разберут до меня?', a: 'Лента живая, вещи появляются каждый день. Не успела на одну - будет следующая. И да: чтобы брать, надо и отдавать.' },
  { q: 'Брать б/у не стрёмно?', a: 'Каждую вещь проверяют до публикации: рваное и грязное не проходит. И с кем встречаешься - тоже видно заранее: рейтинг и сколько сделок у человека.' },
  { q: 'Баллы активности можно купить?', a: 'Нет. Их можно только заработать, на то и игра. Купить, продать, перевести нельзя: это не валюта.' },
  { q: 'Правда бесплатно?', a: 'Полностью. Отдавать, листать, брать - всё даром. Мы пока обкатываем идею: платные фишки, может, появятся позже, но отдавать и забирать всегда будет бесплатно.' },
  // SEO-гейт 2026-07-16 (гео-вопрос) · owner 2026-07-19: пока только Казань, М/СПб убраны.
  { q: 'В каких городах работает SWAP?', a: 'Сейчас - Казань, по районам. Лента показывает вещи рядом с тобой, забираешь самовывозом у соседей. Другие города - по мере расширения.' },
  { q: 'Безопасно скачивать мимо Play?', a: 'Полностью. Каждую версию подписываем как банки. Это не сторонний код, это мы. Выйдем в магазины - переедешь туда ради удобства.' },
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
      <header class="reveal">
        <h2>Что обычно спрашивают</h2>
        <p class="lead">Коротко и честно, без сносок мелким шрифтом.</p>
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
.faq .lead { margin-top: 0.7rem; }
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
