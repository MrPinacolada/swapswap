import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// SWAP landing — Vue 3 SPA. Self-hosted fonts via @fontsource (no CDN — 152-ФЗ + скорость).
export default defineConfig({
  plugins: [vue()],
  server: { port: 5173, host: true },
  build: { target: 'es2020', cssTarget: 'chrome100' },
})
