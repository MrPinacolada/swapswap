import { defineConfig, type Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'
import art from './src/assets/art/art.json'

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
          `(function(){if(location.pathname!=='/')return;var l=document.createElement('link');` +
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
  plugins: [vue(), heroPreload()],
  server: { port: 5173, host: true },
  build: { target: 'es2020', cssTarget: 'chrome100' },
})
