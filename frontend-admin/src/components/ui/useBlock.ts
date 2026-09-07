import { shallowReactive } from 'vue'

import type { Block } from './contracts'

/**
 * Блок страницы, который грузится сам по себе. Раньше дашборд собирал пять эндпоинтов одним
 * `Promise.all`, и падение любого гасило страницу целиком («Не удалось загрузить аналитику»),
 * хотя четыре ответа из пяти уже лежали в памяти. Теперь у каждого блока своя тройка
 * `data / error / loading`, а ошибка одного — карточка с «Повторить» ровно на его месте.
 *
 * `load()` никогда не бросает: ошибка складывается в `error`. Предыдущие данные при повторной
 * загрузке НЕ сбрасываются — AsyncBlock держит их полупрозрачными, без прыжка вёрстки.
 *
 * Гонка (15 H2): два быстрых переключения месяца → ответ за август мог прийти ПОСЛЕ ответа за
 * сентябрь и перетереть его. Каждый `load()` получает порядковый номер; резолв с устаревшим
 * номером игнорируется целиком (ни data, ни error, ни loading), побеждает последний запрос.
 */
export function useBlock<T>(loader: () => Promise<T>): Block<T> {
  let seq = 0
  const state = shallowReactive<Block<T>>({
    data: null,
    error: null,
    loading: false,
    async load() {
      const mine = ++seq
      state.loading = true
      try {
        const data = await loader()
        if (mine !== seq) return
        state.data = data
        state.error = null
      } catch (e) {
        if (mine !== seq) return
        state.error = e instanceof Error ? e.message : String(e)
      } finally {
        if (mine === seq) state.loading = false
      }
    },
  })
  return state
}

/** Запустить блоки параллельно и дождаться всех — удачных и упавших. */
export function loadAll(...blocks: Block<unknown>[]): Promise<void> {
  return Promise.allSettled(blocks.map((b) => b.load())).then(() => undefined)
}
