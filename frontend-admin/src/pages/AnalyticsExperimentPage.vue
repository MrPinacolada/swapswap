<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { getExperiment, getPayers } from '../api/analytics'
import {
  ANALYTICS_SUBNAV,
  AsyncBlock,
  DataTable,
  FilterBar,
  PageHeader,
  Section,
  SubNav,
  loadAll,
  useBlock,
} from '../components/ui'
import type { Column } from '../components/ui'
import { fmtDay, int, pct, rub } from '../lib/format'
import type { ExperimentRow, ShareOut } from '../types'

// Страница эксперимента (SPEC-2, шаг 10; E6): семь чисел по неделям регистрации. Определения
// живут на бэке (`services/experiment_analytics.py`), здесь только показ: доля, «k из n»,
// интервал в подсказке, «мало» серым, пустая ячейка — не созрело.

type Segment = ExperimentRow['segment']
const segment = ref<Segment>('all')
const weeks = ref(8)

const exp = useBlock(() => getExperiment(weeks.value))
const payers = useBlock(() => getPayers(30))
onMounted(() => void loadAll(exp, payers))

const SEGMENTS: { key: Segment; label: string }[] = [
  { key: 'all', label: 'все' },
  { key: 'source', label: 'по источнику' },
  { key: 'platform', label: 'по платформе' },
]

const COHORT_COLUMNS: Column[] = [
  { key: 'cohort', label: 'Неделя', nowrap: true },
  { key: 'n', label: 'Людей', align: 'right', format: 'int' },
  { key: 'first_value', label: 'Ценность за сутки', align: 'right' },
  { key: 'activated', label: 'Вопрос Нити за 3 дня', align: 'right' },
  { key: 'd1', label: 'Вернулась D1', align: 'right' },
  { key: 'd7', label: 'Вернулась D7', align: 'right' },
  { key: 'window', label: 'Дни 6–8', align: 'right' },
  { key: 'window_push', label: '…с пуша', align: 'right' },
  { key: 'habit', label: 'Привычка', align: 'right' },
  { key: 'limit_back', label: 'Лимит → назавтра', align: 'right' },
  { key: 'limit_paid', label: 'Лимит → оплата', align: 'right' },
  { key: 'paid_14', label: 'Платящие 14 д', align: 'right' },
  { key: 'paid_30', label: 'Платящие 30 д', align: 'right' },
  { key: 'spend_free_rub', label: 'Расход, бесплатная', align: 'right' },
  { key: 'spend_paid_rub', label: 'Расход, платная', align: 'right' },
  { key: 'revenue_rub', label: 'Выручка', align: 'right' },
]
const SHARE_KEYS = new Set([
  'first_value',
  'activated',
  'd1',
  'd7',
  'window',
  'window_push',
  'habit',
  'limit_back',
  'limit_paid',
  'paid_14',
  'paid_30',
])

const cohortRows = computed(() =>
  (exp.data?.rows ?? [])
    .filter((r) => r.segment === segment.value)
    .sort((a, b) => b.cohort.localeCompare(a.cohort) || b.n - a.n),
)

function isShare(key: string, value: unknown): value is ShareOut {
  return SHARE_KEYS.has(key) && value != null && typeof value === 'object'
}

function shareText(s: ShareOut): string {
  return s.n > 0 ? pct((s.k / s.n) * 100) : '—'
}

function shareTitle(s: ShareOut): string {
  const range = `95 % интервал: ${pct(s.low * 100)}–${pct(s.high * 100)}`
  return s.small ? `${range}. Меньше 50 человек — долю не читать, только «k из n».` : range
}

function money(v: number | null, n?: number): string {
  if (v == null) return ''
  return n != null ? `${rub(v)} · ${int(n)}` : rub(v)
}

