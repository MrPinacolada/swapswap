// Store-distribution config, mirroring lib/apk.ts: URLs arrive via Vite env at
// deploy, no code edits. UX-гейт 2026-07-19: массив, не хардкод-2 — RuStore
// появляется в списке сам, как только владелец пропишет VITE_RUSTORE_URL.

export interface StoreBadge {
  id: 'google-play' | 'app-store' | 'rustore'
  name: string
  /** Empty string → the badge renders disabled as «Скоро в …» (QS-L25 pattern). */
  url: string
}

const read = (key: string): string =>
  ((import.meta.env[key] as string | undefined) ?? '').trim()

const rustoreUrl = read('VITE_RUSTORE_URL')

/** Отдельный экспорт: финальная CTA даёт кнопку App Store вне сторового списка. */
export const APP_STORE_URL = read('VITE_APP_STORE_URL')
export const APP_STORE_READY: boolean = APP_STORE_URL !== ''

export const STORES: StoreBadge[] = [
  { id: 'google-play', name: 'Google Play', url: read('VITE_GOOGLE_PLAY_URL') },
  { id: 'app-store', name: 'App Store', url: APP_STORE_URL },
  ...(rustoreUrl ? [{ id: 'rustore' as const, name: 'RuStore', url: rustoreUrl }] : []),
]

/** ≥1 живая сторовая ссылка — переключает секцию из «APK — рабочий путь» в «сторы — главный путь». */
export const ANY_STORE_READY: boolean = STORES.some((s) => s.url !== '')
