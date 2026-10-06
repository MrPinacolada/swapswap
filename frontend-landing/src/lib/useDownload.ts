import type { ReferrerContext } from './acquisition'
import { reachDownloadGoal, type Goal } from './analytics'
import { detectPlatform } from './device'
import { APP_STORE_READY, GOOGLE_PLAY_READY, appStoreUrl, playUrl } from './stores'

/**
 * Кнопка «Скачать» в шапке и в первом экране главной (концепт 2026-09-26).
 *
 * Android → сразу Google Play, iPhone/iPad → App Store, остальные (десктоп, или телефон, у
 * которого стор своей ОС ещё не прописан) → плавно к финальному экрану #download, где кнопки
 * всех платформ и QR. Ссылка настоящая (`href`), а не обработчик на `#`: долгий тап, «открыть в
 * новой вкладке» и переход без JS работают как у обычной ссылки.
 *
 * Цели те же, что у кнопок в финальном экране: клик в стор = скачивание, пролистывание к
 * #download — нет (скачивание там посчитает сама кнопка).
 */
export function useDownload(context: ReferrerContext) {
  const platform = detectPlatform()
  const store: { href: string; goal: Goal } | null =
    platform === 'android' && GOOGLE_PLAY_READY
      ? { href: playUrl(context), goal: 'download_google_play' }
      : platform === 'ios' && APP_STORE_READY
        ? { href: appStoreUrl(context), goal: 'download_app_store' }
        : null

  function onClick(e: MouseEvent) {
    if (store) {
      reachDownloadGoal(store.goal, e)
      return
    }
    e.preventDefault()
    scrollToDownload()
  }

  return { href: store?.href ?? '#download', external: store !== null, onClick }
}

/** Плавно к финальному экрану. Отступ 71 — высота шапки главной без рваного края: рваный край
 *  финального экрана как раз встаёт под него (значение из макета). */
export function scrollToDownload(): void {
  const el = document.getElementById('download')
  if (!el) return
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  window.scrollTo({
    top: el.getBoundingClientRect().top + window.scrollY - 71,
    behavior: reduce ? 'auto' : 'smooth',
  })
}
