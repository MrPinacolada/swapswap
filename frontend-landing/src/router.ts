import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
} from 'vue-router'
import HomePage from './pages/HomePage.vue'
import DaromPage from './pages/DaromPage.vue'
import { trackPageView } from './lib/analytics'
import { isLegalSlug, legalLabel } from './lib/legalDocs'
import { DAROM_PATH, NEW_HOME_PATH, NEW_HOME_RELEASE, SEO } from './lib/homeRelease'

// History mode (clean paths) — Google Play needs direct, shareable URLs for the
// privacy policy and the account-deletion page. Both nginx.conf (try_files →
// /index.html) and vercel.json (rewrites) already fall back to the SPA entry.

/** Route meta title: a string, or a function of the resolved route. */
type MetaTitle = string | ((to: RouteLocationNormalized) => string | null)

const DEFAULT_TITLE = document.title // canonical marketing title from index.html
const ORIGIN = 'https://swapswap.ru'
// index.html ships the home description; per-route overrides (SEO-гейт 2026-07-16).
const DEFAULT_DESCRIPTION =
  document.querySelector<HTMLMetaElement>('meta[name="description"]')?.content ?? ''

/** Per-route meta description (canonical строится из пути автоматически). */
function routeDescription(to: RouteLocationNormalized): string {
  if (to.path.startsWith('/legal/')) {
    const label = legalLabel(String(to.params.slug))
    return label ? `${label} сервиса SWAPSWAP. Официальная редакция документа.` : DEFAULT_DESCRIPTION
  }
  // Лендинг, который сейчас НЕ на главной (src/lib/homeRelease.ts); у главной описание в index.html.
  if (to.path !== '/' && to.path === NEW_HOME_PATH) return SEO.newHome.description
  if (to.path !== '/' && to.path === DAROM_PATH) return SEO.darom.description
  if (to.path === '/delete-account')
    return 'Как удалить аккаунт SWAPSWAP и персональные данные: из приложения или по запросу на support@swapswap.ru.'
  if (to.path === '/pricing')
    // Без конкретной цены: мета-описание статично, а прайс живёт в конфиге бэка — числом здесь
    // оно неизбежно протухнет (scripts/check_prices.py ловит такие вторые источники правды).
    return 'Цены SWAPSWAP: отдавать и забирать вещи бесплатно. Платная функция одна, виртуальная примерка: разовые пакеты без подписки, первые примерки бесплатны.'
  if (to.path.startsWith('/pay'))
    return 'Пакеты виртуальных примерок SWAPSWAP: оплата картой или СБП через ЮKassa, зачисление на аккаунт по номеру телефона.'
  if (to.path === '/zaberem')
    return 'Бесплатно приедем и заберём ненужную одежду в Казани. Сами сфотографируем и отдадим тем, кому она нужна. Оставь заявку, перезвоним и договоримся о времени.'
  if (to.path === '/mood')
    return 'Анкета «Твой мудборд»: фото, цвета у лица, направления и образы, по которым мы вручную соберём коллаж и список вещей.'
  return DEFAULT_DESCRIPTION
}

