<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import { getPaybackFacts } from '../api/analytics'
import {
  ANALYTICS_SUBNAV,
  AsyncBlock,
  DataTable,
  PageHeader,
  Section,
  StatCard,
  SubNav,
  useBlock,
} from '../components/ui'
import type { Column } from '../components/ui'
import { int, pct, plural, rub } from '../lib/format'
import {
  clearInputs,
  computePayback,
  defaultsFromFacts,
  loadInputs,
  PERIODS,
  periodLabel,
  saveInputs,
  type PaybackInputs,
} from '../lib/payback'
import type { PaybackPack } from '../types'

/**
 * Окупаемость (owner 2026-10-02): сценарий, а не отчёт. Люди пока почти не платят, поэтому факта
 * окупаемости нет — есть допущения. Платных линий три: примерки, образы (свои пакеты и свой
 * кошелёк) и магазины (комиссия сети). Период выбирается: факт берётся за то же окно, и весь
 * расчёт идёт за него. Правки живут в браузере отдельно для каждого периода, «Вернуть к факту»
 * сбрасывает их.
 */
const PERIOD_KEY = 'payback:days'
const days = ref<number>(Number(localStorage.getItem(PERIOD_KEY)) || 30)
const facts = useBlock(() => getPaybackFacts(days.value))
const inputs = ref<PaybackInputs | null>(null)

async function load(): Promise<void> {
  inputs.value = null
  await facts.load()
  if (facts.data) inputs.value = { ...defaultsFromFacts(facts.data), ...(loadInputs(days.value) ?? {}) }
}
onMounted(load)
watch(days, (d) => {
  localStorage.setItem(PERIOD_KEY, String(d))
  void load()
})
watch(
  inputs,
  (v) => {
    if (v) saveInputs(days.value, v)
  },
  { deep: true },
)
function reset(): void {
  clearInputs(days.value)
  if (facts.data) inputs.value = defaultsFromFacts(facts.data)
}

const packs = computed(() => ({
  tryon: facts.data?.tryon_packs ?? [],
  look: facts.data?.look_packs ?? [],
}))
const res = computed(() => (inputs.value ? computePayback(inputs.value, packs.value, days.value) : null))
const per = computed(() => periodLabel(days.value))

// M-3 (приёмка шага 3а): решения в лентах пишутся с 25.09 (журнал колоды) и хранятся 90 дней.
// Окно, которое выходит за эти границы, теряет людей, которые только свайпали: активные занижены.
const SWIPES_SINCE = '2026-09-25'
const SWIPES_KEEP_DAYS = 90
/** Первый день окна по Москве (D−(days−1)), как считает бэк: окно включает сегодня. */
function windowStartMsk(d: number): string {
  const msk = new Date(Date.now() + 3 * 3600_000)
  msk.setUTCDate(msk.getUTCDate() - (d - 1))
  return msk.toISOString().slice(0, 10)
}
const activeUndercounted = computed(
  () => days.value > SWIPES_KEEP_DAYS || windowStartMsk(days.value) < SWIPES_SINCE,
)

type NumKey = Exclude<keyof PaybackInputs, 'tryPack' | 'lookPack'>
interface Field {
  key: NumKey
  label: string
  unit: string
  step: number
  fact?: () => string | null
}
interface Group {
  title: string
  /** Выбор типичного пакета — у примерок и образов. */
  pack?: { key: 'tryPack' | 'lookPack'; list: () => PaybackPack[]; one: string; few: string; many: string }
  fields: Field[]
  /** Справочные строки под полями: в расчёт не идут. */
  notes?: () => string[]
}

