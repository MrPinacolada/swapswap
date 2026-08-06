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
    { path: '/user-reports', component: () => import('./pages/UserReportsPage.vue') },
    { path: '/feedback', component: () => import('./pages/FeedbackPage.vue') },
    { path: '/pickup-requests', component: () => import('./pages/PickupRequestsPage.vue') },
    { path: '/analytics', component: () => import('./pages/AnalyticsPage.vue') },
    { path: '/analytics/events', component: () => import('./pages/AnalyticsEventsPage.vue') },
  ],
})

router.beforeEach((to) => {
  const isLogin = to.path === '/login'
  if (!isLogin && !auth.isAuthed) return { path: '/login' }
  if (isLogin && auth.isAuthed) return { path: '/events' }
  return true
})
