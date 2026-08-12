/**
 * Мост «реклама → регистрация» (owner 2026-08-12), сторона лендинга.
 *
 * UTM живут в URL захода, а регистрация происходит в приложении — установка рвёт цепочку.
 * Лендинг делает две вещи: (1) при загрузке страницы запоминает utm_* из URL в sessionStorage
 * (переживает SPA-навигацию до кнопки «Скачать»; last-touch — новые метки перезаписывают);
 * (2) при каждом клике скачивания шлёт их на бэк fire-and-forget. Бэк пишет клик с хэшем IP и
 * при регистрации нового юзера с того же IP за 72ч штампует источник (см. acquisition_service).
 *
 * Отправка НИКОГДА не мешает основному действию: keepalive-fetch без await результата, ошибки
 * глотаются — аналитика не повод сломать скачивание.
 */
import { API_BASE } from './api'

const KEY = 'swap.utm'
const UTM_KEYS = ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content'] as const

type Utm = Partial<Record<(typeof UTM_KEYS)[number], string>>

/** Реферер → источник: соцсети и поиск видны и без UTM (браузер сам говорит, откуда пришёл).
 *  Telegram/WhatsApp реферер НЕ шлют — их трафик без метки неотличим от прямого захода, это
 *  ограничение веба, а не наше: к ссылкам в постах ТГ всегда дописывать utm_source. */
const REFERRER_SOURCES: [RegExp, string][] = [
  [/(^|\.)vk\.com$|(^|\.)vkontakte\.ru$/, 'vk'],
  [/instagram\.com$/, 'instagram'],
  [/(^|\.)t\.me$|telegram\.org$/, 'telegram'],
  [/(^|\.)ok\.ru$/, 'ok'],
  [/(^|\.)dzen\.ru$/, 'dzen'],
  [/(^|\.)ya\.ru$|yandex\./, 'yandex'],
  [/google\./, 'google'],
]

function referrerUtm(): Utm | null {
  try {
    if (!document.referrer) return null
    const host = new URL(document.referrer).hostname.toLowerCase()
    if (!host || host === window.location.hostname) return null
    const known = REFERRER_SOURCES.find(([re]) => re.test(host))
    return { utm_source: (known?.[1] ?? host).slice(0, 64), utm_medium: 'referral' }
  } catch {
    return null
  }
}

/** Вызывается один раз при загрузке страницы (main.ts), ДО того как роутер что-то сделает. */
export function captureUtm(): void {
  try {
    const params = new URLSearchParams(window.location.search)
    const utm: Utm = {}
    for (const k of UTM_KEYS) {
      const v = params.get(k)?.trim()
      if (v) utm[k] = v.slice(0, 64)
    }
    if (Object.keys(utm).length) {
      sessionStorage.setItem(KEY, JSON.stringify(utm))
      return
    }
    // Без меток — пробуем реферер, но НЕ затираем уже сохранённые метки этого визита:
    // явный UTM всегда честнее догадки по рефереру.
    if (!sessionStorage.getItem(KEY)) {
      const ref = referrerUtm()
      if (ref) sessionStorage.setItem(KEY, JSON.stringify(ref))
    }
  } catch {
    /* sessionStorage может быть недоступен (private mode) — просто без атрибуции */
  }
}

function storedUtm(): Utm {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) ?? '{}') as Utm
  } catch {
    return {}
  }
}

/** Клик скачивания / приземление QR: `platform` — что нажали (download_apk, get_ios, …). */
export function sendAcquisition(platform: string): void {
  try {
    const utm = storedUtm()
    // Клик без меток тоже шлём: «органика с лендинга» в разбивке честнее дыры.
    void fetch(`${API_BASE}/analytics/acquisition`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...utm, platform: platform.slice(0, 32) }),
      keepalive: true, // переживает уход со страницы (редирект в стор сразу после клика)
    }).catch(() => undefined)
  } catch {
    /* ignore */
  }
}
