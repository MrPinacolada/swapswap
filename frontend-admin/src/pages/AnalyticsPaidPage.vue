<script setup lang="ts">
import { computed, onMounted } from 'vue'

import { getPaid } from '../api/analytics'
import FunnelBars from '../components/charts/FunnelBars.vue'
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
import { int, pct, rub } from '../lib/format'
import type { FunnelStage, PaidPeople, PaidWallet, PaidWindow } from '../types'

// Платные функции (owner 2026-09-26, D-160): «в какую сторону двигать платное». По кошельку:
// люди за всё время (журнал примерок и платежи), касса и оплата по окнам (анонимные события),
// пакеты. Нуджи бота переехали сюда из «Обзора»: они только про iOS и рядом с кассой читаются
// честно, а там давали «0 попыток при 216 юзерах».
const paid = useBlock(getPaid)
onMounted(() => void paid.load())

function peopleOf(w: PaidWallet, platform: PaidPeople['platform']): PaidPeople {
  return w.people.find((p) => p.platform === platform) ?? w.people[0]
}

function funnel(w: PaidWallet): FunnelStage[] {
  const p = peopleOf(w, 'all')
  return [
    { key: 'granted', label: 'Получили бесплатное', count: p.granted_free },
    { key: 'used', label: 'Потратили хотя бы одну', count: p.used_free },
    { key: 'exhausted', label: 'Израсходовали всё бесплатное', count: p.exhausted_free },
    { key: 'bought', label: 'Купили', count: p.bought },
    { key: 'repeat', label: 'Купили 2+ раза', count: p.repeat_buyers },
  ]
}

function share(part: number, whole: number): string {
  return whole > 0 ? pct((part / whole) * 100) : '—'
}

// Люди по платформам: строки — метрики, колонки — платформы.
const PEOPLE_COLUMNS: Column[] = [
  { key: 'label', label: '' },
  { key: 'all', label: 'все', align: 'right', format: 'int' },
  { key: 'android', label: 'Android', align: 'right', format: 'int' },
  { key: 'ios', label: 'iOS', align: 'right', format: 'int' },
  { key: 'unknown', label: 'неизвестно', align: 'right', format: 'int' },
]
const PEOPLE_ROWS: { key: keyof PaidPeople; label: string }[] = [
  { key: 'granted_free', label: 'Получили бесплатное' },
  { key: 'used_free', label: 'Потратили хотя бы одну' },
  { key: 'exhausted_free', label: 'Упёрлись в оплату' },
  { key: 'on_zero_now', label: 'Сейчас на нуле' },
  { key: 'bought', label: 'Купили' },
  { key: 'exhausted_and_bought', label: 'Упёрлись и купили' },
  { key: 'repeat_buyers', label: 'Купили 2+ раза' },
]
function peopleRows(w: PaidWallet) {
  return PEOPLE_ROWS.map((r) => ({
    key: r.key,
    label: r.label,
    all: peopleOf(w, 'all')[r.key],
    android: peopleOf(w, 'android')[r.key],
    ios: peopleOf(w, 'ios')[r.key],
    unknown: peopleOf(w, 'unknown')[r.key],
  }))
}

