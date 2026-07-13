import { createApp } from 'vue'

import App from './App.vue'
import { router } from './router'

// Self-hosted fonts (bundled, no CDN — 152-ФЗ + скорость), mirrors the landing.
import '@fontsource/unbounded/700.css'
import '@fontsource/golos-text/400.css'
import '@fontsource/golos-text/500.css'
import '@fontsource/golos-text/600.css'
import '@fontsource/golos-text/700.css'

import './styles/tokens.css'
import './styles/base.css'

createApp(App).use(router).mount('#app')
