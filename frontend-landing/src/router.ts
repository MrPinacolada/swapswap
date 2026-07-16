import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
} from 'vue-router'
import HomePage from './pages/HomePage.vue'
import { isLegalSlug, legalLabel } from './lib/legalDocs'

// History mode (clean paths) — Google Play needs direct, shareable URLs for the
// privacy policy and the account-deletion page. Both nginx.conf (try_files →
// /index.html) and vercel.json (rewrites) already fall back to the SPA entry.

/** Route meta title: a string, or a function of the resolved route. */
type MetaTitle = string | ((to: RouteLocationNormalized) => string | null)

const DEFAULT_TITLE = document.title // canonical marketing title from index.html

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: HomePage },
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
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior(to, _from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.hash) {
      // vue-router scrolls via window.scrollTo (scroll-margin-top is ignored),
      // so clear the fixed header with an explicit offset. Honor reduced motion.
      const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      return { el: to.hash, top: 84, behavior: reduce ? 'auto' : 'smooth' }
    }
    return { top: 0 }
  },
})

router.afterEach((to) => {
  const raw = to.meta.title as MetaTitle | undefined
  const title = typeof raw === 'function' ? raw(to) : raw
  document.title = title ? `${title} — SWAP` : DEFAULT_TITLE
})

export default router