// События по окнам: строки — шаги пути, колонки — 7д / 30д / всё. Разделы — пустыми строками-
// заголовками, чтобы таблица читалась сверху вниз как путь человека.
const WINDOW_COLUMNS: Column[] = [
  { key: 'label', label: '' },
  { key: 'w7', label: '7д', align: 'right' },
  { key: 'w30', label: '30д', align: 'right' },
  { key: 'all', label: 'всего', align: 'right' },
]
type WinRow = { key: string; label: string; w7: string; w30: string; all: string; head?: boolean }
type WinSpec = { key: string; label: string; get?: (w: PaidWindow) => number | null; money?: boolean }
const WINDOW_SPEC: WinSpec[] = [
  { key: 'h-use', label: 'Примерки' },
  { key: 'started', label: 'Запущено', get: (w) => w.started },
  { key: 'succeeded', label: 'Готово', get: (w) => w.succeeded },
  { key: 'failed', label: 'Ошибка', get: (w) => w.failed },
  { key: 'spenders', label: 'Людей тратили (по журналу)', get: (w) => w.spenders },
  { key: 'h-wall', label: 'Упёрлись' },
  { key: 'paywall_shown_android', label: 'Экран «закончились» · Android', get: (w) => w.paywall_shown_android },
  { key: 'paywall_with_cassa', label: '…из них с пакетами (касса)', get: (w) => w.paywall_with_cassa },
  { key: 'zero_screen_ios', label: 'Экран «закончились» · iOS, без кассы', get: (w) => w.zero_screen_ios },
  { key: 'no_credits_api', label: 'Сервер ответил «нет примерок»', get: (w) => w.no_credits_api },
  { key: 'pack_selected', label: 'Выбрали пакет', get: (w) => w.pack_selected },
  { key: 'paywall_closed', label: 'Закрыли кассу, не оплатив', get: (w) => w.paywall_closed },
  { key: 'h-pay', label: 'Оплата' },
  { key: 'pay_taps_app', label: '«Оплатить» в приложении', get: (w) => w.pay_taps_app },
  { key: 'pay_taps_landing', label: '«Оплатить» на сайте', get: (w) => w.pay_taps_landing },
  { key: 'pay_taps_bot', label: '«Оплатить» в боте', get: (w) => w.pay_taps_bot },
  { key: 'payments_created', label: 'Платежей создано', get: (w) => w.payments_created },
  { key: 'payments_succeeded', label: 'Оплачено', get: (w) => w.payments_succeeded },
  { key: 'payments_canceled', label: 'Отменено', get: (w) => w.payments_canceled },
  { key: 'payers', label: 'Платящих людей', get: (w) => w.payers },
  { key: 'revenue_rub', label: 'Выручка (за вычетом возвратов)', get: (w) => w.revenue_rub, money: true },
  { key: 'avg_check_rub', label: 'Средний чек', get: (w) => w.avg_check_rub, money: true },
]
function windowRows(w: PaidWallet): WinRow[] {
  const [w7, w30, all] = w.windows
  const fmt = (s: WinSpec, win: PaidWindow): string => {
    const v = s.get?.(win)
    if (v == null) return '—'
    return s.money ? rub(v) : int(v)
  }
  return WINDOW_SPEC.map((s) =>
    s.get
      ? { key: s.key, label: s.label, w7: fmt(s, w7), w30: fmt(s, w30), all: fmt(s, all) }
      : { key: s.key, label: s.label, w7: '', w30: '', all: '', head: true },
  )
}

const PACK_COLUMNS: Column[] = [
  { key: 'pack', label: 'Пакет' },
  { key: 'price', label: 'Цена', align: 'right' },
  { key: 'per_unit', label: 'За штуку', align: 'right' },
  { key: 'pay_taps', label: '«Оплатить»', align: 'right', format: 'int' },
  { key: 'paid', label: 'Оплачено', align: 'right', format: 'int' },
  { key: 'conv', label: 'Дошли до оплаты', align: 'right' },
  { key: 'revenue', label: 'Выручка', align: 'right' },
]
function packRows(w: PaidWallet) {
  const unit = w.key === 'look' ? 'обр.' : 'шт'
  return w.packs.map((p) => ({
    key: p.product_key,
    pack: `${p.credits} ${unit}`,
    price: rub(p.price_rub),
    per_unit: rub(Math.round(p.price_rub / p.credits)),
    pay_taps: p.pay_taps,
    paid: p.paid,
    conv: share(p.paid, p.pay_taps),
    revenue: rub(p.revenue_rub),
  }))
}

// Нуджи бота: исход × окно (как было в «Обзоре», окна 7 / 30 / всё).
const BOT_COLUMNS: Column[] = [
  { key: 'label', label: '' },
  { key: 'w7', label: '7д', align: 'right', format: 'int' },
  { key: 'w30', label: '30д', align: 'right', format: 'int' },
  { key: 'all', label: 'всего', align: 'right', format: 'int' },
]
const botRows = computed(() => {
  const n = paid.data?.bot_nudges
  if (!n || n.length < 3) return []
  const [w7, w30, all] = n
  return [
    { label: 'Попыток всего', w7: w7.attempts_total, w30: w30.attempts_total, all: all.attempts_total, good: false },
    ...all.by_outcome.map((st, i) => ({
      label: st.label,
      w7: w7.by_outcome[i]?.count ?? 0,
      w30: w30.by_outcome[i]?.count ?? 0,
      all: st.count,
      good: st.key === 'sent',
    })),
  ]
})
</script>

