/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Base URL of the SWAP backend (legal documents endpoint). */
  readonly VITE_API_BASE?: string
  /** Direct URL of the signed APK (owner wires this at deploy). Fallback: '#'. */
  readonly VITE_APK_URL?: string
  /** Human-readable APK version shown on the download badge. Fallback: '1.0'. */
  readonly VITE_APK_VERSION?: string
  /** APK build date shown on the download badge (any display string). Fallback: '—'. */
  readonly VITE_APK_BUILD_DATE?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<Record<string, unknown>, Record<string, unknown>, unknown>
  export default component
}