const f = computed(() => facts.data)
const GROUPS = computed<Group[]>(() => [
  {
    title: 'Аудитория',
    // Шаг 3а (решение владельца 12.10): считаем от активных по действиям. «Открывали приложение»
    // раньше стояло здесь под именем «активных» (`mau`); теперь это отдельная строка рядом.
    fields: [
      {
        key: 'active',
        label: `Активных ${per.value}`,
        unit: 'чел',
        step: 10,
        fact: () => (f.value ? `факт: ${int(f.value.active_users)} сделали хотя бы одно действие` : null),
      },
    ],
    notes: () => {
      if (!f.value) return []
      const out = [
        `Открывали приложение ${per.value}: ${int(f.value.app_openers)}. Это не активные: открыть приложение не действие, в расчёт не идёт.`,
      ]
      if (activeUndercounted.value)
        out.push(
          'Активные за это окно занижены: свайпы в лентах хранятся 90 дней и пишутся с 25.09. Кто в начале окна только свайпал, в счёт не попал.',
        )
      return out
    },
  },
  {
    title: 'Касса — общая у примерок и образов',
    fields: [
      { key: 'feePct', label: 'Комиссия кассы', unit: '%', step: 0.1 },
      { key: 'taxPct', label: 'Налог с оплат физлиц', unit: '%', step: 1 },
    ],
  },
  {
    title: 'Примерки',
    pack: { key: 'tryPack', list: () => packs.value.tryon, one: 'примерка', few: 'примерки', many: 'примерок' },
    fields: [
      {
        key: 'tryBuyPct',
        label: 'Купят пакет',
        unit: '% активных',
        step: 0.5,
        fact: () =>
          f.value
            ? `факт: ${plural(f.value.tryon_payers, 'покупатель', 'покупателя', 'покупателей')} на ${rub(f.value.tryon_payments_rub)}`
            : null,
      },
      { key: 'tryBuysPerBuyer', label: 'Покупок на покупателя', unit: per.value, step: 0.5 },
      { key: 'tryUsePct', label: 'Тратят из купленного', unit: '%', step: 5 },
    ],
  },
  {
    title: 'Образы',
    pack: { key: 'lookPack', list: () => packs.value.look, one: 'образ', few: 'образа', many: 'образов' },
    fields: [
      {
        key: 'lookBuyPct',
        label: 'Купят пакет',
        unit: '% активных',
        step: 0.5,
        fact: () =>
          f.value
            ? `факт: ${plural(f.value.look_payers, 'покупатель', 'покупателя', 'покупателей')} на ${rub(f.value.look_payments_rub)}`
            : null,
      },
      { key: 'lookBuysPerBuyer', label: 'Покупок на покупателя', unit: per.value, step: 0.5 },
      { key: 'lookUsePct', label: 'Тратят из купленного', unit: '%', step: 5 },
      {
        key: 'lookCalls',
        label: 'Вызовов fashn на образ',
        unit: 'шт',
        step: 0.5,
        fact: () =>
          f.value && f.value.looks_rendered > 0
            ? `факт: ${int(f.value.look_fashn_calls)} вызовов на ${plural(f.value.looks_rendered, 'образ', 'образа', 'образов')} (оценка)`
            : 'шаг на каждую вещь в образе',
      },
    ],
  },
  {
    title: 'Магазины',
    fields: [
      {
        key: 'clicksPerUser',
        label: 'Переходов в магазин на активного',
        unit: per.value,
        step: 0.5,
        fact: () =>
          f.value
            ? `факт: ${int(f.value.shop_out_clicks)} переходов, ${int(f.value.shop_click_sessions)} сессий`
            : null,
      },
      { key: 'crPct', label: 'Переход → заказ', unit: '%', step: 0.5 },
      {
        key: 'order',
        label: 'Средний чек заказа',
        unit: '₽',
        step: 100,
        fact: () =>
          f.value?.shop_price_median_rub != null
            ? `медиана цены товара ${rub(f.value.shop_price_median_rub)}`
            : null,
      },
      { key: 'commissionPct', label: 'Комиссия с заказа', unit: '%', step: 0.5 },
      { key: 'approvePct', label: 'Заказов подтвердят', unit: '%', step: 5 },
      { key: 'cpc', label: 'Оплата за переход', unit: '₽', step: 0.5 },
      { key: 'shopTaxPct', label: 'Налог с выплат сети', unit: '%', step: 1 },
    ],
  },
  {
    title: 'Расходы',
    fields: [
      {
        key: 'infraMonthly',
        label: 'Постоянные в месяц (сервер, VDS)',
        unit: '₽',
        step: 100,
        fact: () => (f.value ? `из «Денег»: ${rub(f.value.infra_monthly_rub)}, на период пересчитаются` : null),
      },
      {
        key: 'ads',
        label: `Реклама ${per.value}`,
        unit: '₽',
        step: 500,
        fact: () => (f.value ? `факт: ${rub(f.value.ads_spend_rub)}` : null),
      },
      {
        key: 'varPerUser',
        label: `Переменные на активного ${per.value}`,
        unit: '₽',
        step: 0.5,
        fact: () =>
          f.value ? `факт: ${rub(f.value.variable_spend_rub)} — коды, модерация, примерки, образы` : null,
      },
      { key: 'fashnCall', label: 'Вызов fashn', unit: '₽', step: 0.5 },
    ],
  },
])

