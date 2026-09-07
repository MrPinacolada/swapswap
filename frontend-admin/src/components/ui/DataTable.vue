<script setup lang="ts" generic="T extends object">
import { int, pct, rub } from '../../lib/format'
import type { Column } from './contracts'

/**
 * Таблица по описанию колонок. Рендерит РОВНО `columns.length` ячеек в каждой строке —
 * лечит расхождение 9 `<th>` / 8 `<td>` на странице денег, где колонка «fashn» жила только в
 * заголовке. Слоты: `cell-<key>` (одна колонка), `cell` (все колонки без своего слота),
 * `footer` (содержимое `<tfoot>`; `stickyFooter` прилепляет его к низу экрана на десктопе).
 * На телефоне — горизонтальная прокрутка внутри обёртки, страница не едет.
 */
const props = withDefaults(
  defineProps<{
    columns: Column[]
    rows: T[]
    rowKey?: keyof T | ((row: T, index: number) => string | number)
    stickyFooter?: boolean
    rowClass?: (row: T) => string | undefined
    /** Текст строки-заглушки, когда `rows` пуст. */
    empty?: string
    dense?: boolean
  }>(),
  { rowKey: undefined, stickyFooter: false, rowClass: undefined, empty: undefined, dense: false },
)

/** Интерфейсы (`AnalyticsAcquisitionRow` и т.п.) не имеют index-signature — читаем через
 *  приведение, а не требуем `Record<string, unknown>` от потребителя. */
function get(row: T, key: string): unknown {
  return (row as unknown as Record<string, unknown>)[key]
}

function keyOf(row: T, index: number): string | number {
  const rk = props.rowKey
  if (typeof rk === 'function') return rk(row, index)
  if (rk != null) {
    const v = get(row, String(rk))
    if (typeof v === 'string' || typeof v === 'number') return v
  }
  return index
}

function display(value: unknown, column: Column): string {
  if (value == null) return '—'
  if (typeof value === 'number') {
    if (column.format === 'rub') return rub(value)
    if (column.format === 'pct') return pct(value)
    if (column.format === 'int') return int(value)
    return String(value)
  }
  return String(value)
}

function cellClass(c: Column): Record<string, boolean> {
  return {
    right: c.align === 'right',
    center: c.align === 'center',
    nowrap: Boolean(c.nowrap) || c.align === 'right',
    num: c.align === 'right' || c.format != null,
  }
}
</script>

<template>
  <div class="dt-wrap" :class="{ sticky: stickyFooter, dense }">
    <table class="dt">
      <colgroup>
        <col v-for="c in columns" :key="c.key" :style="c.width ? { width: c.width } : undefined" />
      </colgroup>
      <thead>
        <tr>
          <th v-for="c in columns" :key="c.key" scope="col" :class="cellClass(c)">{{ c.label }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(row, i) in rows" :key="keyOf(row, i)" :class="rowClass?.(row)">
          <td v-for="c in columns" :key="c.key" :class="cellClass(c)">
            <slot :name="`cell-${c.key}`" :row="row" :value="get(row, c.key)" :index="i" :column="c">
              <slot name="cell" :row="row" :value="get(row, c.key)" :index="i" :column="c">
                {{ display(get(row, c.key), c) }}
              </slot>
            </slot>
          </td>
        </tr>
        <tr v-if="!rows.length && empty">
          <td :colspan="columns.length" class="dt-empty">{{ empty }}</td>
        </tr>
      </tbody>
      <tfoot v-if="$slots.footer">
        <slot name="footer" :columns="columns" />
      </tfoot>
    </table>
  </div>
</template>

<style scoped>
.dt-wrap {
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  max-width: 100%;
}
.dt {
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
}
.dt th,
.dt td {
  padding: 10px var(--s-3);
  border-bottom: 1px solid var(--line);
  text-align: left;
  vertical-align: top;
}
.dense .dt th,
.dense .dt td {
  padding: 6px 10px;
}
.dt th {
  font-size: var(--t-cap);
  font-weight: 600;
  color: var(--muted);
  white-space: nowrap;
}
.dt tbody tr:last-child td {
  border-bottom: 0;
}
.dt tbody tr:hover td {
  background: color-mix(in srgb, var(--surface-sunk) 45%, transparent);
}
.dt .right {
  text-align: right;
}
.dt .center {
  text-align: center;
}
.dt .nowrap {
  white-space: nowrap;
}
.dt .num {
  font-variant-numeric: tabular-nums;
}
.dt-empty {
  color: var(--muted);
  text-align: center;
  padding: var(--s-5) var(--s-3);
}
.dt tfoot :deep(td) {
  border-top: 2px solid var(--line);
  border-bottom: 0;
  padding: var(--s-3);
  font-weight: 700;
  background: var(--surface);
}
.dt-wrap.sticky {
  overflow: visible;
}
.dt-wrap.sticky tfoot :deep(td) {
  position: sticky;
  bottom: 0;
  z-index: 1;
  box-shadow: 0 -1px 0 var(--line);
}
@media (max-width: 720px) {
  .dt-wrap.sticky {
    overflow-x: auto;
  }
  .dt th,
  .dt td {
    white-space: nowrap;
  }
}
</style>
