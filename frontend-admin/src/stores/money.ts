import { reactive } from 'vue'

import { listHours } from '../api/money'

// Бейдж «Часы: N строк ждут» на пункте «Деньги» в сайдбаре (04-ux §4.1). Источник —
// `GET /admin/money/hours` → `totals.pending_rows`: выборка одной таблицы (15 M3, 16 M-3).
// Раньше бейдж ходил в `/admin/money/summary` — полный расчёт сводки с разбором
// `moderation_meta` всех вещей в Python ради одного числа, у каждого модератора при каждом
// открытии панели.
//
// Грузится один раз при появлении оболочки и после правок в «Часах»; «Сводка», получив то же
// число в своём ответе, присваивает его сюда напрямую (setMoneyBadge), без второго запроса.
// Ошибка — бейдж молчит, а `loaded` НЕ выставляется: следующий показ оболочки попробует снова.
export const moneyBadge = reactive<{ pendingHours: number; loaded: boolean }>({
  pendingHours: 0,
  loaded: false,
})

let inflight: Promise<void> | null = null

export function refreshMoneyBadge(): Promise<void> {
  if (inflight) return inflight
  inflight = (async () => {
    try {
      const h = await listHours()
      setMoneyBadge(h.totals?.pending_rows ?? 0)
    } catch {
      /* бейдж не важнее панели: молчим, `loaded` не трогаем */
    } finally {
      inflight = null
    }
  })()
  return inflight
}

/** Число уже известно из другого ответа (Сводка) — записать без запроса. */
export function setMoneyBadge(pendingRows: number): void {
  moneyBadge.pendingHours = pendingRows
  moneyBadge.loaded = true
}