const PART_LABEL: Record<string, string> = { stylist: 'Нить', look: 'Образ на тебе', tryon: 'Примерка' }
const LIMIT_COLUMNS: Column[] = [
  { key: 'part', label: '' },
  { key: 'hit', label: 'Упёрлись', align: 'right', format: 'int' },
  { key: 'back', label: 'Вернулись назавтра', align: 'right' },
  { key: 'paid', label: 'Заплатили за 7 дней', align: 'right' },
  { key: 'shown', label: 'Шторка показана', align: 'right', format: 'int' },
  { key: 'wait', label: '«Хорошо»', align: 'right', format: 'int' },
  { key: 'open_now', label: '«Открыть сейчас»', align: 'right', format: 'int' },
  { key: 'close', label: 'Закрыла', align: 'right', format: 'int' },
]
const limitRows = computed(() =>
  (exp.data?.limits ?? []).map((l) => ({ ...l, part: PART_LABEL[l.part] ?? l.part })),
)

const TRIGGER_LABEL: Record<string, string> = {
  wall: 'стена доступа',
  tryon_out: 'кончились примерки',
  video: 'видео',
  ending: 'срок кончается',
  profile: 'профиль',
  mood: 'мудборд',
  stylist: 'Нить',
  wardrobe: 'Шкаф',
  unknown: 'без повода',
}
const PAYER_COLUMNS: Column[] = [
  { key: 'source', label: 'Источник' },
  { key: 'campaign', label: 'Кампания' },
  { key: 'trigger', label: 'Повод' },
  { key: 'payers', label: 'Людей', align: 'right', format: 'int' },
  { key: 'payments', label: 'Платежей', align: 'right', format: 'int' },
  { key: 'revenue_rub', label: 'Выручка', align: 'right', format: 'rub' },
]
const payerRows = computed(() =>
  (payers.data?.rows ?? []).map((r) => ({
    ...r,
    campaign: r.campaign || '—',
    trigger: TRIGGER_LABEL[r.trigger] ?? r.trigger,
  })),
)

const STOP_COLUMNS: Column[] = [
  { key: 'day', label: 'День' },
  { key: 'credits', label: 'Кредитов fashn', align: 'right', format: 'int' },
  { key: 'rub', label: 'Расход', align: 'right', format: 'rub' },
  { key: 'actives', label: 'Активных бесплатных', align: 'right', format: 'int' },
  { key: 'per_active', label: 'На активную', align: 'right', format: 'rub' },
]
const stopRows = computed(() =>
  (exp.data?.stop_days ?? []).map((d) => ({ ...d, day: fmtDay(d.day), over: d.per_active > (exp.data?.stop_rub ?? 0) })),
)
</script>

