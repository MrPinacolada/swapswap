<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { useDownload } from '../../lib/useDownload'

// Шапка главной (концепт 2026-09-26): закреплена, полупрозрачная бумага с блюром, рваный низ.
// Уже 760 px — только лого и «Скачать». Якоря — RouterLink с хэшем: отступ под шапку и плавность
// с учётом reduced-motion считает scrollBehavior роутера (92 px для главной).
const download = useDownload('hero')
const route = useRoute()
const router = useRouter()

// Лого — «наверх» и чистый адрес: хэш раздела (#how и т. п.) снимаем навигацией роутера, а
// плавный подъём тогда делает scrollBehavior. Без хэша навигировать некуда — скроллим сами.
function toTop(e: MouseEvent) {
  e.preventDefault()
  if (route.hash) {
    void router.push({ hash: '' })
    return
  }
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  window.scrollTo({ top: 0, behavior: reduce ? 'auto' : 'smooth' })
}
</script>

<template>
  <div class="zh-spacer" aria-hidden="true"></div>
  <header class="zh">
    <div class="zh__paper" aria-hidden="true"></div>
    <div class="zh__row">
      <a :href="route.path" class="zh__brand" aria-label="SWAP, наверх" @click="toTop">
        <span>SWAP</span>
        <span class="zh__brand-b">SWAP</span>
      </a>
      <nav class="zh__nav" aria-label="Разделы">
        <div class="zh__links">
          <RouterLink :to="{ hash: '#feeds' }">Ленты</RouterLink>
          <RouterLink :to="{ hash: '#how' }">Как</RouterLink>
          <RouterLink :to="{ hash: '#why' }">Зачем</RouterLink>
          <RouterLink :to="{ hash: '#faq' }">Вопросы</RouterLink>
        </div>
        <a
          :href="download.href"
          :rel="download.external ? 'noopener' : undefined"
          class="zh__cta"
          @click="download.onClick"
        >Скачать</a>
      </nav>
    </div>
  </header>
</template>

<style scoped>
.zh-spacer { height: 71px; }
.zh { position: fixed; top: 0; left: 0; right: 0; z-index: var(--z-header); }
/* Бумага уходит на 22 px ниже шапки и режется рваной линией. Блюр — у подложки, а не у
   строки: у строки clip-path обрезал бы и фокус-кольца ссылок. */
.zh__paper {
  position: absolute;
  inset: 0 0 -22px;
  background: color-mix(in srgb, var(--bg) 92%, transparent);
  -webkit-backdrop-filter: blur(12px);
  backdrop-filter: blur(12px);
  pointer-events: none;
  clip-path: polygon(
    0 0, 100% 0, 100% calc(100% - 13.2px), 96% calc(100% - 6.6px), 91% calc(100% - 14.3px),
    86% calc(100% - 5.5px), 81% calc(100% - 13.2px), 76% calc(100% - 4.4px), 71% calc(100% - 14.3px),
    66% calc(100% - 6.6px), 61% calc(100% - 15.4px), 56% calc(100% - 5.5px), 51% calc(100% - 13.2px),
    46% calc(100% - 3.3px), 41% calc(100% - 14.3px), 36% calc(100% - 6.6px), 31% calc(100% - 13.2px),
    26% calc(100% - 4.4px), 21% calc(100% - 15.4px), 16% calc(100% - 6.6px), 11% calc(100% - 12.1px),
    6% calc(100% - 4.4px), 0 calc(100% - 13.2px)
  );
}
.zh__row {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  max-width: 1320px;
  margin: 0 auto;
  padding: 14px var(--gutter);
}
.zh__brand {
  display: flex;
  flex-direction: column;
  text-decoration: none;
  font-family: var(--font-display);
  font-weight: 800;
  font-size: 17px;
  line-height: 0.84;
  letter-spacing: -0.045em;
  color: var(--ink);
}
.zh__brand-b { color: var(--accent-deep); margin-left: 0.16em; }
.zh__nav { display: flex; align-items: center; justify-content: flex-end; gap: clamp(14px, 2.4vw, 32px); }
.zh__links { display: none; align-items: center; gap: clamp(14px, 2.4vw, 32px); }
.zh__links a {
  color: var(--muted);
  text-decoration: none;
  font-weight: 500;
  font-size: 15px;
  transition: color var(--dur-1) var(--ease-out);
}
.zh__links a:hover { color: var(--ink); }
.zh__cta {
  display: inline-flex;
  align-items: center;
  height: 42px;
  padding: 0 18px;
  border-radius: var(--r-btn);
  background: var(--btn-bg);
  color: #fff;
  text-decoration: none;
  font-weight: 600;
  font-size: 15px;
  transition: background var(--dur-1) var(--ease-out);
}
.zh__cta:hover { background: var(--btn-bg-hover); color: #fff; }
@media (min-width: 760px) {
  .zh__links { display: flex; }
}
</style>
