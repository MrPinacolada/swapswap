<script setup lang="ts">
import { computed, ref } from 'vue'

import { setOverride, type FashionTrendItem, type FashionWeek, type TrendOverride } from '../../api/fashion'
import { fmtMsk } from '../../lib/autopost'
import {
  CLASS_META,
  OVERRIDE_OPTIONS,
  SIGNAL_COLUMNS,
  axisLabel,
  fmtIsoWeek,
  valueLabel,
} from '../../lib/fashion'
import { int, plural } from '../../lib/format'
import { toast } from '../../stores/toast'
import { EmptyState, Section } from '../ui'

/**
 * §17.6 п. 2: тренды недели. Классы и стрелки по источникам, без сырых частотностей
 * (license-гейт 17.8). Выключатель живёт между неделями; в `in_payload` он попадает со
 * следующей сборки, поэтому после правки подсказываем «Пересобрать тренды».
 */
const props = defineProps<{ week: FashionWeek | null; enabled: boolean; canEdit: boolean }>()

const CLASS_ORDER = { up: 0, flat: 1, down: 2 } as const

const rows = computed<FashionTrendItem[]>(() =>
  [...(props.week?.items ?? [])].sort(
    (a, b) => CLASS_ORDER[a.cls] - CLASS_ORDER[b.cls] || b.score - a.score || a.axis.localeCompare(b.axis),
  ),
)
const inPayloadCount = computed(() => rows.value.filter((r) => r.in_payload).length)
const payloadJson = computed(() => JSON.stringify(props.week?.payload ?? {}, null, 2))

const busyKey = ref<string | null>(null)
const overrideTouched = ref(false)

function rowKey(r: { axis: string; value: string }): string {
  return `${r.axis}:${r.value}`
}

async function changeOverride(r: FashionTrendItem, mode: TrendOverride): Promise<void> {
  if (r.override === mode || busyKey.value !== null) return
  const prev = r.override
  busyKey.value = rowKey(r)
  r.override = mode
  try {
    await setOverride(r.axis, r.value, mode)
    overrideTouched.value = true
    const what = `${axisLabel(r.axis)}: ${valueLabel(r.axis, r.value)}`
    toast.ok(mode === 'off' ? `«${what}» стилисту не даём` : mode === 'on' ? `«${what}» даём всегда` : `«${what}» снова по данным`)
  } catch (e) {
    r.override = prev
    toast.err(e)
  } finally {
    busyKey.value = null
  }
}

function fmtScore(v: number): string {
  if (!Number.isFinite(v)) return '—'
  const s = v.toFixed(2).replace('.', ',')
  return v > 0 ? `+${s}` : s.replace('-', '−')
}
</script>

<template>
  <EmptyState
    v-if="!week"
    text="Тренды ещё не собирались."
    :hint="
      enabled
        ? 'Новая неделя собирается с ночи на понедельник по Москве, недобранное догоняется каждый час. Пока трендов нет, стилист собирает образ как раньше.'
        : 'Сбор выключен. Пока трендов нет, стилист собирает образ как раньше.'
    "
  />
  <div v-else class="stack-lg">
    <Section
      title="Тренды недели"
      :meta="`${fmtIsoWeek(week.week)} · собраны ${fmtMsk(week.built_at)}`"
    >
      <p class="lede-sm">
        {{ plural(rows.length, 'значение', 'значения', 'значений') }}, в образ недели ушло
        {{ inPayloadCount }}.
        Стрелки по источникам: ↑ растёт, → держится, ↓ падает, прочерк значит, что данных нет.
      </p>
      <p v-if="overrideTouched" class="warn-line" role="status">
        Выключатели сработают при следующей сборке. Чтобы увидеть результат сейчас, пересоберите тренды.
      </p>
      <p v-if="!rows.length" class="muted">В этой сборке нет ни одного значения.</p>
      <table v-else class="table trends">
        <thead>
          <tr>
            <th>Ось</th>
            <th>Значение</th>
            <th>Класс</th>
            <th class="r" title="Итог по всем источникам">Итог</th>
            <th v-for="c in SIGNAL_COLUMNS" :key="c.key" class="c" :title="c.title">{{ c.label }}</th>
            <th class="r" title="Видимых товаров с этим значением">В каталоге</th>
            <th class="c" title="Значение ушло стилисту в этой сборке">В образе</th>
            <th>Брать</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="rowKey(r)" :class="{ off: r.override === 'off' }">
            <td class="muted">{{ axisLabel(r.axis) }}</td>
            <td class="val">{{ valueLabel(r.axis, r.value) }}</td>
            <td>
              <span class="cls" :class="CLASS_META[r.cls].cls">
                <span aria-hidden="true">{{ CLASS_META[r.cls].arrow }}</span>
                {{ CLASS_META[r.cls].label }}
              </span>
            </td>
            <td class="r num">{{ fmtScore(r.score) }}</td>
            <td v-for="c in SIGNAL_COLUMNS" :key="c.key" class="c">
              <span
                v-if="r.signals[c.key]"
                class="arrow"
                :class="CLASS_META[r.signals[c.key]!].cls"
                :title="`${c.title}: ${CLASS_META[r.signals[c.key]!].label}`"
                :aria-label="`${c.label}: ${CLASS_META[r.signals[c.key]!].label}`"
              >
                {{ CLASS_META[r.signals[c.key]!].arrow }}
              </span>
              <span v-else class="muted" :aria-label="`${c.label}: нет данных`">—</span>
            </td>
            <td class="r num" :class="{ warn: r.catalog_count === 0 }">{{ int(r.catalog_count) }}</td>
            <td class="c">
              <span v-if="r.in_payload" class="badge green">да</span>
              <span v-else class="muted">нет</span>
            </td>
            <td>
              <div
                v-if="canEdit"
                class="seg"
                role="group"
                :aria-label="`Брать «${valueLabel(r.axis, r.value)}»`"
              >
                <button
                  v-for="o in OVERRIDE_OPTIONS"
                  :key="String(o.mode)"
                  type="button"
                  :class="{ on: r.override === o.mode, [`m-${o.mode ?? 'auto'}`]: true }"
                  :aria-pressed="r.override === o.mode"
                  :disabled="busyKey !== null"
                  @click="changeOverride(r, o.mode)"
                >
                  {{ o.label }}
                </button>
              </div>
              <span v-else-if="r.override === 'off'" class="badge danger">не брать</span>
              <span v-else-if="r.override === 'on'" class="badge green">всегда</span>
              <span v-else class="muted">авто</span>
            </td>
          </tr>
        </tbody>
      </table>
      <template #explain>
        Итог: 55% Wordstat по России, 25% Европа, по 10% аудитория и новинки; если источника нет, его
        вес делится между остальными. В образ уходит до 6 растущих значений, у которых в каталоге
        есть вещи по погоде. «Не брать» и «Всегда» действуют, пока их не снимут.
      </template>
    </Section>

    <Section title="Уходит" meta="до 3 падающих значений, стилист их избегает">
      <p v-if="!week.out.length" class="muted">На этой неделе ничего заметно не падает.</p>
      <ul v-else class="chips">
        <li v-for="o in week.out" :key="rowKey(o)" class="chip down">
          <span aria-hidden="true">↓</span>
          {{ axisLabel(o.axis) }}: {{ valueLabel(o.axis, o.value) }}
        </li>
      </ul>
    </Section>

    <details class="card payload">
      <summary>Что ушло стилисту</summary>
      <p class="hint">Блок <code>trends</code> из payload этой недели, как есть.</p>
      <pre>{{ payloadJson }}</pre>
    </details>
  </div>
