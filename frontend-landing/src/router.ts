import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
} from 'vue-router'
import HomePage from './pages/HomePage.vue'
import { trackPageView } from './lib/analytics'
import { isLegalSlug, legalLabel } from './lib/legalDocs'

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
  // Прежняя главная и её ведущий запрос «отдать ОДЕЖДУ даром» (SEO-гейт 2026-08-01) — с 2026-09-26
  // здесь; у главной своё описание в index.html.
  if (to.path === '/darom')
    return 'Отдай одежду, которую не носишь, и забери понравившуюся бесплатно. Без денег и комиссий, за баллы. Больше всего вещей в Казани.'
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
  return DEFAULT_DESCRIPTION
}

const router = createRouter({
  history: createWebHistory(),
  routes: [
    // Главная — концепт 2026-09-26 (Claude Design, owner). Своя шапка и подвал в комикс-слое,
    // поэтому `chrome: 'zine'`: App.vue по нему ставит их вместо общих.
    { path: '/', component: HomePage, meta: { chrome: 'zine' } },
    // Прежняя главная («Отдай, что не носишь») целиком, как была до 2026-09-26: на неё ведёт
    // «Как работает SWAP Даром» из подвала новой главной. Лениво — новой главной её секции не нужны.
    {
      path: '/darom',
      component: () => import('./pages/DaromPage.vue'),
      meta: { title: 'Отдать одежду даром: как работает SWAP Даром' satisfies MetaTitle },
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
    // iOS → App Store, Android → #download. QR на сайте показываются только десктопу.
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
