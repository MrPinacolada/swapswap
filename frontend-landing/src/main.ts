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
// Hard-preload the wordmark face (Unbounded 800, latin = "SWAP") so the splash screen
// never paints a fallback then jumps. Vite fingerprints this URL at build.
import unbounded800LatinUrl from '@fontsource/unbounded/files/unbounded-latin-800-normal.woff2?url'

import './styles/tokens.css'
import './styles/base.css'

// UTM визита — в sessionStorage ДО работы роутера (мост «реклама → регистрация»).
captureUtm()

const fontPreload = document.createElement('link')
fontPreload.rel = 'preload'
fontPreload.as = 'font'
fontPreload.type = 'font/woff2'
fontPreload.crossOrigin = 'anonymous' // fonts fetch in CORS-anonymous mode — match it or it double-loads
fontPreload.href = unbounded800LatinUrl
document.head.appendChild(fontPreload)

createApp(App).use(router).mount('#app')
