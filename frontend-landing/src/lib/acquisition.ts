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
const UTM_KEYS = ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term'] as const

/** utm_term режется по 128, а не по 64, как остальные ключи: в выгрузке Директа есть фразы вида
 *  «пункт приема вещей для малоимущих казань», и на 64 разные запросы схлопнулись бы в общий
 *  префикс и склеились в одну строку отчёта (P1, code-fixes.md §1.1). 128 - допущение: точного
 *  максимума макроса {keyword} в справочниках набора нет. */
const utmLimit = (k: (typeof UTM_KEYS)[number]): number => (k === 'utm_term' ? 128 : 64)

/** Клик-идентификаторы площадок. Пара «значение + имя параметра» вместо колонки на площадку:
 *  иначе каждая новая площадка требует миграции таблицы и переписывания отчёта (P1, §1.1).
 *  ⚠️ Имя макроса VK для ссылки НА САЙТ в справочниках не зафиксировано (открытый вопрос В-1) -
 *  строка стоит авансом, чтобы владелец мог дописать макрос в кабинете без релиза лендинга. */
const CLICK_ID_KEYS = ['yclid', 'gclid', 'vk_clickid'] as const

type Utm = Partial<Record<(typeof UTM_KEYS)[number], string>> & {
  click_id?: string
  click_id_kind?: (typeof CLICK_ID_KEYS)[number]
}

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

/**
 * Дописывает источник, когда метки пришли, а `utm_source` в них нет.
 *
 * Директ размечает ссылки как `utm_campaign=search&utm_content={ad_id}&utm_term={keyword}` -
 * без источника и канала (data.md §A2, code-fixes.md §0). Прежний фолбэк по рефереру срабатывал
 * только когда меток нет ВООБЩЕ, поэтому такой клик уезжал с пустым `utm_source`: кампания в
 * отчёте записана, источник пуст, а строка при этом числится неатрибуцированной (P2, §2.2).
 *
 * Правило ОДНО, независимо от того, дописала площадка клик-идентификатор или нет. Первая
 * редакция этой функции разводила два случая (`yclid` → `cpc`, рефер → `referral`) и тем самым
 * ломала ровно то, что чинила: ключ группировки отчёта «откуда пришли» -
 * `(source, medium, campaign, content)` (`api/admin_analytics.py:385`), а `yclid` Директ
 * дописывает не в каждом клике. Одна кампания разложилась бы на две строки, отличающиеся только
 * каналом. Поэтому источник и канал считаются по отдельности:
 *  - источник: есть `yclid` → `yandex`, иначе догадка по рефереру (нет ни того ни другого -
 *    не выдумываем, выходим);
 *  - канал: пришёл свой `utm_medium` - не трогаем; иначе есть `utm_campaign` → `cpc`;
 *    иначе `referral`.
 *
 * Почему наличие `utm_campaign` считается признаком платного трафика: имя кампании подставляет
 * в ссылку рекламный кабинет, органическая выдача и обычные ссылки его не несут в принципе.
 * Значит `utm_campaign` при пустом `utm_source` - это почти наверняка недоразмеченная ссылка из
 * кабинета, а не переход из поиска или из чужого поста.
 *
 * На честно размеченные ссылки правило не влияет вообще: там стоит `utm_source`, и функция
 * выходит на первой строке, ничего не додумывая. Уже пришедшие метки не затираются никогда -
 * явный UTM честнее догадки.
 */
function fillMissingSource(utm: Utm): void {
  if (utm.utm_source) return
  const source = utm.click_id_kind === 'yclid' ? 'yandex' : referrerUtm()?.utm_source
  if (!source) return
  utm.utm_source = source
  utm.utm_medium = utm.utm_medium ?? (utm.utm_campaign ? 'cpc' : 'referral')
}

/** Вызывается один раз при загрузке страницы (main.ts), ДО того как роутер что-то сделает. */
export function captureUtm(): void {
  try {
    const params = new URLSearchParams(window.location.search)
    const utm: Utm = {}
    for (const k of UTM_KEYS) {
      const v = params.get(k)?.trim()
      if (v) utm[k] = v.slice(0, utmLimit(k))
    }
    // Первый найденный из allowlist: площадки не ставят два клик-идентификатора сразу, а если
    // поставят - берём известный нам по порядку списка, а не случайный.
    const kind = CLICK_ID_KEYS.find((k) => params.get(k)?.trim())
    if (kind) {
      utm.click_id = (params.get(kind) as string).trim().slice(0, 128)
      utm.click_id_kind = kind
    }
    if (Object.keys(utm).length) {
      fillMissingSource(utm)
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

/** Мост визита. Экспортируется, потому что из него же строится `referrer=` Play-ссылки
 *  (lib/stores.ts): один источник на оба канала, иначе `acquisition_clicks` и Install Referrer
 *  скажут о разных кампаниях по одному клику и расхождение нечем будет объяснить (A2-FR-02). */
export function storedUtm(): Utm {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) ?? '{}') as Utm
  } catch {
    return {}
  }
}

