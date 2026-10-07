// Store-distribution config, mirroring lib/apk.ts: URLs arrive via Vite env at
// deploy, no code edits. UX-гейт 2026-07-19: массив, не хардкод-2 — RuStore
// появляется в списке сам, как только владелец пропишет VITE_RUSTORE_URL.

import { trackerParams, type ReferrerContext } from './acquisition'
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

/** Env-ссылки сторов остаются признаком «стор живой»: пусто → кнопка честно рендерится как
 *  «Скоро в …». Сам переход идёт через трекер AppMetrica (`playUrl` / `appStoreUrl`). */
const APP_STORE_URL = read('VITE_APP_STORE_URL')
export const APP_STORE_READY: boolean = APP_STORE_URL !== ''

/** Google Play живёт с 2026-08-31 (ru.swap.app). Отдельно от STORES, потому что финальная CTA
 *  разводит платформы по кнопкам «Android / iPhone», а не рендерит бейджи циклом. */
const GOOGLE_PLAY_URL = read('VITE_GOOGLE_PLAY_URL')
export const GOOGLE_PLAY_READY: boolean = GOOGLE_PLAY_URL !== ''

/**
 * Трекеры AppMetrica «Лендинг Android» и «Лендинг iOS» (приложение 6365965, партнёр «Лендинг
 * swapswap.ru», заведены 2026-10-06). Без постбеков: рекламные кабинеты из AppMetrica ничего не
 * получают, VK учится на цели `download_click` своего пикселя, а трекеры нужны владельцу, чтобы
 * видеть установки с лендинга по меткам визита (owner 2026-10-06). Целевые ссылки на сторы
 * прописаны в самих трекерах.
 *
 * Установка засчитывается трекеру, когда SDK активируется, а он активируется на «Получить код»
 * (D-165). Значит, в отчёте — начавшие регистрацию, а не все поставившие.
 */
const TRACKER_ANDROID = 'https://redirect.appmetrica.yandex.com/serve/822686035774359756'
const TRACKER_IOS = 'https://redirect.appmetrica.yandex.com/serve/462398073402851185'

/**
 * Ссылки в сторы с метками визита. ЕДИНСТВЕННАЯ точка сборки: разметка в нескольких копиях
 * разъедется на первой же правке, и получится молчаливый ноль в одной из веток.
 *
 * Раньше Play-ссылка несла метки в `referrer=`, но приложение Install Referrer не читает, и они
 * доходили только до Play Console; App Store не нёс ничего.
 */
export function playUrl(context: ReferrerContext, overrides?: Record<string, string>): string {
  return GOOGLE_PLAY_READY ? `${TRACKER_ANDROID}?${withOverrides(context, overrides)}` : ''
}

export function appStoreUrl(context: ReferrerContext, overrides?: Record<string, string>): string {
  return APP_STORE_READY ? `${TRACKER_IOS}?${withOverrides(context, overrides)}` : ''
}

/** Метки визита + точечные замены поверх них (/open из поста в Telegram: `deeplink` и метки
 *  канала, lib/openTarget.ts). Без замен ссылка та же, что и была. */
function withOverrides(context: ReferrerContext, overrides?: Record<string, string>): string {
  const params = trackerParams(context)
  for (const [k, v] of Object.entries(overrides ?? {})) params.set(k, v)
  return params.toString()
}

/** Href бейджа в секции установки. `url` в массиве остаётся признаком «стор живой» (по нему
 *  бейдж рендерится как «Скоро в …»), ссылки обоих сторов идут через трекеры. */
export function storeHref(store: StoreBadge): string {
  if (store.id === 'google-play') return playUrl('install')
  if (store.id === 'app-store') return appStoreUrl('install')
  return store.url
}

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