const router = createRouter({
  history: createWebHistory(),
  routes: [
    // Два лендинга, какой на главной — решает NEW_HOME_RELEASE (src/lib/homeRelease.ts, owner
    // 2026-09-26): до выхода Shop в мобилке главная — прежний «Отдай, что не носишь», новый
    // (концепт Claude Design: Shop, Kids, Даром) — на /darom и закрыт от индексации.
    // Страница на главной грузится с бандлом, вторая — отдельным чанком: ветку с константой Rollup
    // выкидывает на сборке, и статический импорт второй страницы уходит вместе с ней.
    //
    // Новый лендинг: своя шапка и подвал в комикс-слое, поэтому `chrome: 'zine'` — App.vue по
    // нему ставит их вместо общих.
    {
      path: NEW_HOME_PATH,
      component: NEW_HOME_RELEASE ? HomePage : () => import('./pages/HomePage.vue'),
      meta: NEW_HOME_RELEASE
        ? { chrome: 'zine' }
        : {
            chrome: 'zine',
            title: SEO.newHome.routeTitle satisfies MetaTitle,
            // Превью: рассказывает про ленты, которых у пользователей в приложении ещё нет.
            robots: 'noindex',
          },
    },
    {
      path: DAROM_PATH,
      component: NEW_HOME_RELEASE ? () => import('./pages/DaromPage.vue') : DaromPage,
      meta: NEW_HOME_RELEASE ? { title: SEO.darom.routeTitle satisfies MetaTitle } : {},
    },
    {
      path: '/legal/:slug',
      component: () => import('./pages/LegalPage.vue'),
      props: true,
      // Unknown slugs are not documents — send them home instead of a dead fetch.
      beforeEnter: (to) => (isLegalSlug(String(to.params.slug)) ? true : { path: '/' }),
      meta: { title: ((to) => legalLabel(String(to.params.slug))) satisfies MetaTitle },
    },
    {
      path: '/delete-account',
      component: () => import('./pages/DeleteAccountPage.vue'),
      meta: { title: 'Удаление аккаунта и данных' satisfies MetaTitle },
    },
    // Мостик «из бота обратно в приложение»: Telegram не пускает схему swap:// в inline-кнопки,
    // поэтому кнопка ведёт сюда, а страница уже открывает приложение (owner 2026-07-30).
    {
      path: '/open',
      component: () => import('./pages/OpenAppPage.vue'),
      meta: { title: 'Открыть приложение' satisfies MetaTitle },
    },
    // Посадочная QR «с компа на телефон»: скан ведёт сюда, страница по userAgent разводит
    // iOS → App Store, Android → Google Play, десктоп и прочее → #download главной.
    // QR на сайте показываются только десктопу.
    {
      path: '/get',
      component: () => import('./pages/GetAppPage.vue'),
      meta: { title: 'Скачать приложение' satisfies MetaTitle },
    },
    // Публичная витрина цен: ЮKassa требует видимый прайс без авторизации (и людям так честнее).
    {
      path: '/pricing',
      component: () => import('./pages/PricingPage.vue'),
      meta: { title: 'Цены' satisfies MetaTitle },
    },
    // D-55 PR-L1: касса примерок + return_url ЮKassa; /oferta — короткий адрес для чеков/писем.
    {
      path: '/pay',
      component: () => import('./pages/PayPage.vue'),
      meta: { title: 'Пакеты примерок' satisfies MetaTitle },
    },
    {
      path: '/pay/success',
      component: () => import('./pages/PaySuccessPage.vue'),
      meta: { title: 'Оплата' satisfies MetaTitle },
    },
    // Посадочная под Яндекс.Директ на выездной сбор вещей (D-78). Отдельный маршрут, а не
    // якорь на главной: там фикс-док «Скачать приложение» перехватывает оплаченный клик.
    {
      path: '/zaberem',
      component: () => import('./pages/PickupLandingPage.vue'),
      meta: { title: 'Заберём вещи' satisfies MetaTitle },
    },
    // Анкета «Твой мудборд» (docs/research/mood-2026-10-10): разовый тест фичи, ссылка
    // раздаётся руками в чаты, индексировать нечего. Отдельный чанк, как /zaberem.
    // `chrome: 'focus'` — App.vue убирает общий подвал: длинная форма с панелью «Дальше» внизу,
    // соцсети и вордмарк под ней только отвлекают (реквизиты страница ставит сама, тихо).
    {
      path: '/mood',
      component: () => import('./pages/MoodboardPage.vue'),
      meta: { title: 'Твой мудборд' satisfies MetaTitle, robots: 'noindex, nofollow', chrome: 'focus' },
    },
    // Приземление реферальной ссылки (D-132). ⚠️ ОБЯЗАТЕЛЬНО ВЫШЕ catch-all: он редиректит всё
    // неизвестное на главную, и без этого маршрута ссылка из мессенджера молча роняла бы
    // человека на лендинг — без токена, то есть без приглашения.
    // `robots: noindex` — страница персональная по смыслу: у каждой свой токен, в поиске ей
    // делать нечего. В robots.txt при этом НЕ запрещаем: запрет на обход мешает роботу
    // прочитать сам noindex, и URL всё равно может попасть в выдачу голой строкой.
    {
      path: '/i/:token',
      component: () => import('./pages/ReferralInvitePage.vue'),
      props: true,
      meta: { title: 'Приглашение' satisfies MetaTitle, robots: 'noindex, nofollow' },
    },
    { path: '/oferta', redirect: '/legal/oferta' },
    // Ссылки с картинок шеринга (волна 5, 8.2). На проде их перекидывает nginx до загрузки страницы —
    // так метки видит первый просмотр Метрики. Здесь — запасной путь для дев-сервера: без него
    // catch-all ниже унёс бы на главную без меток.
    { path: '/m', redirect: { path: '/', query: { utm_source: 'app_share', utm_campaign: 'mood' } } },
    { path: '/z', redirect: { path: '/', query: { utm_source: 'app_share', utm_campaign: 'stars' } } },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    // Та же страница, хэш снят (клик по лого главной) — плавно наверх, а не прыжком.
    if (!to.hash && from.hash && to.path === from.path) {
      return { top: 0, behavior: reduce ? 'auto' : 'smooth' }
    }
    if (to.hash) {
      // vue-router scrolls via window.scrollTo (scroll-margin-top is ignored),
      // so clear the fixed header with an explicit offset. Honor reduced motion.
      // Шапка главной выше общей: 71 px плюс рваный край 22 px (scroll-margin-top там 92).
      const top = to.meta.chrome === 'zine' ? 92 : 84
      return { el: to.hash, top, behavior: reduce ? 'auto' : 'smooth' }
    }
    return { top: 0 }
  },
})