/** Место, откуда человек уходит в магазин. Попадает в `utm_campaign` при пустом мосте.
 *  `hero` — «Скачать» в шапке и первом экране главной (концепт 2026-09-26): с телефона она
 *  ведёт прямо в стор, минуя финальный экран. */
export type ReferrerContext = 'cta' | 'install' | 'get' | 'invite' | 'hero'

/** `&`, `=` и `#` внутри значения расклеили бы пару ключ-значение при разборе referrer'а на той
 *  стороне: payload кодируется один раз ЦЕЛИКОМ (code-fixes.md §4.4), внутреннего экранирования
 *  в нём нет. Метки приходят из URL, то есть от недоверенного клиента - режем здесь. */
const referrerSafe = (v: string): string => v.replace(/[&=#]/g, ' ').trim()

/**
 * Значение параметра `referrer` для ссылки в Google Play (P1, code-fixes.md §1.2, гейт A2-FR-02).
 *
 * Возвращает СЫРОЙ payload `utm_source=..&utm_medium=..&..`; кодирует его целиком `playUrl`,
 * ровно один раз - так выглядит образец в §4.4 плана, и так его разбирает Install Referrer.
 *
 * Клик-идентификатор сюда НЕ кладётся: формат гейта перечисляет только `utm_*`, а сам `click_id`
 * и так уезжает в `acquisition_clicks` вместе с кликом.
 * Реферальный токен `/i/<token>` попасть сюда не может ни при каком раскладе (A2-FR-04): он
 * живёт в пути роутера, а мост наполняется исключительно из query-параметров (`captureUtm`).
 */
export function buildReferrer(context: ReferrerContext): string {
  const utm = storedUtm()
  const parts: string[] = []
  for (const k of UTM_KEYS) {
    const v = utm[k]?.trim()
    if (v) parts.push(`${k}=${referrerSafe(v).slice(0, utmLimit(k))}`)
  }
  // Пусто - клик всё равно размечаем (A2-FR-03): иначе органика с лендинга и прямой заход в
  // Play неразличимы, а это два канала с разной ценой.
  if (!parts.length) return `utm_source=swapswap.ru&utm_medium=referral&utm_campaign=${context}`
  return parts.join('&')
}

/** Клик скачивания / приземление QR: `platform` — что нажали (download_apk, get_ios, …). */
export function sendAcquisition(platform: string): void {
  try {
    const utm = storedUtm()
    // Клик без меток тоже шлём: «органика с лендинга» в разбивке честнее дыры.
    // Спред уносит и новые поля моста (utm_term, click_id, click_id_kind) - бэк принимает их
    // как опциональные и режет по своим лимитам (P2, code-fixes.md §2.1); старый бэк лишние
    // ключи просто игнорирует, ответ остаётся 204.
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

/**
 * Примеры «вход → ожидаемый мост» для `captureUtm` + `fillMissingSource`.
 * Автотестов в лендинге нет (нет раннера, новая зависимость требует гейта), поэтому проверять
 * глазами: открыть URL, посмотреть `sessionStorage['swap.utm']` в консоли.
 *
 * 1. Директ дописал `yclid`, `utm_source` в ссылке нет (кампания `swap_search_all`):
 *      URL     /?utm_campaign=search&utm_content=1234&utm_term=куда+отдать+вещи&yclid=987
 *      Referer любой
 *      Мост    { utm_campaign: 'search', utm_content: '1234', utm_term: 'куда отдать вещи',
 *                click_id: '987', click_id_kind: 'yclid',
 *                utm_source: 'yandex', utm_medium: 'cpc' }
 *
 * 2. Тот же клик той же кампании, но `yclid` не дописался; человек пришёл с поиска Яндекса:
 *      URL     /?utm_campaign=search&utm_content=1234&utm_term=куда+отдать+вещи
 *      Referer https://yandex.ru/search/?text=…
 *      Мост    { utm_campaign: 'search', utm_content: '1234', utm_term: 'куда отдать вещи',
 *                utm_source: 'yandex', utm_medium: 'cpc' }
 *      Ключевое: `utm_medium` тот же `cpc`, что в (1). Случаи 1 и 2 склеиваются в ОДНУ строку
 *      отчёта; до починки (2) уезжала отдельной строкой с `medium: 'referral'`.
 *
 * 3. Чистая органика: меток нет ни одной, пришёл с того же поиска Яндекса:
 *      URL     /
 *      Referer https://yandex.ru/search/?text=…
 *      Мост    { utm_source: 'yandex', utm_medium: 'referral' }
 *      `fillMissingSource` тут не вызывается вовсе (веткой ниже работает фолбэк по рефереру),
 *      и платным этот заход не притворяется: `utm_campaign` нет. Отдельная строка отчёта - как
 *      и должно быть, это другой канал с другой ценой.
 *
 * Контрольный случай, менять поведение которого нельзя: `?utm_source=vk&utm_campaign=…` уезжает
 * ровно как пришёл - при заполненном `utm_source` функция выходит первой же строкой.
 */