const SCALE = [1, 2, 5, 10, 20]
const scaleRows = computed(() => {
  const i = inputs.value
  if (!i) return []
  return SCALE.map((k) => {
    const active = Math.round(i.active * k)
    const r = computePayback({ ...i, active }, packs.value, days.value)
    return { k, active, income: r.income, costs: r.costs.total, profit: r.profit }
  })
})
const SCALE_COLS: Column[] = [
  { key: 'active', label: 'Активных', align: 'right' },
  { key: 'income', label: 'Доход', align: 'right', format: 'rub' },
  { key: 'costs', label: 'Расходы', align: 'right', format: 'rub' },
  { key: 'profit', label: 'Итог', align: 'right' },
]

function people(v: number): string {
  return plural(Math.round(v), 'человек', 'человека', 'человек')
}
</script>

<template>
  <PageHeader title="Окупаемость" subtitle="Сценарий: подставь допущения — увидишь, сколько людей и действий нужно, чтобы выйти в ноль.">
    <template #actions><SubNav :items="ANALYTICS_SUBNAV" /></template>
  </PageHeader>

  <div class="page-body">
    <p class="lede">
      Это прикидка, а не отчёт: люди пока почти не платят, и окупаемость считается из допущений.
      Поля заполнены фактом за выбранный период там, где он есть, остальное — стартовые значения,
      которые стоит поправить под договор с сетью и свои ожидания.
    </p>

    <div class="periodbar" role="radiogroup" aria-label="Период расчёта">
      <span class="periodbar__label">Считать</span>
      <button
        v-for="p in PERIODS"
        :key="p.days"
        type="button"
        class="chip"
        role="radio"
        :aria-checked="days === p.days"
        :class="{ on: days === p.days }"
        @click="days = p.days"
      >
        за {{ p.label }}
      </button>
    </div>

    <AsyncBlock :block="facts" skeleton="kpi">
      <div v-if="inputs && res && facts.data" class="layout">
        <Section title="Допущения" :meta="per">
          <template #actions>
            <button type="button" class="btn ghost small" @click="reset">Вернуть к факту</button>
          </template>
          <div class="groups">
            <fieldset v-for="g in GROUPS" :key="g.title" class="group">
              <legend>{{ g.title }}</legend>
              <label v-if="g.pack" class="fld">
                <span class="fld__label">Типичный пакет</span>
                <select v-model="inputs[g.pack.key]">
                  <option v-for="p in g.pack.list()" :key="p.key" :value="p.key">
                    {{ plural(p.credits, g.pack.one, g.pack.few, g.pack.many) }} — {{ rub(p.price_rub) }}
                  </option>
                </select>
              </label>
              <label v-for="fd in g.fields" :key="fd.key" class="fld">
                <span class="fld__label">{{ fd.label }}</span>
                <span class="fld__row">
                  <input v-model.number="inputs[fd.key]" type="number" min="0" :step="fd.step" inputmode="decimal" />
                  <span class="fld__unit">{{ fd.unit }}</span>
                </span>
                <span v-if="fd.fact?.()" class="fld__fact">{{ fd.fact?.() }}</span>
              </label>
              <p v-for="n in g.notes?.() ?? []" :key="n" class="fld__fact">{{ n }}</p>
            </fieldset>
          </div>
        </Section>

        <div class="results">
          <div class="kpi-row">
            <StatCard
              hero
              :label="`Итог ${per}`"
              :value="rub(res.profit)"
              :tone="res.profit >= 0 ? 'ok' : 'bad'"
              :sub="res.profit >= 0 ? 'в плюсе' : 'в минусе'"
            />
            <StatCard
              label="Доход"
              :value="rub(res.income)"
              :sub="`примерки ${rub(res.try.net)} · образы ${rub(res.look.net)} · магазины ${rub(res.shop.net)}`"
            />
            <StatCard
              label="Расходы"
              :value="rub(res.costs.total)"
              :sub="`постоянные ${rub(res.costs.infra)} · реклама ${rub(inputs.ads)} · на людей ${rub(res.costs.variable)}`"
            />
          </div>

          <Section
            title="Что нужно, чтобы выйти в ноль"
            :meta="per"
            explain="Каждая строка держит остальное как есть: «только магазином» — при тех же примерках и образах, «только примерками» — при тех же образах и магазине. Суммы чистыми: после кассы, налога и себестоимости fashn."
          >
            <ul class="needs">
              <li>
                <b>Аудитория.</b>
                <template v-if="res.breakEvenActive != null">
                  При тех же долях нужно {{ people(res.breakEvenActive) }} активных {{ per }}
                  <span class="muted">(сейчас {{ int(inputs.active) }})</span>.
                </template>
                <template v-else>
                  Доход с человека не покрывает его переменные расходы: рост аудитории сам по себе
                  в ноль не выведет — нужны доли выше.
                </template>
              </li>
              <li>
                <b>Только магазином.</b>
                <template v-if="res.needOrders === 0">Уже покрыто.</template>
                <template v-else-if="Number.isFinite(res.needOrders)">
                  {{ plural(res.needOrders, 'заказ', 'заказа', 'заказов') }} {{ per }} — это
                  {{ pct(res.needBuyersShopPct) }} активных покупают по разу<template v-if="res.needClicks != null">,
                  или {{ int(res.needClicks) }} переходов при конверсии {{ pct(inputs.crPct) }}</template>.
                </template>
                <template v-else>Комиссия с заказа нулевая — магазином не закрыть.</template>
              </li>
              <li>
                <b>Только примерками.</b>
                <template v-if="res.needTryBuyers === 0">Уже покрыто.</template>
                <template v-else-if="res.needTryBuyers != null">
                  {{ people(res.needTryBuyers) }} купят пакет {{ per }} —
                  {{ res.needTryPct != null ? pct(res.needTryPct) : '—' }} активных.
                </template>
                <template v-else>Пакет при этих допущениях не приносит денег.</template>
              </li>
              <li>
                <b>Только образами.</b>
                <template v-if="res.needLookBuyers === 0">Уже покрыто.</template>
                <template v-else-if="res.needLookBuyers != null">
                  {{ people(res.needLookBuyers) }} купят пакет {{ per }} —
                  {{ res.needLookPct != null ? pct(res.needLookPct) : '—' }} активных.
                </template>
                <template v-else>Пакет при этих допущениях не приносит денег.</template>
              </li>
              <li class="muted">
                Чистыми: один заказ в магазине — {{ rub(res.shop.netPerOrder) }}, покупатель
                примерок — {{ rub(res.try.netPerBuyer) }}, покупатель образов —
                {{ rub(res.look.netPerBuyer) }}; один активный стоит {{ rub(inputs.varPerUser) }}.
              </li>
            </ul>
          </Section>

          <Section title="Если активных станет больше" meta="те же доли, постоянные не растут">
            <DataTable :columns="SCALE_COLS" :rows="scaleRows" row-key="k">
              <template #cell-active="{ row }">
                {{ int(row.active) }} <span class="muted">×{{ row.k }}</span>
              </template>
              <template #cell-profit="{ row }">
                <strong :class="row.profit >= 0 ? 'good' : 'bad'">{{ rub(row.profit) }}</strong>
              </template>
            </DataTable>
          </Section>

          <p class="factline muted">
            Факт за {{ facts.data.days }} дней: {{ int(facts.data.active_users) }} активных (сделали
            хотя бы одно действие), {{ int(facts.data.new_users) }} новых,
            {{ int(facts.data.shop_out_clicks) }} переходов в магазин, {{ int(facts.data.tryons) }}
            примерок, {{ plural(facts.data.looks_rendered, 'образ', 'образа', 'образов') }}, оплат на
            {{ rub(facts.data.tryon_payments_rub + facts.data.look_payments_rub) }}. Отдельно:
            {{ int(facts.data.app_openers) }} открывали приложение, это не активные.
          </p>
        </div>
      </div>
    </AsyncBlock>
  </div>
