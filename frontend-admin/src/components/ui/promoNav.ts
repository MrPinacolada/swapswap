import type { SubNavItem } from './contracts'

/** Подстраницы раздела «Промокоды»: одноразовые (D-151) и для листовок (D-166). */
export const PROMO_SUBNAV: SubNavItem[] = [
  { key: 'codes', label: 'Одноразовые', to: '/promo-codes' },
  { key: 'campaigns', label: 'Для листовок', to: '/promo-campaigns' },
]
