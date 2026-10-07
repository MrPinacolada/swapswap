/**
 * Куда ведёт /open (автопост в Telegram, docs/research/tg-autopost-2026-10-07 §6.1).
 *
 * Telegram пускает в url-кнопки только https, поэтому кнопка под постом ведёт на
 * `https://swapswap.ru/open?look=<public_id>` (пост образа дня) или `?to=darom` (пост сделки), а
 * страница уже открывает приложение на нужном экране. Здесь только чистые функции: разбор query,
 * диплинк приложения и метки для трекеров AppMetrica. Ни DOM, ни env.
 *
 * Query приходит снаружи, поэтому разбор строгий: `look` — ровно 10 символов base62 (формат
 * `public_id` поста), `to` — только `darom`. Всё прочее молча игнорируется, и страница ведёт
 * себя как раньше (голое `swap://`): чужая строка не должна попасть ни в схему приложения, ни
 * в параметры трекера.
 */

export type OpenTarget = { kind: 'look'; id: string } | { kind: 'darom' }

/** Значение из `route.query`: строка, null или массив (повторённый параметр). */
type QueryValue = string | null | undefined | (string | null)[]

const LOOK_ID = /^[0-9A-Za-z]{10}$/

/** Повторённый параметр (`?look=a&look=b`) не угадываем: берём, только если значение одно. */
function single(v: QueryValue): string | null {
  if (typeof v === 'string') return v
  if (Array.isArray(v) && v.length === 1 && typeof v[0] === 'string') return v[0]
  return null
}

/** `look` важнее `to`: ссылка с обоими — это ссылка на образ. */
export function parseOpenTarget(look: QueryValue, to: QueryValue): OpenTarget | null {
  const id = single(look)
  if (id !== null && LOOK_ID.test(id)) return { kind: 'look', id }
  if (single(to) === 'darom') return { kind: 'darom' }
  return null
}

/** Адрес в приложении. Без цели — голое `swap://`, как было до автопоста. */
export function appDeeplink(target: OpenTarget | null): string {
  if (!target) return 'swap://'
  return target.kind === 'look' ? `swap://look/${target.id}` : 'swap://darom'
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
    utm_campaign: target.kind === 'look' ? 'daily_look' : 'deal_done',
  }
}

/**
 * Примеры (автотестов в лендинге нет, раннер — новая зависимость под гейтом; проверка — глазами
 * или `node` по собранному модулю):
 *   parseOpenTarget('aB3dE5fG7h', undefined) → { kind: 'look', id: 'aB3dE5fG7h' }
 *   parseOpenTarget('aB3dE5fG7', undefined)  → null  (9 символов)
 *   parseOpenTarget('aB3dE5fG7-', undefined) → null  (не base62)
 *   parseOpenTarget(undefined, 'darom')      → { kind: 'darom' }
 *   parseOpenTarget(undefined, 'shop')       → null
 *   appDeeplink({ kind: 'look', id: 'aB3dE5fG7h' }) → 'swap://look/aB3dE5fG7h'
 *   трекер Android для образа → …/serve/822686035774359756?utm_source=telegram&utm_medium=channel
 *     &utm_campaign=daily_look&deeplink=swap%3A%2F%2Flook%2FaB3dE5fG7h
 */
