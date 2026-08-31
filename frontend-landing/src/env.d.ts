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
  /** SHA-256 of the signed APK (hex). Empty → the fingerprint block hides. */
  readonly VITE_APK_SHA256?: string
  /** Store listing URLs. Empty → the badge renders disabled as «Скоро в …» (QS-L25). */
  readonly VITE_GOOGLE_PLAY_URL?: string
  readonly VITE_APP_STORE_URL?: string
  readonly VITE_RUSTORE_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<Record<string, unknown>, Record<string, unknown>, unknown>
  export default component
}

/** VK Ads / Top.Mail.Ru counter. Очередь создаётся сниппетом в index.html ДО загрузки их
 *  скрипта: пушим в неё, а библиотека разбирает очередь, когда подгрузится. Опционально —
 *  при заблокированном счётчике (блокировщик рекламы) переменной может не быть вовсе, и
 *  падать из-за этого лендинг не должен. */
interface TmrEvent {
  id: string
  /** 'pageView' — просмотр страницы, 'reachGoal' — целевое действие. */
  type: string
  start?: number
  url?: string
  /** Имя цели для type: 'reachGoal' (см. src/lib/analytics.ts). */
  goal?: string
}

// Без обёртки `declare global`: файл не модуль (нет import/export), объявления и так глобальные,
// а внутри не-модуля `declare global` не применяется — Window остаётся без поля.
interface Window {
  _tmr?: TmrEvent[]
  /** Яндекс.Метрика. Сниппет в index.html создаёт функцию-очередь до загрузки tag.js. */
  ym?: (id: number, action: string, ...args: unknown[]) => void
}
