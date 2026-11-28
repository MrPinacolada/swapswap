import { defineConfig, type Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'
import { MAIN_SEO, type PageSeo } from './src/lib/mainSeo'

/**
 * SEO главной в index.html (метки __SEO_*__) из MAIN_SEO (src/lib/mainSeo.ts). Теги статичные,
 * потому что их читают мессенджеры и роботы без JS; поэтому и подставляются на сборке, а не в
 * рантайме. Работает и в dev.
 * Падает громко, если в тексте спецсимвол HTML/JSON или в разметке осталась неизвестная метка:
 * тихо уехавшая в прод «__SEO_TITLE__» хуже упавшей сборки.
 */
function mainSeo(): Plugin {
  const keys: Record<string, keyof PageSeo> = {
    TITLE: 'title',
    DESCRIPTION: 'description',
    OG_TITLE: 'ogTitle',
    OG_DESCRIPTION: 'ogDescription',
    OG_IMAGE: 'ogImage',
    OG_IMAGE_TYPE: 'ogImageType',
    OG_IMAGE_ALT: 'ogImageAlt',
    APP_DESCRIPTION: 'appDescription',
    ORG_DESCRIPTION: 'orgDescription',
  }
  return {
    name: 'swap-main-seo',
    transformIndexHtml: {
      order: 'pre',
      handler(html) {
        return html.replace(/__SEO_([A-Z_]+?)__/g, (_m, k: string) => {
          const field = keys[k]
          if (!field) throw new Error(`index.html: неизвестная метка __SEO_${k}__`)
          const value = MAIN_SEO[field]
          if (/[<>&"\\]/.test(value)) throw new Error(`SEO ${field}: спецсимвол в «${value}»`)
          return value
        })
      },
    },
  }
}

/**
 * Прелоад первого кадра главной прямо из index.html. С 28.11 это передняя фигура «Недели образов»
 * (понедельник, components/home/WeekLookbook.vue); до того — кадр «Образ на сегодня».
 *
 * Без него кадр начинает качаться только после того, как скачался и выполнился весь бандл: <img>
 * рисует Vue. С ним запрос уходит, как только разобран <head>, параллельно с бандлом.
 *
 * Скрипт, а не <link> в разметке: index.html один на все маршруты, а кадр нужен только главной
 * (на /i/<токен> из мессенджера лишние ~110 КБ — это чужой трафик и медленнее страница).
 * Хэшированное имя файла известно только после сборки, поэтому тег собирается здесь.
 */
function heroPreload(): Plugin {
  const HERO = '/assets/lookbook/look-1.webp'
  return {
    name: 'swap-hero-preload',
    apply: 'build',
    transformIndexHtml: {
      order: 'post',
      handler(_html, ctx) {
        const hit = Object.values(ctx.bundle ?? {}).find(
          (f) => f.type === 'asset' && (f.originalFileNames ?? []).some((n) => n.endsWith(HERO)),
        )
        if (!hit) throw new Error(`hero preload: ${HERO} нет в бандле`)
        const js =
          `(function(){if(location.pathname!=='/')return;var l=document.createElement('link');` +
          `l.rel='preload';l.as='image';l.type='image/webp';l.href=${JSON.stringify(`/${hit.fileName}`)};` +
          `document.head.appendChild(l)})()`
        return [{ tag: 'script', children: js, injectTo: 'head' }]
      },
    },
  }
}

// SWAP landing — Vue 3 SPA. Self-hosted fonts via @fontsource (no CDN — 152-ФЗ + скорость).
export default defineConfig({
  plugins: [vue(), mainSeo(), heroPreload()],
  server: { port: 5173, host: true },
  build: { target: 'es2020', cssTarget: 'chrome100' },
})