<template>
  <PageHeader title="Платные функции" subtitle="Бесплатное → упёрлись → касса → оплата. По каждому кошельку.">
    <template #actions><SubNav :items="ANALYTICS_SUBNAV" /></template>
  </PageHeader>

  <div class="page-body">
    <AsyncBlock :block="paid" skeleton="table">
      <template v-if="paid.data">
        <p class="lede">{{ paid.data.note }}</p>

        <template v-for="w in paid.data.wallets" :key="w.key">
          <h2 class="wallet">{{ w.title }}</h2>

          <div class="two-col">
            <Section
              title="Люди"
              :meta="`за всё время · бесплатно: ${w.free_rule}`"
              explain="По журналу примерок и платежам, посевные и учётки CRM исключены. «Упёрлись в оплату» — израсходовали всё бесплатное (бесплатное тратится первым). Платформа — по последнему запуску приложения."
            >
              <FunnelBars :stages="funnel(w)" bar-color="var(--accent-deep)" />
              <div class="stat-row stats">
                <StatCard
                  flat
                  label="Упёрлись → купили"
                  :value="share(peopleOf(w, 'all').exhausted_and_bought, peopleOf(w, 'all').exhausted_free)"
                  :sub="`${int(peopleOf(w, 'all').exhausted_and_bought)} из ${int(peopleOf(w, 'all').exhausted_free)} упёршихся`"
                />
                <StatCard
                  flat
                  label="Сейчас на нуле"
                  :value="`${int(peopleOf(w, 'all').on_zero_now)} чел`"
                  sub="упёрлись и не докупили"
                />
                <StatCard
                  flat
                  label="До первой покупки"
                  :value="w.median_days_to_first_purchase == null ? '—' : `${w.median_days_to_first_purchase} дн`"
                  :sub="w.key === 'look' ? 'медиана, от регистрации' : 'медиана, от стартовых примерок'"
                />
              </div>
            </Section>

            <Section title="Люди по платформам" meta="за всё время">
              <DataTable :columns="PEOPLE_COLUMNS" :rows="peopleRows(w)" row-key="key" dense />
            </Section>
          </div>

          <Section
            title="Путь до оплаты"
            meta="7 дней / 30 дней / всё время"
            explain="Счётчики событий, не люди. Экран «закончились», пакеты и закрытие приходят из приложения — считаются с версии, где эти события появились (D-160). «С пакетами» — касса была включена и пакеты на экране; иначе человек видел «появятся позже». «Оплатить» и платежи пишет сервер для всех версий. На iOS кассы нет: там экран без пакетов и просьба боту (блок внизу). У образа «Готово» и «Ошибка» — только нажатия «Примерить образ», без автоматического «образа дня» (метка с 26.09, раньше итоги не делились)."
          >
            <DataTable
              :columns="WINDOW_COLUMNS"
              :rows="windowRows(w)"
              row-key="key"
              dense
              :row-class="(r) => (r.head ? 'head-row' : undefined)"
            />
          </Section>

          <Section title="Пакеты" meta="за всё время" explain="«Дошли до оплаты» — оплачено из нажавших «Оплатить» на этот пакет.">
            <DataTable :columns="PACK_COLUMNS" :rows="packRows(w)" row-key="key" dense />
          </Section>
        </template>

        <Section
          title="Бот · просьбы оплатить"
          meta="только iOS · 7 дней / 30 дней / всё время"
          explain="На iOS кассы в приложении нет (Apple 3.1.1), поэтому там, где на Android открывается касса, приложение просит бота написать в Telegram. Попытка = человек упёрся в ноль на iOS. «Бот не подключен» — этим людям просьбу оплатить показать некуда."
        >
          <DataTable :columns="BOT_COLUMNS" :rows="botRows" dense :row-class="(r) => (r.good ? 'good-row' : undefined)" />
        </Section>
      </template>
    </AsyncBlock>
  </div>
</template>

<style scoped>
.wallet {
  margin-top: var(--s-5);
  font-size: var(--t-h1);
}
.wallet:first-of-type {
  margin-top: var(--s-2);
}
.stats {
  margin-top: var(--s-4);
}
:deep(tr.head-row td) {
  padding-top: var(--s-3);
  color: var(--muted);
  font-size: var(--t-sm);
  font-weight: 600;
  text-transform: none;
}
:deep(tr.good-row td) {
  color: var(--ok);
  font-weight: 600;
}
</style>
