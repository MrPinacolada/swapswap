import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { captureUtm } from './lib/acquisition'

// Self-hosted fonts (bundled, no CDN — 152-ФЗ + скорость)
// Display: Unbounded (bold geometric grotesque). Body/UI: Golos Text (humanist).
import '@fontsource/unbounded/700.css'
import '@fontsource/unbounded/800.css'
import '@fontsource/golos-text/400.css'
import '@fontsource/golos-text/500.css'
import '@fontsource/golos-text/600.css'
import '@fontsource/golos-text/700.css'

import './styles/tokens.css'
import './styles/base.css'

// UTM визита — в sessionStorage ДО работы роутера (мост «реклама → регистрация»).
captureUtm()

// Preload вордмарка отсюда УБРАН (2026-08-22). Он создавался в JavaScript, то есть запрос за
// шрифтом уходил только после того, как скачался и выполнился этот самый бандл — позже, чем
// тот же шрифт запрашивает CSS. Задачу «сплэш никогда не рисует фолбэком» он не решал вовсе, а
// на медленной сети создавал видимость решения. Настоящее решение — инлайн-сабсет из четырёх
// глифов прямо в index.html (см. @font-face 'SWAP Mark' там же).

createApp(App).use(router).mount('#app')

// Отпускаем отложенные счётчики: наш бандл уже скачался и приложение нарисовано, канал свободен.
// Обработчик и страховочный таймер — в index.html, там же объяснено, почему они отложены.
window.dispatchEvent(new Event('swap:mounted'))