</template>

<style scoped>
.stack-lg {
  display: grid;
  gap: var(--s-4);
}
.lede-sm {
  font-size: var(--t-sm);
  color: var(--muted);
  max-width: 72ch;
  margin-bottom: var(--s-3);
}
.warn-line {
  font-size: var(--t-sm);
  color: var(--warn);
  font-weight: 600;
  margin-bottom: var(--s-3);
}
.trends {
  font-size: var(--t-sm);
}
.trends th,
.trends td {
  padding: var(--s-2) 10px;
  white-space: nowrap;
}
.trends .r {
  text-align: right;
}
.trends .c {
  text-align: center;
}
.trends tr.off td {
  opacity: 0.55;
}
.trends tr.off td:last-child {
  opacity: 1;
}
.val {
  font-weight: 600;
}
.cls {
  display: inline-flex;
  align-items: center;
  gap: var(--s-1);
  font-weight: 600;
}
.up {
  color: var(--ok);
}
.flat {
  color: var(--muted);
}
.down {
  color: var(--bad);
}
.arrow {
  font-weight: 700;
  font-size: var(--t-body);
}
td.warn {
  color: var(--warn);
  font-weight: 600;
}
.seg {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  background: var(--surface-sunk);
  border-radius: var(--r-sm);
}
.seg button {
  min-height: 28px;
  padding: 0 var(--s-2);
  border: none;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  font-size: var(--t-cap);
  font-weight: 600;
  transition: background-color var(--dur-1) var(--ease-out);
}
.seg button:disabled {
  cursor: progress;
}
.seg button.on {
  background: var(--surface);
  color: var(--ink);
  box-shadow: var(--shadow-card);
}
.seg button.on.m-off {
  color: var(--danger);
}
.seg button.on.m-on {
  color: var(--give-deep);
}
.chips {
  list-style: none;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: var(--s-2);
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: var(--s-1);
  padding: var(--s-1) 10px;
  border-radius: var(--r-pill);
  font-size: var(--t-sm);
  font-weight: 600;
}
.chip.down {
  background: var(--bad-tint);
  color: var(--bad);
}
.payload summary {
  cursor: pointer;
  font-weight: 700;
  font-size: var(--t-h2);
}
.payload[open] summary {
  margin-bottom: var(--s-2);
}
.payload pre {
  margin-top: var(--s-3);
  padding: var(--s-3);
  background: var(--surface-sunk);
  border-radius: var(--r-sm);
  font-size: var(--t-cap);
  line-height: 1.45;
  overflow: auto;
  max-height: 480px;
}
@media (max-width: 720px) {
  .seg button {
    min-height: 40px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .seg button {
    transition: none;
  }
}
</style>
