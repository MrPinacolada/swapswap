<script setup lang="ts">
import { computed, ref } from 'vue'

import { fmtDay, fmtMonth, int, pct, rub } from '../../lib/format'
import { NBSP } from '../../lib/money'
import type { MonthGridRow, MonthGridTotals, NumberFormat } from './contracts'

/**
 * Сетка «строка × месяц» (UX-гейт 04 §2). Три разных пустоты — три разных вида:
 *  - реальный ноль → «0»;
 *  - месяц раньше, чем включили счётчик (`noDataBefore[key]`) → «нет данных до сентября ’26»
 *    (если бэк отдал `YYYY-MM`) или «нет данных с 08.09.2026» (если пришла полная дата),
 *    курсивом, по каждой строке отдельно; на десктопе такие клетки схлопнуты в одну.
 *    День НЕ выдумываем (15 H3): «с 01.09» при счётчике, включённом 8-го, врал бы на неделю;
 *  - `null` без правила → «—».
 * Десктоп — таблица с липкой первой колонкой и (если есть `totals`) липким подвалом.
 * Телефон (≤720) — лента чипов-месяцев и карточки по строкам за выбранный месяц, итог —
 * отдельной выделенной карточкой НАД списком. Текущий месяц помечен «идёт»: цифры неполные.
 */
const props = withDefaults(
  defineProps<{
    months: string[]
    rows: MonthGridRow[]
    format: NumberFormat
    currentMonth?: string
    /** По ключу строки: `YYYY-MM` (месяц, с которого есть данные) или `YYYY-MM-DD`. */
    noDataBefore?: Record<string, string>
    /** По ключу строки: `YYYY-MM-DD`, до которой числа — оценка по косвенным строкам. Такие
     *  клетки получают «≈» перед числом; месяц, в который дата попадает не 1-м числом, —
     *  смешанный, тоже помечается. */
    estimateBefore?: Record<string, string>
    totals?: MonthGridTotals
    /** Выбранный месяц для мобильного вида (v-model). Без него — последний завершённый. */
    modelValue?: string
  }>(),
  {
    currentMonth: undefined,
    noDataBefore: undefined,
    estimateBefore: undefined,
    totals: undefined,
    modelValue: undefined,
  },
)
const emit = defineEmits<{ 'update:modelValue': [month: string] }>()

const internal = ref<string | null>(null)
const selected = computed(() => {
  if (props.modelValue) return props.modelValue
  if (internal.value && props.months.includes(internal.value)) return internal.value
  const done = props.months.filter((m) => m !== props.currentMonth)
  return done[done.length - 1] ?? props.months[props.months.length - 1] ?? ''
})
function select(m: string): void {
  internal.value = m
  emit('update:modelValue', m)
}

function fmt(v: number): string {
  if (props.format === 'rub') return rub(v)
  if (props.format === 'pct') return pct(v)
  return int(v)
}

type Cell = { kind: 'value' | 'dash' | 'nodata'; text: string; span: number; estimate?: boolean }

function noDataAt(rowKey: string, month: string, value: number | null): boolean {
  const since = props.noDataBefore?.[rowKey]
  return value == null && since != null && month < since.slice(0, 7)
}

/** Месяц целиком до `estimateBefore` — оценка; месяц, в который дата попадает не 1-м числом, —
 *  смешанный (часть оценкой, часть учётом), помечаем тоже: без «≈» число читалось бы как счёт. */
function estimateAt(rowKey: string, month: string): boolean {
  const until = props.estimateBefore?.[rowKey]
  if (!until) return false
  const untilMonth = until.slice(0, 7)
  return month < untilMonth || (month === untilMonth && until.slice(8, 10) !== '01')
}

function valueCell(rowKey: string, month: string, v: number): Cell {
  const estimate = estimateAt(rowKey, month)
  return { kind: 'value', text: estimate ? `≈${NBSP}${fmt(v)}` : fmt(v), span: 1, estimate }
}

/** «нет данных до сентября ’26» для `YYYY-MM`, «нет данных с 08.09.2026» для полной даты. */
function noDataText(rowKey: string): string {
  const since = props.noDataBefore?.[rowKey] ?? ''
  return since.length > 7 ? `нет данных с ${fmtDay(since)}` : `нет данных до ${fmtMonth(since, 'gen')}`
}

