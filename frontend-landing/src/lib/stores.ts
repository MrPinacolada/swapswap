// Store-distribution config, mirroring lib/apk.ts: URLs arrive via Vite env at
// deploy, no code edits. UX-гейт 2026-07-19: массив, не хардкод-2 — RuStore
// появляется в списке сам, как только владелец пропишет VITE_RUSTORE_URL.

import type { Goal } from './analytics'

export interface StoreBadge {
  id: 'google-play' | 'app-store' | 'rustore'
  name: string
  /** Empty string → the badge renders disabled as «Скоро в …» (QS-L25 pattern). */
  url: string
  /** Цель Метрики для клика по бейджу. Живёт ЗДЕСЬ, рядом с самим бейджем, а не мапой по `id`
   *  в компоненте: бейджи рендерятся циклом, и мапа разъехалась бы с массивом на первом же
   *  новом сторе — клики по нему просто перестали бы считаться, без единой ошибки. */
  goal: Goal
}

const read = (key: string): string =>
  ((import.meta.env[key] as string | undefined) ?? '').trim()

const rustoreUrl = read('VITE_RUSTORE_URL')

/** Отдельные экспорты: финальная CTA даёт кнопки платформ вне сторового списка. */
export const APP_STORE_URL = read('VITE_APP_STORE_URL')
export const APP_STORE_READY: boolean = APP_STORE_URL !== ''

/** Google Play живёт с 2026-08-31 (ru.swap.app). Отдельно от STORES, потому что финальная CTA
 *  разводит платформы по кнопкам «Android / iPhone», а не рендерит бейджи циклом. */
export const GOOGLE_PLAY_URL = read('VITE_GOOGLE_PLAY_URL')
export const GOOGLE_PLAY_READY: boolean = GOOGLE_PLAY_URL !== ''

export const STORES: StoreBadge[] = [
  {
    id: 'google-play',
    name: 'Google Play',
    url: GOOGLE_PLAY_URL,
    goal: 'download_google_play',
  },
  { id: 'app-store', name: 'App Store', url: APP_STORE_URL, goal: 'download_app_store' },
  ...(rustoreUrl
    ? [{ id: 'rustore' as const, name: 'RuStore', url: rustoreUrl, goal: 'download_rustore' as const }]
    : []),
]

/** ≥1 живая сторовая ссылка — переключает секцию из «APK — рабочий путь» в «сторы — главный путь». */
export const ANY_STORE_READY: boolean = STORES.some((s) => s.url !== '')
