import { createApp } from 'vue'
import App from './App.vue'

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

createApp(App).mount('#app')