<template>
  <PageHeader title="Эксперимент" subtitle="Семь чисел по неделям регистрации.">
    <template #actions><SubNav :items="ANALYTICS_SUBNAV" /></template>
  </PageHeader>

  <div class="page-body">
    <FilterBar submit-label="Обновить" :busy="exp.loading" @submit="exp.load()">
      <label class="fld">
        Разрез
        <select v-model="segment">
          <option v-for="s in SEGMENTS" :key="s.key" :value="s.key">{{ s.label }}</option>
        </select>
      </label>
      <label class="fld">
        Недель
        <select v-model.number="weeks">
          <option v-for="w in [4, 8, 12, 26]" :key="w" :value="w">{{ w }}</option>
        </select>
      </label>
    </FilterBar>

    <AsyncBlock :block="exp" skeleton="table">
      <template v-if="exp.data">
        <p class="lede">{{ exp.data.note }}</p>
        <p v-if="!exp.data.actor_bound" class="lede warn">
          Ключ привязки событий к человеку не задан: столбцы про лимит и «с пуша» пустые.
        </p>

        <Section
          title="Когорты"
          :meta="`курс ${exp.data.usd_rub.toLocaleString('ru-RU')} ₽ за $`"
          explain="Ценность за сутки: в первые 24 часа получила образ на себе, ответ Нити или коллаж. Вопрос Нити: в дни 0–2 написала Нити (быстрые вопросы тоже считаются). Вернулась: что-то сделала в этот местный день. Привычка: действия в 3 разных дня из дней 1–7. Лимит: из упёршихся в любую часть, у кого прошло 7 дней после упора. Платящие: заплатила до конца 14-го или 30-го дня. Расход и выручка: на человека за первые 7 суток; платная — заплатила в эти 7 суток, после точки — сколько людей."
        >
          <DataTable :columns="COHORT_COLUMNS" :rows="cohortRows" dense empty="Пока никого.">
            <template #cell="{ row, value, column }">
              <template v-if="column.key === 'cohort'">
                {{ fmtDay(row.cohort) }}<span v-if="row.segment !== 'all'" class="seg">{{ row.value }}</span>
                <span v-if="row.hidden" class="seg" title="Меньше 5 человек: по дате и источнику человека можно узнать, поэтому числа скрыты.">· скрыто</span>
              </template>
              <span v-else-if="isShare(column.key, value)" :class="{ small: value.small }" :title="shareTitle(value)">
                <b>{{ shareText(value) }}</b>
                <span class="kn">{{ int(value.k) }} из {{ int(value.n) }}</span>
              </span>
              <template v-else-if="column.key === 'spend_free_rub'">{{ money(row.spend_free_rub, row.free_n) }}</template>
              <template v-else-if="column.key === 'spend_paid_rub'">{{ money(row.spend_paid_rub, row.paid_n) }}</template>
              <template v-else-if="column.key === 'revenue_rub'">{{ money(row.revenue_rub) }}</template>
              <template v-else-if="column.key === 'n'">{{ int(row.n) }}</template>
            </template>
          </DataTable>
        </Section>

        <Section
          title="Экран лимита"
          meta="все когорты окна"
          explain="Упёрлись, вернулись и заплатили — по серверной отметке, с человеком. Шторка и выбор на ней — события приложения без человека, они теряются: свой знаменатель, делить одно на другое нельзя."
        >
          <DataTable :columns="LIMIT_COLUMNS" :rows="limitRows" row-key="part" dense>
            <template #cell="{ value, column }">
              <span
                v-if="(column.key === 'back' || column.key === 'paid') && value"
                :class="{ small: (value as ShareOut).small }"
                :title="shareTitle(value as ShareOut)"
              >
                <b>{{ shareText(value as ShareOut) }}</b>
                <span class="kn">{{ int((value as ShareOut).k) }} из {{ int((value as ShareOut).n) }}</span>
              </span>
              <template v-else-if="column.key === 'back' || column.key === 'paid'"></template>
              <template v-else-if="typeof value === 'number'">{{ int(value) }}</template>
              <template v-else>{{ value }}</template>
            </template>
          </DataTable>
        </Section>

        <Section
          title="Стоп-правило"
          :meta="`порог ${rub(exp.data.stop_rub)} на активную в сутки`"
          explain="Расход fashn на бесплатных за московские сутки и сколько бесплатных было активно. Выше порога — сигнал выключить бесплатные образы и примерки (FREE_FASHN_ENABLED)."
        >
          <DataTable
            :columns="STOP_COLUMNS"
            :rows="stopRows"
            row-key="day"
            dense
            :row-class="(r) => (r.over ? 'over-row' : undefined)"
          />
        </Section>
      </template>
    </AsyncBlock>

    <AsyncBlock :block="payers" skeleton="table">
      <Section v-if="payers.data" title="Платящие по поводу оплаты" meta="30 дней">
        <DataTable :columns="PAYER_COLUMNS" :rows="payerRows" dense empty="Платежей не было." />
      </Section>
    </AsyncBlock>
  </div>
</template>

<style scoped>
.warn {
  color: var(--warn);
}
.seg {
  margin-left: var(--s-2);
  color: var(--muted);
}
.kn {
  display: block;
  color: var(--muted);
  font-size: var(--t-sm);
  font-weight: 400;
}
.small b {
  color: var(--muted);
  font-weight: 400;
}
:deep(tr.over-row td) {
  color: var(--bad);
  font-weight: 600;
}
</style>
