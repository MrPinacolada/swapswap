<script setup lang="ts"></script>

<template>
  <footer class="ft">
    <div class="container ft__top">
      <nav class="ft__nav" aria-label="О сервисе">
        <a href="/privacy">Как мы храним данные</a>
        <a href="/terms">Правила игры</a>
        <a href="/rules">Что нельзя выкладывать</a>
      </nav>
      <p class="ft__geo">Москва · Питер · Казань · дальше едем</p>
    </div>
    <div class="ft__markwrap" aria-hidden="true">
      <span class="ft__mark">swapswap</span>
    </div>
    <div class="container ft__legal">
      <span>© 2026 SWAP · 18+</span>
      <span>Данные хранятся в России, 152-ФЗ</span>
    </div>
  </footer>
</template>

<style scoped>
.ft { background: var(--surface-sunk); border-top: 1px solid var(--line); padding-top: clamp(2.4rem, 5vw, 3.4rem); overflow: clip; }
.ft__top { display: flex; flex-wrap: wrap; gap: 1.2rem 2rem; justify-content: space-between; align-items: baseline; }
.ft__nav { display: flex; flex-wrap: wrap; gap: 0.4rem 1.6rem; }
.ft__nav a { color: var(--ink); text-decoration: none; font-weight: 500; font-size: var(--step--1); }
.ft__nav a:hover { color: var(--primary-deep); text-decoration: underline; }
.ft__geo { color: var(--muted); font-size: var(--step--1); }
.ft__markwrap { margin-top: clamp(1rem, 3vw, 2rem); line-height: 0.74; }
.ft__mark {
  display: block;
  font-family: var(--font-display);
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: -0.04em;
  font-size: clamp(3.4rem, 1rem + 16vw, 13rem);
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
