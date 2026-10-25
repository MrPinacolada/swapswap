import { createRouter, createWebHistory } from 'vue-router'

import { auth } from './stores/auth'

// Именованные маршруты для всего, что гард и оболочка проверяют «по адресу» (15 M1): vue-router
// в нестрогом режиме сматчит `/invite/` со слешем на маршрут, но `to.path` останется `/invite/`,
// и сравнение со строкой отправило бы человека с инвайтом на /login (фрагмент с токеном при
// редиректе теряется). Сравниваем `to.name`, слеш в конце перестаёт быть особым случаем.
export const ROUTE = {
  login: 'login',
  invite: 'invite',
  enroll: 'enroll-passkey',
  admins: 'admins',
  seedSession: 'seed-session',
  analyticsEvents: 'analytics-events',
} as const

/**
 * Волна 7 (4.2): разделы Даром. При выключенном Даром пункт меню скрыт, прямой адрес ведёт на
 * «Эвенты». Меняющие ручки закрыл сервер (`require_darom_enabled`), здесь только вид.
 */
export const DAROM_PATHS = [
  '/moderation',
  '/neuro-audit',
  '/deals',
  '/pickup-requests',
  '/promo-codes',
  '/promo-campaigns',
  '/seed-accounts',
] as const

export function isDaromPath(path: string): boolean {
  return DAROM_PATHS.some((p) => path === p || path.startsWith(`${p}/`))
}

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/events' },
    { path: '/login', name: ROUTE.login, component: () => import('./pages/LoginPage.vue') },
    // D-139: принятие инвайта. Токен приходит во ФРАГМЕНТЕ адреса (/invite#<token>), страница
    // сама его читает и стирает; сессия админки здесь не используется (R-48). Если сессия
    // открыта, страница сама предлагает выйти — иначе accept перезаписал бы её (15 H1).
    { path: '/invite', name: ROUTE.invite, component: () => import('./pages/InviteAcceptPage.vue') },
    // D-139: обязательная регистрация ключа для именной учётки — единственная страница,
    // доступная сессии без ключа (R-26, R-51).
    { path: '/enroll-passkey', name: ROUTE.enroll, component: () => import('./pages/PasskeyEnrollPage.vue') },
    { path: '/events', component: () => import('./pages/EventsPage.vue') },
    { path: '/events/new', component: () => import('./pages/EventFormPage.vue') },
    { path: '/events/:id', component: () => import('./pages/EventFormPage.vue') },
    // D-138: «Деньги» — вкладки как сегмент пути: /money/summary · acquisition · fixed · features · hours
    { path: '/money/:tab?', component: () => import('./pages/MoneyPage.vue') },
    { path: '/admins', name: ROUTE.admins, component: () => import('./pages/AdminsPage.vue') },
    { path: '/moderation', component: () => import('./pages/ModerationPage.vue') },
    { path: '/neuro-audit', component: () => import('./pages/NeuroAuditPage.vue') },
    { path: '/deals', component: () => import('./pages/DealsPage.vue') },
    { path: '/deals/:id', component: () => import('./pages/DealDetailPage.vue') },
    { path: '/users', component: () => import('./pages/UsersPage.vue') },
    { path: '/users/:id', component: () => import('./pages/UserDetailPage.vue') },
    { path: '/user-reports', component: () => import('./pages/UserReportsPage.vue') },
    { path: '/feedback', component: () => import('./pages/FeedbackPage.vue') },
    { path: '/pickup-requests', component: () => import('./pages/PickupRequestsPage.vue') },
    // «Твой мудборд» (mood-2026-10-10 README §6): анкеты с лендинга /mood, только чтение. Смотрят
    // модераторы; имя, ник, почту и фото бэк отдаёт только супер-админу. Вкладка в `?tab=`.
    { path: '/moodboard', component: () => import('./pages/MoodboardPage.vue') },
    { path: '/moodboard/:id(\\d+)', component: () => import('./pages/MoodboardApplicationPage.vue') },
    // D-151: промокоды на баллы. Видят все модераторы; создавать/отзывать — только владелец (бэк 403).
    { path: '/promo-codes', component: () => import('./pages/PromoCodesPage.vue') },
    // D-166: промокоды для листовок — вкладка того же раздела, только владелец.
    { path: '/promo-campaigns', component: () => import('./pages/PromoCampaignsPage.vue') },
    { path: '/seed-accounts', component: () => import('./pages/SeedAccountsPage.vue') },
    { path: '/passkeys', component: () => import('./pages/PasskeysPage.vue') },
    { path: '/notify-targets', component: () => import('./pages/NotifyTargetsPage.vue') },
    // D-86: работа от имени посевного аккаунта. Открывается в отдельной вкладке и живёт по своим
    // правилам — токен приходит во фрагменте адреса, а не из сессии админки (см. SeedSessionPage).
    { path: '/seed-session/:id', name: ROUTE.seedSession, component: () => import('./pages/SeedSessionPage.vue') },
    { path: '/analytics', component: () => import('./pages/AnalyticsPage.vue') },
    // Шаг 3а аналитики v2: сырые события только супер-админу (гард ниже, бэк 403 сам).
    {
      path: '/analytics/events',
      name: ROUTE.analyticsEvents,
      component: () => import('./pages/AnalyticsEventsPage.vue'),
    },
    { path: '/analytics/looks', component: () => import('./pages/AnalyticsLooksPage.vue') },
    { path: '/analytics/money', component: () => import('./pages/AnalyticsMoneyPage.vue') },
    { path: '/analytics/paid', component: () => import('./pages/AnalyticsPaidPage.vue') },
    { path: '/analytics/payback', component: () => import('./pages/AnalyticsPaybackPage.vue') },
    // D-175/D-176: автопостинг в Telegram-канал (спек tg-autopost-2026-10-07 §7). Очередь — всем
    // модераторам; шаблоны текста правит супер-админ (бэк 403), креативы — только просмотр.
    { path: '/autopost', component: () => import('./pages/AutopostQueuePage.vue') },
    // §18 (D-184): «Звёзды» — обзор рубрики по знакам зодиака, сборка образа кнопкой (модераторы).
    { path: '/autopost/zodiac', component: () => import('./pages/AutopostZodiacPage.vue') },
    { path: '/autopost/text-templates', component: () => import('./pages/AutopostTextTemplatesPage.vue') },
    { path: '/autopost/text-templates/new', component: () => import('./pages/AutopostTextTemplateFormPage.vue') },
    { path: '/autopost/text-templates/:id(\\d+)', component: () => import('./pages/AutopostTextTemplateFormPage.vue') },
    { path: '/autopost/creatives', component: () => import('./pages/AutopostCreativesPage.vue') },
    // §17 «Мода в образе дня»: гайд стилиста, тренды недели, словарь фраз. Смотрят модераторы,
    // правит супер-админ (бэк 403). Вкладка — в `?tab=`.
    { path: '/fashion', component: () => import('./pages/FashionPage.vue') },
    // D-0.36: раздел «Магазины» (08-ui-final §3) — магазины-партнёры и очередь узлов категорий.
    { path: '/shop', redirect: '/shop/stores' },
    { path: '/shop/stores', component: () => import('./pages/ShopStoresPage.vue') },
    { path: '/shop/category-map', component: () => import('./pages/ShopCategoryMapPage.vue') },
  ],
})

