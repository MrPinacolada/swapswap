/**
 * Общий стек открытых модалок.
 *
 * Появился, когда на лендинге их стало две и они наложились друг на друга (гейты 2026-07-31):
 * из формы заявки открывается юр-читалка, и без общего стека получалось три поломки разом.
 *  1. Esc закрывал ОБЕ: обработчики висят на window в capture-фазе, а `stopPropagation` не
 *     глушит соседний слушатель на том же таргете. Человек читал политику, жал Esc и терял
 *     заполненную форму.
 *  2. Замок скролла общий (`body.style.overflow`) и не реентрантный: та модалка, что
 *     закрывалась первой, снимала замок под всё ещё открытой второй, и фон начинал ехать.
 *  3. Порядок отрисовки решался DOM-порядком, а не намерением (см. --z-modal-top в tokens.css).
 *
 * Стек, а не флаг: «верхняя» — это последняя открытая, а закрываться они могут в любом порядке.
 */
const stack: string[] = []

/** Открыть: встать наверх стека и (если это первая модалка) запереть скролл страницы. */
export function pushModal(id: string): void {
  if (!stack.includes(id)) stack.push(id)
  if (stack.length === 1) document.body.style.overflow = 'hidden'
}

/** Закрыть: уйти из стека и снять замок ТОЛЬКО когда закрылась последняя. */
export function popModal(id: string): void {
  const i = stack.indexOf(id)
  if (i !== -1) stack.splice(i, 1)
  if (stack.length === 0) document.body.style.overflow = ''
}

/** Верхняя ли эта модалка. Esc и клик по подложке обрабатывает только она. */
export function isTopModal(id: string): boolean {
  return stack.length > 0 && stack[stack.length - 1] === id
}
