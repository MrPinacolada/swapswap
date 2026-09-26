<script setup lang="ts">
import { FOOTER_DOC_LIST } from '../../lib/legalDocs'
import SocialLinks from '../SocialLinks.vue'
import { SOCIAL_FOOTNOTES } from '../../data/socials'
// Прежний лендинг: главная до выхода Shop, потом /darom (src/lib/homeRelease.ts).
import { DAROM_PATH } from '../../lib/homeRelease'

// Подвал главной (концепт 2026-09-26): тёмный, под ночную сцену финального экрана. Набор ссылок
// шире макета, и это не украшение: правила рекомендаций обязаны быть публично доступны
// (ст. 10.2-2 149-ФЗ), видимый прайс требует ЮKassa, прямые адреса документов нужны Google Play.
// Соцсети — те же, что в общем подвале, со сносками про Telegram и Meta.
</script>

<template>
  <footer class="zf">
    <div class="zf__row">
      <div class="zf__mark" aria-hidden="true">
        <span>SWAP</span>
        <span class="zf__mark-b">SWAP</span>
      </div>
      <nav class="zf__nav" aria-label="Документы и разделы">
        <RouterLink :to="DAROM_PATH" class="zf__lead">Как работает SWAP Даром</RouterLink>
        <RouterLink v-for="d in FOOTER_DOC_LIST" :key="d.slug" :to="`/legal/${d.slug}`">{{ d.label }}</RouterLink>
        <RouterLink to="/pricing">Цены</RouterLink>
        <RouterLink to="/delete-account">Удалить аккаунт</RouterLink>
      </nav>
    </div>
    <div class="zf__row zf__row--soc">
      <SocialLinks variant="labels" class="zf__soc" />
    </div>
    <div class="zf__row zf__row--legal">
      <div>
        <p v-for="note in SOCIAL_FOOTNOTES" :key="note" class="zf__note">{{ note }}</p>
      </div>
      <p class="zf__copy">© 2026 SWAPSWAP · 18+ · Данные хранятся в России, 152-ФЗ</p>
    </div>
  </footer>
</template>

<style scoped>
.zf { background: var(--night-deep); color: var(--on-deep-muted); padding: 40px var(--gutter); }
.zf__row {
  max-width: 1320px;
  margin: 0 auto;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
}
.zf__row--soc { margin-top: 28px; }
.zf__row--legal {
  margin-top: 24px;
  padding-top: 20px;
  border-top: 1px solid color-mix(in srgb, var(--on-deep-muted) 20%, transparent);
  align-items: flex-end;
}
.zf__mark {
  display: flex;
  flex-direction: column;
  font-family: var(--font-display);
  font-weight: 800;
  font-size: 22px;
  line-height: 0.84;
  letter-spacing: -0.045em;
  color: var(--on-deep);
}
.zf__mark-b { color: var(--accent); margin-left: 0.16em; }
.zf__nav { display: flex; flex-wrap: wrap; gap: 12px 28px; font-size: 15px; }
.zf__nav a { color: var(--on-deep-muted); text-underline-offset: 3px; }
.zf__nav a:hover { color: var(--on-deep); }
.zf__nav .zf__lead { color: var(--on-deep); font-weight: 600; }
/* SocialLinks красится токенами — на тёмном подвале переопределяем их для поддерева. */
.zf__soc {
  --ink: var(--on-deep);
  --line: color-mix(in srgb, var(--on-deep-muted) 30%, transparent);
  --muted: var(--on-deep-muted);
  --primary-deep: var(--accent);
}
.zf__note { font-size: 12px; line-height: 1.45; max-width: 62ch; }
.zf__note + .zf__note { margin-top: 4px; }
.zf__copy { font-size: 13px; }
</style>
