// Store-distribution config, mirroring lib/apk.ts: URLs arrive via Vite env at
// deploy, no code edits. UX-гейт 2026-07-19: массив, не хардкод-2 — RuStore
// появляется в списке сам, как только владелец пропишет VITE_RUSTORE_URL.

import { buildReferrer, type ReferrerContext } from './acquisition'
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

/**
 * Play-ссылка с меткой источника установки (P1, code-fixes.md §1.2, гейт A2-FR-01).
 *
 * ЕДИНСТВЕННАЯ точка сборки: `GOOGLE_PLAY_URL` в `href`/`location.replace` больше не берут
 * напрямую. Разметка в четырёх копиях разъедется на первой же правке, и получится ровно то, что
 * уже получилось с целями Метрики - молчаливый ноль в одной из веток.
 *
 * `referrer` живёт 90 дней и не переписывается до переустановки, поэтому размечать надо ДО
 * подключения SDK: установки, случившиеся раньше, атрибутировать задним числом невозможно.
 *
 * Границы: пусто → пусто (кнопка честно рендерится как «Скоро в Google Play»); не-Play URL
 * (владелец подставил зеркало или редирект) отдаётся как есть - `referrer` понимает только
 * Google Play, а App Store и RuStore не трогаем вовсе (A2-FR-06).
 */
export function playUrl(context: ReferrerContext): string {
  if (!GOOGLE_PLAY_URL) return ''
  let host = ''
  try {
    host = new URL(GOOGLE_PLAY_URL).hostname.toLowerCase()
  } catch {
    return GOOGLE_PLAY_URL // env с мусором не повод сломать кнопку
  }
  if (host !== 'play.google.com' && !host.endsWith('.play.google.com')) return GOOGLE_PLAY_URL
  // Владелец уже разметил ссылку руками - своё не дописываем, иначе параметр задвоится.
  if (/[?&]referrer=/.test(GOOGLE_PLAY_URL)) return GOOGLE_PLAY_URL
  const sep = GOOGLE_PLAY_URL.includes('?') ? '&' : '?'
  return `${GOOGLE_PLAY_URL}${sep}referrer=${encodeURIComponent(buildReferrer(context))}`
}

/** Href бейджа в секции установки. `url` в массиве остаётся признаком «стор живой» (по нему
 *  бейдж рендерится как «Скоро в …»), а ссылка у Google Play собирается через `playUrl`. */
export function storeHref(store: StoreBadge): string {
  return store.id === 'google-play' ? playUrl('install') : store.url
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