/** Клетки строки для таблицы: соседние «нет данных» схлопнуты в одну с colspan. */
function cells(row: MonthGridRow): Cell[] {
  const out: Cell[] = []
  props.months.forEach((m, i) => {
    const v = row.values[i] ?? null
    if (noDataAt(row.key, m, v)) {
      const last = out[out.length - 1]
      if (last && last.kind === 'nodata') last.span += 1
      else out.push({ kind: 'nodata', text: noDataText(row.key), span: 1 })
    } else if (v == null) out.push({ kind: 'dash', text: '—', span: 1 })
    else out.push(valueCell(row.key, m, v))
  })
  return out
}

function mobileCell(row: MonthGridRow): Cell {
  const i = props.months.indexOf(selected.value)
  const v = i >= 0 ? (row.values[i] ?? null) : null
  if (noDataAt(row.key, selected.value, v)) return { kind: 'nodata', text: noDataText(row.key), span: 1 }
  if (v == null) return { kind: 'dash', text: '—', span: 1 }
  return valueCell(row.key, selected.value, v)
}

const ESTIMATE_TITLE = 'оценка по косвенным данным, не счёт вызовов'

/** Подвал десктопной таблицы: по одной клетке на месяц, независимо от длины `totals.values`. */
const totalsCells = computed<(number | null)[]>(() =>
  props.months.map((_, j) => props.totals?.values[j] ?? null),
)

const totalsMobile = computed(() => {
  if (!props.totals) return null
  const i = props.months.indexOf(selected.value)
  const v = i >= 0 ? (props.totals.values[i] ?? null) : null
  return v == null ? '—' : fmt(v)
})
const selectedIsCurrent = computed(() => selected.value === props.currentMonth)
</script>