router.beforeEach(async (to) => {
  // D-86: сессия посевного аккаунта не пользуется токеном админки — она приносит свой во
  // фрагменте адреса. Гонять её через гард бессмысленно: он проверяет не тот доступ и выкинул
  // бы вкладку на /login ровно в тот момент, когда владелец вышел из CRM в соседней.
  if (to.name === ROUTE.seedSession) return true
  // R-48: страница инвайта — вне гарда. Открытая в соседней вкладке сессия её не касается;
  // что делать с живой сессией, страница решает сама (15 H1).
  if (to.name === ROUTE.invite) return true

  const isLogin = to.name === ROUTE.login
  if (!isLogin && !auth.isAuthed) return { path: '/login' }
  // /login без сессии — пускаем СРАЗУ, до всего, что ниже: иначе проверка «сессии нет →
  // на /login» ниже зациклит редирект /login → /login (vue-router в проде это не ловит).
  if (isLogin) {
    if (!auth.isAuthed) return true
    return { path: auth.mustEnrollPasskey ? '/enroll-passkey' : '/events' }
  }

  // Сессия есть. Дожидаемся `me` (один раз на жизнь вкладки): по нему — гейт ключа и роль.
  await auth.ensureMe()
  if (!auth.isAuthed) return { path: '/login' } // /admin/me ответил 401 → сессия снята

  // R-26/R-51: именная учётка без ключа видит только регистрацию ключа. Бэк и так отдаст 403
  // на всё остальное — редирект нужен, чтобы это не выглядело как сломанная панель.
  if (auth.mustEnrollPasskey && to.name !== ROUTE.enroll) return { path: '/enroll-passkey' }
  // Ключ есть — на странице регистрации делать нечего.
  if (!auth.mustEnrollPasskey && to.name === ROUTE.enroll && auth.me) return { path: '/events' }

  // R-41: «Админы» — только супер-админ. Это удобство, не защита: бэк отвечает 403 сам.
  if (to.name === ROUTE.admins && auth.me && !auth.isSuperadmin) return { path: '/events' }
  // Шаг 3а аналитики v2: сырые события (`session_id`, props) — тоже только супер-админ.
  if (to.name === ROUTE.analyticsEvents && auth.me && !auth.isSuperadmin) return { path: '/analytics' }
  if (auth.daromOff && isDaromPath(to.path)) return { path: '/events' }
  return true
})
