import { createRouter, createWebHistory } from 'vue-router'

import { auth } from './stores/auth'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/events' },
    { path: '/login', component: () => import('./pages/LoginPage.vue') },
    { path: '/events', component: () => import('./pages/EventsPage.vue') },
    { path: '/events/new', component: () => import('./pages/EventFormPage.vue') },
    { path: '/events/:id', component: () => import('./pages/EventFormPage.vue') },
    { path: '/moderation', component: () => import('./pages/ModerationPage.vue') },
    { path: '/neuro-audit', component: () => import('./pages/NeuroAuditPage.vue') },
    { path: '/deals', component: () => import('./pages/DealsPage.vue') },
    { path: '/deals/:id', component: () => import('./pages/DealDetailPage.vue') },
    { path: '/users', component: () => import('./pages/UsersPage.vue') },
    { path: '/users/:id', component: () => import('./pages/UserDetailPage.vue') },
    { path: '/user-reports', component: () => import('./pages/UserReportsPage.vue') },
    { path: '/feedback', component: () => import('./pages/FeedbackPage.vue') },
    { path: '/pickup-requests', component: () => import('./pages/PickupRequestsPage.vue') },
    { path: '/seed-accounts', component: () => import('./pages/SeedAccountsPage.vue') },
    { path: '/passkeys', component: () => import('./pages/PasskeysPage.vue') },
    { path: '/notify-targets', component: () => import('./pages/NotifyTargetsPage.vue') },
    // D-86: работа от имени посевного аккаунта. Открывается в отдельной вкладке и живёт по своим
    // правилам — токен приходит во фрагменте адреса, а не из сессии админки (см. SeedSessionPage).
    { path: '/seed-session/:id', component: () => import('./pages/SeedSessionPage.vue') },
    { path: '/analytics', component: () => import('./pages/AnalyticsPage.vue') },
    { path: '/analytics/events', component: () => import('./pages/AnalyticsEventsPage.vue') },
    { path: '/analytics/looks', component: () => import('./pages/AnalyticsLooksPage.vue') },
  { path: '/analytics/money', component: () => import('./pages/AnalyticsMoneyPage.vue') },
  ],
})

router.beforeEach((to) => {
  // D-86: сессия посевного аккаунта не пользуется токеном админки — она приносит свой во
  // фрагменте адреса. Гонять её через гард бессмысленно: он проверяет не тот доступ и выкинул
  // бы вкладку на /login ровно в тот момент, когда владелец вышел из CRM в соседней.
  if (to.path.startsWith('/seed-session/')) return true
  const isLogin = to.path === '/login'
  if (!isLogin && !auth.isAuthed) return { path: '/login' }
  if (isLogin && auth.isAuthed) return { path: '/events' }
  return true
})
