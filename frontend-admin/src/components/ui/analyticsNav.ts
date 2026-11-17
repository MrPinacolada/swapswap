import { computed } from 'vue'

import { auth } from '../../stores/auth'
import type { SubNavItem } from './contracts'

const ALL: SubNavItem[] = [
  { key: 'overview', label: 'Обзор', to: '/analytics' },
  // SPEC-2, шаг 10: семь чисел эксперимента по неделям регистрации.
  { key: 'experiment', label: 'Эксперимент', to: '/analytics/experiment' },
  // D-160: всё про платное в одном месте — бесплатное, касса, оплата, пакеты, нуджи бота.
  { key: 'paid', label: 'Платные функции', to: '/analytics/paid' },
  { key: 'money', label: 'Себестоимость', to: '/analytics/money' },
  // Owner 2026-10-02: сценарий окупаемости — допущения вводятся руками, факт подставлен.
  { key: 'payback', label: 'Окупаемость', to: '/analytics/payback' },
  { key: 'looks', label: 'Образы дня', to: '/analytics/looks' },
  // Шаг 3а аналитики v2: сырые события (`session_id`, props) только супер-админу, бэк отвечает
  // 403 остальным. Пункт скрыт, роут закрыт гардом в router.ts.
  { key: 'events', label: 'Сырые события', to: '/analytics/events' },
]

/** Подстраницы раздела «Аналитика» — одна SubNav на все страницы раздела (UX 04 §1.1: путь
 *  `/analytics/money` остаётся, подпись — «Себестоимость»; «Деньги» — только новый раздел).
 *  computed, а не массив: набор пунктов зависит от роли, а `me` приезжает после старта.
 *  В шаблоне `<script setup>` ref разворачивается сам: `:items="ANALYTICS_SUBNAV"`. */
export const ANALYTICS_SUBNAV = computed<SubNavItem[]>(() =>
  auth.isSuperadmin ? ALL : ALL.filter((i) => i.key !== 'events'),
)