router.afterEach((to, from) => {
  const raw = to.meta.title as MetaTitle | undefined
  const title = typeof raw === 'function' ? raw(to) : raw
  // Разделитель «·», не длинное тире (правило копирайта лендинга, 2026-09-26).
  document.title = title ? `${title} · SWAPSWAP` : DEFAULT_TITLE

  // Персональные страницы (реферальная ссылка) закрываются от индексации на лету: тега в
  // index.html нет, иначе он закрыл бы весь сайт. Ставим и СНИМАЕМ — SPA живёт одним
  // документом, и оставленный noindex уехал бы на следующий маршрут вместе с человеком.
  const robots = to.meta.robots as string | undefined
  const robotsTag = document.querySelector<HTMLMetaElement>('meta[name="robots"]')
  if (robots) {
    const tag = robotsTag ?? document.createElement('meta')
    tag.name = 'robots'
    tag.content = robots
    if (!robotsTag) document.head.appendChild(tag)
  } else robotsTag?.remove()

  // Canonical всегда указывает на текущий маршрут нашего домена (SEO-гейт: был чужой swap.app).
  // Для noindex-страниц canonical ведёт на главную: свой адрес у каждого приглашения свой, и
  // канонизировать его на самого себя — значит предлагать поисковику отдельную страницу.
  const publicPath = robots || to.path === '/' ? '/' : to.path
  const canonical = document.querySelector<HTMLLinkElement>('link[rel="canonical"]')
  if (canonical) canonical.href = `${ORIGIN}${publicPath}`
  const description = document.querySelector<HTMLMetaElement>('meta[name="description"]')
  if (description) description.content = routeDescription(to)
  const ogUrl = document.querySelector<HTMLMetaElement>('meta[property="og:url"]')
  if (ogUrl) ogUrl.content = `${ORIGIN}${to.path === '/' ? '/' : to.path}`

  // Счётчики в index.html срабатывают один раз, при загрузке документа. У нас SPA — без этой
  // досылки все переходы (/pricing, /faq, /privacy, /pay) считались бы одной страницей, и
  // статистика по разделам была бы пустой.
  //
  // НО первую навигацию досылать нельзя: `afterEach` срабатывает и на ней, а просмотр этой же
  // страницы уже отправил `ym(..., 'init', ...)` из index.html. Отладка Метрики показывала два
  // PageView с одним URL подряд (owner 2026-08-05). Это не косметика: визит с одним просмотром
  // считается отказом, с двумя — уже нет, то есть страница выглядела вовлекающей на ровном
  // месте. Ровно та цифра, по которой судят о качестве трафика из Директа.
  // На первой навигации `from` — стартовая локация роутера, у неё пустой `matched`.
  if (from.matched.length > 0) trackPageView()
})

export default router
