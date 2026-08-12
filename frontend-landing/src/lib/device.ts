/**
 * Определение платформы по userAgent. Своя десятистрочка вместо nuxt/device (идея владельца):
 * лендинг — Vite SPA без SSR, Nuxt-модулю здесь жить не на чем, а делает он то же самое.
 *
 * Два потребителя:
 *  - /get (скан QR): куда уводить телефон — App Store или блок APK;
 *  - десктопные QR-блоки: на мобильных устройствах QR не показываем (там прямые кнопки).
 */
export type Platform = 'android' | 'ios' | 'desktop'

export function detectPlatform(): Platform {
  const ua = navigator.userAgent
  if (/Android/i.test(ua)) return 'android'
  // iPadOS 13+ прикидывается «Macintosh» — отличаем настоящий мак по отсутствию тача.
  if (/iPhone|iPad|iPod/i.test(ua) || (/Macintosh/i.test(ua) && navigator.maxTouchPoints > 1))
    return 'ios'
  return 'desktop'
}

/** Телефон или планшет любой ОС — «сканировать самого себя» бессмысленно. */
export function isMobileLike(): boolean {
  return detectPlatform() !== 'desktop'
}
