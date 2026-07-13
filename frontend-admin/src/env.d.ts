/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Base URL of the SWAP backend. Fallback: http://localhost:8000. */
  readonly VITE_API_BASE?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<Record<string, unknown>, Record<string, unknown>, unknown>
  export default component
}