<template>
  <div class="mg">
    <!-- десктоп: таблица -->
    <div class="mg-desktop">
      <table class="mg-table">
        <thead>
          <tr>
            <th scope="col" class="mg-first"></th>
            <th v-for="m in months" :key="m" scope="col" class="mg-month" :class="{ current: m === currentMonth }">
              {{ fmtMonth(m) }}
              <span v-if="m === currentMonth" class="mg-live" title="месяц ещё идёт: цифры неполные">идёт</span>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.key">
            <th scope="row" class="mg-first">
              <span class="mg-title">{{ row.title }}</span>
              <span v-if="row.sub" class="mg-sub">{{ row.sub }}</span>
            </th>
            <template v-for="(c, i) in cells(row)" :key="i">
              <td v-if="c.kind === 'nodata'" class="mg-cell nodata" :colspan="c.span">{{ c.text }}</td>
              <td
                v-else
                class="mg-cell"
                :class="{ dash: c.kind === 'dash', estimate: c.estimate }"
                :title="c.estimate ? ESTIMATE_TITLE : undefined"
              >
                {{ c.text }}
              </td>
            </template>
          </tr>
        </tbody>
        <tfoot v-if="totals">
          <tr>
            <th scope="row" class="mg-first">{{ totals.title ?? 'Итого' }}</th>
            <td v-for="(v, i) in totalsCells" :key="i" class="mg-cell" :class="{ dash: v == null }">
              {{ v == null ? '—' : fmt(v) }}
            </td>
          </tr>
        </tfoot>
      </table>
    </div>

    <!-- телефон: чипы месяцев + карточки строк за выбранный месяц. Чипы — переключатели
         (aria-pressed), а не вкладки: панели с содержимым у них нет (15 L6). -->
    <div class="mg-mobile">
      <div class="mg-chips" role="group" aria-label="Месяц">
        <button
          v-for="m in months"
          :key="m"
          type="button"
          class="mg-chip"
          :class="{ active: m === selected }"
          :aria-pressed="m === selected"
          @click="select(m)"
        >
          {{ fmtMonth(m) }}<template v-if="m === currentMonth"> · идёт</template>
        </button>
      </div>
      <p v-if="selectedIsCurrent" class="mg-note">
        {{ fmtMonth(selected, 'full').split(' ')[0] }} ещё идёт: цифры неполные.
      </p>
      <div v-if="totals" class="mg-card total">
        <span class="mg-card__title">{{ totals.title ?? 'Итого' }}</span>
        <span class="mg-card__value" :class="{ dash: totalsMobile === '—' }">{{ totalsMobile }}</span>
      </div>
      <ul class="mg-list">
        <li v-for="row in rows" :key="row.key" class="mg-card">
          <span class="mg-card__title">
            {{ row.title }}
            <span v-if="row.sub" class="mg-sub">{{ row.sub }}</span>
          </span>
          <span
            class="mg-card__value"
            :class="{
              dash: mobileCell(row).kind === 'dash',
              nodata: mobileCell(row).kind === 'nodata',
              estimate: mobileCell(row).estimate,
            }"
            :title="mobileCell(row).estimate ? ESTIMATE_TITLE : undefined"
          >
            {{ mobileCell(row).text }}
          </span>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.mg-desktop {
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  max-width: 100%;
}
.mg-mobile {
  display: none;
}
.mg-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  /* 14px как у DataTable: плотный числовой регистр, между --t-sm и --t-body сознательно. */
  font-size: 14px;
}
.mg-table th,
.mg-table td {
  padding: 10px var(--s-3);
  border-bottom: 1px solid var(--line);
  vertical-align: middle;
}
.mg-table thead th {
  font-size: var(--t-cap);
  font-weight: 600;
  color: var(--muted);
  text-align: right;
  white-space: nowrap;
}
.mg-first {
  position: sticky;
  left: 0;
  z-index: 1;
  background: var(--surface);
  text-align: left;
  font-weight: 600;
  min-width: 180px;
  box-shadow: 1px 0 0 var(--line);
}
.mg-title {
  display: block;
}
.mg-sub {
  display: block;
  font-size: var(--t-cap);
  font-weight: 400;
  color: var(--muted);
}
.mg-cell {
  text-align: right;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.mg-cell.dash {
  color: var(--muted);
}
/* Оценка: число остаётся числом, «≈» перед ним — единственная метка; курсив, чтобы в ряду
   учтённых значений оценочное отличалось и без чтения. */
.mg-cell.estimate,
.mg-card__value.estimate {
  font-style: italic;
  cursor: help;
}
.mg-cell.nodata {
  text-align: center;
  font-style: italic;
  font-size: var(--t-cap);
  color: var(--muted);
  background: color-mix(in srgb, var(--surface-sunk) 40%, transparent);
}
.mg-month.current {
  color: var(--ink);
}
.mg-live {
  display: inline-block;
  margin-left: var(--s-1);
  padding: 1px 6px;
  border-radius: var(--r-pill);
  background: var(--warn-tint);
  color: var(--warn);
  font-size: var(--t-cap);
  font-weight: 700;
  letter-spacing: 0.02em;
  vertical-align: middle;
}
.mg-table tbody tr:last-child td,
.mg-table tbody tr:last-child th {
  border-bottom: 0;
}
.mg-table tfoot th,
.mg-table tfoot td {
  position: sticky;
  bottom: 0;
  border-top: 2px solid var(--line);
  border-bottom: 0;
  background: var(--surface);
  font-weight: 700;
}
.mg-table tfoot th {
  z-index: 2;
}

/* — телефон — */
.mg-chips {
  display: flex;
  gap: var(--s-2);
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  padding-bottom: var(--s-1);
  margin-bottom: var(--s-2);
  scrollbar-width: none;
}
.mg-chips::-webkit-scrollbar {
  display: none;
}
.mg-chip {
  flex: none;
  min-height: 34px;
  padding: 0 var(--s-3);
  border: 1px solid var(--line);
  border-radius: var(--r-pill);
  background: var(--surface);
  color: var(--muted);
  font-size: var(--t-sm);
  font-weight: 600;
  white-space: nowrap;
}
.mg-chip.active {
  background: var(--ink);
  border-color: var(--ink);
  color: var(--on-deep);
}
.mg-note {
  margin: 0 0 var(--s-2);
  font-size: var(--t-cap);
  color: var(--warn);
}
.mg-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: var(--s-2);
}
.mg-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--s-3);
  padding: var(--s-3) var(--s-4);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  background: var(--surface);
}
.mg-card.total {
  margin-bottom: var(--s-2);
  background: var(--surface-sunk);
  border-color: transparent;
  font-weight: 700;
}
.mg-card__title {
  font-size: var(--t-sm);
  font-weight: 600;
  min-width: 0;
}
.mg-card__value {
  font-size: var(--t-h2);
  font-weight: 700;
  white-space: nowrap;
}
.mg-card.total .mg-card__value {
  font-size: var(--t-h1);
}
.mg-card__value.dash {
  color: var(--muted);
}
.mg-card__value.nodata {
  font-size: var(--t-cap);
  font-weight: 400;
  font-style: italic;
  color: var(--muted);
  white-space: normal;
  text-align: right;
}
@media (max-width: 720px) {
  .mg-desktop {
    display: none;
  }
  .mg-mobile {
    display: block;
  }
  /* Тач-таргет (15 H5): чипы 34px → 44px на телефоне. */
  .mg-chip {
    min-height: 44px;
    padding: 0 var(--s-4);
  }
}
</style>
