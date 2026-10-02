import type { SubNavItem } from './contracts'

/** Подстраницы раздела «Аналитика» — одна SubNav на все страницы раздела (UX 04 §1.1: путь
 *  `/analytics/money` остаётся, подпись — «Себестоимость»; «Деньги» — только новый раздел). */
export const ANALYTICS_SUBNAV: SubNavItem[] = [
  { key: 'overview', label: 'Обзор', to: '/analytics' },
  // D-160: всё про платное в одном месте — бесплатное, касса, оплата, пакеты, нуджи бота.
  { key: 'paid', label: 'Платные функции', to: '/analytics/paid' },
  { key: 'money', label: 'Себестоимость', to: '/analytics/money' },
  // Owner 2026-10-02: сценарий окупаемости — допущения вводятся руками, факт подставлен.
  { key: 'payback', label: 'Окупаемость', to: '/analytics/payback' },
  { key: 'looks', label: 'Образы дня', to: '/analytics/looks' },
  { key: 'events', label: 'Сырые события', to: '/analytics/events' },
]
