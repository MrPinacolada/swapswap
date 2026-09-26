import { defineConfig, type Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'
import art from './src/assets/art/art.json'
import { MAIN_SEO, NEW_HOME_PATH, type PageSeo } from './src/lib/homeRelease'

/**
 * SEO главной в index.html (метки __SEO_*__) из MAIN_SEO — страницы, которая сейчас стоит на `/`
 * (NEW_HOME_RELEASE в src/lib/homeRelease.ts). Теги статичные, потому что их читают мессенджеры и
 * роботы без JS; поэтому и подставляются на сборке, а не в рантайме. Работает и в dev.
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
 * Прелоад картинки героя главной прямо из index.html (концепт 2026-09-26).
 *
 * Без него картинка героя начинает качаться только после того, как скачался и выполнился весь
 * бандл: <img> рисует Vue. С ним запрос уходит, как только разобран <head>, параллельно с
 * бандлом, и к концу сплэша кадр уже в кэше. Приоритет у прелоада обычный для картинок (низкий):
 * бандл важнее — без него страницы нет вовсе, и делить с ним канал поровну нельзя.
 *
 * Скрипт, а не <link> в разметке: index.html один на все маршруты, а героя надо тянуть только
 * на главной (на /i/<токен> из мессенджера лишние 100 КБ — это чужой трафик и медленнее страница).
 * Хэшированные имена файлов известны только после сборки, поэтому тег собирается здесь, из того
 * же манифеста, что и <picture> в ArtImage.vue: srcset, sizes и медиа-условие совпадают, и браузер
 * берёт из кэша ровно тот файл, который выберет <picture>. type=image/avif: браузер без AVIF
 * прелоад пропустит и возьмёт WebP сам, когда дойдёт до картинки.
 */
function heroPreload(): Plugin {
  return {
    name: 'swap-hero-preload',
    apply: 'build',
    transformIndexHtml: {
      order: 'post',
      handler(_html, ctx) {
        const hero = art['hero-swap']
        const assets = Object.values(ctx.bundle ?? {}).filter((f) => f.type === 'asset')
        const url = (file: string): string => {
          const hit = assets.find((a) => (a.originalFileNames ?? []).some((n) => n.endsWith(`/assets/art/${file}`)))
          if (!hit) throw new Error(`hero preload: ${file} нет в бандле`)
          return `/${hit.fileName}`
        }
        const srcset = hero.widths.map((w: number) => `${url(`hero-swap-${w}.avif`)} ${w}w`).join(', ')
        const mobile = url('hero-swap-m.avif')
        const js =
          // Только там, где сейчас живёт новый лендинг (src/lib/homeRelease.ts).
          `(function(){if(location.pathname!==${JSON.stringify(NEW_HOME_PATH)})return;var l=document.createElement('link');` +
          `l.rel='preload';l.as='image';l.type='image/avif';` +
          `if(window.matchMedia(${JSON.stringify(hero.mobile.media)}).matches)l.href=${JSON.stringify(mobile)};` +
          `else{l.setAttribute('imagesrcset',${JSON.stringify(srcset)});l.setAttribute('imagesizes',${JSON.stringify(hero.sizes)})}` +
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
