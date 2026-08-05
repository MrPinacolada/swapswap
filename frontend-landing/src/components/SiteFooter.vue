<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { FOOTER_DOC_LIST } from '../lib/legalDocs'

/** Соцсети. Текстом, без логотипов: логотипы платформ — чужие товарные знаки со своими
 *  брендбуками. Ссылки без utm/igsh-хвостов — те приходят из QR-шаринга, живут недолго
 *  и в постоянной ссылке только мусор. */
const SOCIALS: { label: string; url: string; hideOnAds?: boolean }[] = [
  { label: 'Telegram', url: 'https://t.me/swapswap_app' },
  { label: 'ВКонтакте', url: 'https://vk.ru/swapswap_app' },
  // Ссылку на ресурс Meta модерация РФ-рекламы читает как часть посадочной, на которую
  // ведёт объявление, — а футер общий на весь сайт (owner 2026-08-05: «прячем на этой
  // странице»). На органических страницах ссылка остаётся.
  { label: 'Instagram', url: 'https://www.instagram.com/swapswap_app', hideOnAds: true },
]

const route = useRoute()
const AD_ROUTES = new Set(['/zaberem'])
const socials = computed(() =>
  AD_ROUTES.has(route.path) ? SOCIALS.filter((s) => !s.hideOnAds) : SOCIALS,
)
</script>

<template>
  <footer class="ft">
    <div class="container ft__top">
      <nav class="ft__nav" aria-label="Правовые документы">
        <!-- Standalone pages (not the modal): Google Play and messengers need direct URLs. -->
        <RouterLink
          v-for="d in FOOTER_DOC_LIST"
          :key="d.slug"
          :to="`/legal/${d.slug}`"
          class="ft__link"
        >
          {{ d.label }}
        </RouterLink>
        <RouterLink to="/pricing" class="ft__link">Цены</RouterLink>
        <RouterLink to="/delete-account" class="ft__link">Удаление аккаунта</RouterLink>
      </nav>
      <p class="ft__geo">Казань · дальше едем</p>
    </div>
    <div class="container ft__socials">
      <nav class="ft__nav" aria-label="Мы в соцсетях">
        <a
          v-for="s in socials"
          :key="s.url"
          :href="s.url"
          class="ft__link"
          target="_blank"
          rel="noopener noreferrer"
        >
          {{ s.label }}
        </a>
      </nav>
    </div>
    <div class="ft__markwrap" aria-hidden="true">
      <span class="ft__mark">swapswap</span>
    </div>
    <div class="container ft__legal">
      <span>© 2026 SWAPSWAP · 18+</span>
      <span>Данные хранятся в России, 152-ФЗ</span>
    </div>
  </footer>
</template>

<style scoped>
.ft { background: var(--surface-sunk); border-top: 1px solid var(--line); padding-top: clamp(2.4rem, 5vw, 3.4rem); overflow: clip; }
/* Owner-баг 2026-07-28: на ≤520px фикс-док «Забрать APK» (HomePage) перекрывал низ футера —
   юридические ссылки и «Удаление аккаунта» были недосягаемы. Компенсация высоты дока;
   на /legal-страницах (без дока) лишний нижний воздух безвреден. */
@media (max-width: 520px) {
  .ft { padding-bottom: calc(88px + env(safe-area-inset-bottom)); }
}
/* Соцссылки — в свой слой, чтобы слово не накрывало их даже визуально. */
.ft__socials { margin-top: clamp(0.9rem, 2vw, 1.4rem); position: relative; z-index: 1; }
.ft__top { display: flex; flex-wrap: wrap; gap: 1.2rem 2rem; justify-content: space-between; align-items: baseline; }
.ft__nav { display: flex; flex-wrap: wrap; gap: 0.5rem 1.6rem; }
.ft__link {
  color: var(--ink);
  font-weight: 500;
  font-size: var(--step--1);
  text-align: left;
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, var(--ink) 22%, transparent);
  text-underline-offset: 3px;
  transition: color var(--dur-1) var(--ease-out), text-decoration-color var(--dur-1) var(--ease-out);
}
.ft__link:hover { color: var(--primary-deep); text-decoration-color: var(--primary-deep); }
.ft__geo { color: var(--muted); font-size: var(--step--1); }
/* Вордмарк — декорация (aria-hidden), и он НИКОГДА не должен ловить мышь. При line-height 0.74
   глифы вылезают за свою строку вверх, накрывают ссылки над собой, и курсор превращается в
   текстовую балку, а клик уходит в никуда (owner 2026-08-02). pointer-events снимает этот класс
   багов целиком, не полагаясь на то, что отступы сошлись. */
.ft__markwrap { margin-top: clamp(1rem, 3vw, 2rem); line-height: 0.74; pointer-events: none; }
.ft__mark {
  display: block;
  font-family: var(--font-display);
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: -0.04em;
  /* Ширина «SWAPSWAP» в Unbounded 800 с трекингом −0.04em = 7.62em (замерено по шрифту).
     Значит кегль обязан быть не больше (доступная ширина ÷ 7.62), иначе слово вылезает за
     экран — что и происходило на телефоне (owner 2026-08-02). 11.5vw даёт запас на гуттеры
     при любой ширине; clamp остаётся верхней границей для широких экранов. */
  font-size: min(clamp(3.4rem, 1rem + 16vw, 13rem), 11.5vw);
  color: var(--ink);
  white-space: nowrap;
  padding-inline: var(--gutter);
}
.ft__legal {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem 1.6rem;
  justify-content: space-between;
  padding-block: clamp(1rem, 2vw, 1.4rem);
  color: var(--muted);
  font-size: var(--step--1);
  border-top: 1px solid var(--line);
}
</style>
