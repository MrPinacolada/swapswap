/**
 * Куда ведёт /open (автопост в Telegram, docs/research/tg-autopost-2026-10-07 §6.1).
 *
 * Telegram пускает в url-кнопки только https, поэтому кнопка под постом ведёт на
 * `https://swapswap.ru/open?look=<public_id>` (пост образа), а страница уже открывает приложение
 * на нужном экране. Посты сделок Даром (`?to=darom`) сняты вместе с линией 25.10: такая ссылка из
 * старого поста ведёт как голая. Здесь только чистые функции: разбор query,
 * диплинк приложения и метки для трекеров AppMetrica. Ни DOM, ни env.
 *
 * Query приходит снаружи, поэтому разбор строгий: `look` — ровно 10 символов base62 (формат
 * `public_id` поста). Всё прочее молча игнорируется, и страница ведёт
 * себя как раньше (голое `swap://`): чужая строка не должна попасть ни в схему приложения, ни
 * в параметры трекера.
 */

export type OpenTarget = { kind: 'look'; id: string }

/** Значение из `route.query`: строка, null или массив (повторённый параметр). */
type QueryValue = string | null | undefined | (string | null)[]

const LOOK_ID = /^[0-9A-Za-z]{10}$/

/** Повторённый параметр (`?look=a&look=b`) не угадываем: берём, только если значение одно. */
function single(v: QueryValue): string | null {
  if (typeof v === 'string') return v
  if (Array.isArray(v) && v.length === 1 && typeof v[0] === 'string') return v[0]
  return null
}

export function parseOpenTarget(look: QueryValue): OpenTarget | null {
  const id = single(look)
  if (id !== null && LOOK_ID.test(id)) return { kind: 'look', id }
  return null
}

/** Адрес в приложении. Без цели — голое `swap://`, как было до автопоста. */
export function appDeeplink(target: OpenTarget | null): string {
  if (!target) return 'swap://'
  return `swap://look/${target.id}`
}

/**
 * Метки для трекерных ссылок сторов: диплинк (его AppMetrica отдаёт приложению после установки,
 * §6.2 п. 3) и источник «канал в Telegram». Метки поста перекрывают метки визита: человек пришёл
 * по кнопке под постом, и установку надо засчитать посту. Кодирование `deeplink` делает
 * URLSearchParams при сборке ссылки.
 */
export function openTrackerOverrides(target: OpenTarget | null): Record<string, string> {
  if (!target) return {}
  return {
    deeplink: appDeeplink(target),
    utm_source: 'telegram',
    utm_medium: 'channel',
    utm_campaign: 'daily_look',
  }
}

/**
 * Примеры (автотестов в лендинге нет, раннер — новая зависимость под гейтом; проверка — глазами
 * или `node` по собранному модулю):
 *   parseOpenTarget('aB3dE5fG7h') → { kind: 'look', id: 'aB3dE5fG7h' }
 *   parseOpenTarget('aB3dE5fG7')  → null  (9 символов)
 *   parseOpenTarget('aB3dE5fG7-') → null  (не base62)
 *   appDeeplink({ kind: 'look', id: 'aB3dE5fG7h' }) → 'swap://look/aB3dE5fG7h'
 *   трекер Android для образа → …/serve/822686035774359756?utm_source=telegram&utm_medium=channel
 *     &utm_campaign=daily_look&deeplink=swap%3A%2F%2Flook%2FaB3dE5fG7h
 */
