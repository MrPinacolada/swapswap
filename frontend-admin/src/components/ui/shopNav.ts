import type { SubNavItem } from './contracts'

/** Подстраницы раздела «Магазины» (D-0.36, 08-ui-final §3): магазины и очередь узлов категорий.
 *  Бейдж очереди страницы ставят сами (сумма `pending_nodes` по магазинам). */
export function shopSubnav(pending?: number): SubNavItem[] {
  return [
    { key: 'stores', label: 'Магазины', to: '/shop/stores' },
    { key: 'category-map', label: 'Категории', to: '/shop/category-map', badge: pending || undefined },
  ]
}
