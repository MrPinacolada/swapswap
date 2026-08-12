<script setup lang="ts">
import { isMobileLike } from '../lib/device'
// SVG заинлайнены (?raw), а не подключены картинкой: модули покрашены в currentColor, и
// цвет берётся из CSS (var(--ink)) — у внешней картинки изолированный контекст, токен туда
// не доезжает.
// Ассеты статичны и сгенерены qrcode'ом из venv бэкенда (см. команду в git-блейме файла);
// клиентская QR-библиотека была бы новой OSS-зависимостью ради двух неизменных ссылок.
import qrInstall from '../assets/qr-get-install.svg?raw'
import qrCta from '../assets/qr-get-cta.svg?raw'

/** QR «с компа на телефон» → /get (детект ОС на телефоне). Два размещения — два ассета с
 *  разными utm_content, чтобы Метрика показала, какой из них реально сканируют (ux-гейт
 *  2026-08-12, тот же приём, что у печатного буклета). На телефонах/планшетах блок не
 *  рендерится вовсе: сканировать самого себя нечем (isMobileLike — тот же детект, что в /get,
 *  общая функция, чтобы эвристики не разъехались). */
const props = defineProps<{ placement: 'install' | 'cta' }>()
const svg = props.placement === 'install' ? qrInstall : qrCta
const show = !isMobileLike()
</script>

<template>
  <div v-if="show" class="qr" :class="`qr--${placement}`">
    <div class="qr__plate" role="img" aria-label="QR-код: открой камеру телефона, чтобы скачать приложение">
      <div class="qr__code" v-html="svg" />
    </div>
    <div class="qr__caption"><slot /></div>
  </div>
</template>

<style scoped>
.qr { display: flex; align-items: center; gap: 1rem; }
.qr__plate {
  flex: none;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  padding: 0.5rem;
  color: var(--ink); /* модули QR — currentColor */
}
.qr__code { display: block; line-height: 0; }
.qr__code :deep(svg) { display: block; width: 100%; height: auto; }
.qr__caption { min-width: 0; }

/* Секция установки: заметный код + двухстрочная подпись сбоку. */
.qr--install .qr__plate { width: 8.25rem; }

/* Финальная CTA: компактнее и колонкой по центру — секция вся centered. */
.qr--cta { flex-direction: column; gap: 0.55rem; text-align: center; }
.qr--cta .qr__plate { width: 6.5rem; }
</style>