</template>

<style scoped>
.periodbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--s-2);
}
.periodbar__label {
  font-size: var(--t-sm);
  font-weight: 600;
  color: var(--muted);
  margin-right: var(--s-1);
}
.chip {
  min-height: 32px;
  padding: 4px 12px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface);
  color: var(--ink);
  font: inherit;
  font-size: var(--t-sm);
  cursor: pointer;
}
.chip:hover {
  border-color: var(--muted);
}
.chip.on {
  background: var(--ink);
  border-color: var(--ink);
  color: var(--surface);
}
.chip:focus-visible {
  outline: 2px solid var(--ink);
  outline-offset: 2px;
}
.layout {
  display: grid;
  grid-template-columns: minmax(300px, 380px) minmax(0, 1fr);
  gap: var(--s-4);
  align-items: start;
}
@media (max-width: 960px) {
  .layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
.results {
  display: grid;
  gap: var(--s-4);
  min-width: 0;
}
.kpi-row {
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
}
.groups {
  display: grid;
  gap: var(--s-4);
}
.group {
  display: grid;
  gap: var(--s-3);
  margin: 0;
  padding: 0;
  border: 0;
}
.group legend {
  padding: 0;
  margin-bottom: var(--s-2);
  font-size: var(--t-sm);
  font-weight: 700;
  color: var(--ink);
}
.fld {
  display: grid;
  gap: 4px;
}
.fld__label {
  font-size: var(--t-cap);
  font-weight: 600;
  color: var(--muted);
}
.fld__row {
  display: flex;
  align-items: center;
  gap: var(--s-2);
}
.fld input,
.fld select {
  min-height: 34px;
  padding: 6px 10px;
  font-size: 14px;
}
.fld input {
  width: 120px;
  font-variant-numeric: tabular-nums;
}
.fld select {
  width: 100%;
}
.fld__unit {
  font-size: var(--t-sm);
  color: var(--muted);
}
.fld__fact {
  font-size: var(--t-cap);
  color: var(--muted);
}
.needs {
  display: grid;
  gap: var(--s-3);
  margin: 0;
  padding: 0;
  list-style: none;
  max-width: 72ch;
  line-height: 1.5;
}
.muted {
  color: var(--muted);
}
.good {
  color: var(--ok);
}
.bad {
  color: var(--bad);
}
.factline {
  font-size: var(--t-sm);
}
</style>
