// Типы контрактов дизайн-слоя админки (06-tech-plan §4.1, редизайн 2026-09-07).
// Здесь только то, что нужно потребителям компонентов; API-типы живут в src/types.ts.

/** Семантический тон цифры/бейджа. `na` — «нет данных», приглушённый. */
export type Tone = 'ok' | 'warn' | 'bad' | 'na'

export interface SubNavItem {
  key: string
  label: string
  /** Есть `to` — пункт ведёт по роуту (активен при точном совпадении пути);
   *  нет — переключает `modelValue` на `key`. */
  to?: string
  /** Счётчик справа от подписи (UX §4.1: «Часы · 3»). */
  badge?: number | string
}

export type NumberFormat = 'int' | 'rub' | 'pct'

export interface Column {
  key: string
  label: string
  align?: 'left' | 'right' | 'center'
  width?: string
  /** Как печатать число в ячейке по умолчанию (без слота). `null` всегда «—». */
  format?: NumberFormat
  /** Не переносить текст ячейки. Для `align: 'right'` включено само. */
  nowrap?: boolean
}

export interface MonthGridRow {
  key: string
  title: string
  values: (number | null)[]
  /** Подстрока под заголовком строки (единица, ставка). */
  sub?: string
}

export interface MonthGridTotals {
  title?: string
  values: (number | null)[]
}

/** Один независимо загружаемый блок страницы — см. useBlock(). */
export interface Block<T> {
  data: T | null
  error: string | null
  loading: boolean
  load(): Promise<void>
}
