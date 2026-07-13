import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// SWAP admin CRM (D-49) — Vue 3 SPA. Port 5174 (landing is 5173); backend CORS allows both.
export default defineConfig({
  plugins: [vue()],
  server: { port: 5174, host: true },
  build: { target: 'es2020', cssTarget: 'chrome100' },
})
