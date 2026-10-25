<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import { getMoneyFeatures } from '../../api/money'
import { fmtDate } from '../../lib/format'
import { NBSP, lastCompletedMonth, rub } from '../../lib/money'
import type { FeaturesMonthlyOut } from '../../types'
import AsyncBlock from '../ui/AsyncBlock.vue'
import MonthGrid from '../ui/MonthGrid.vue'
import Section from '../ui/Section.vue'
import type { MonthGridRow, MonthGridTotals } from '../ui/contracts'
import { useBlock } from '../ui/useBlock'

/**
 * Лист «Фичи» — не таблица ввода, всё считает бэк помесячно. Четыре блока (Вызовов · Расход ₽ ·
 * На одного активного · Доля): на десктопе раскрыт только «Расход», остальные под тумблером
 * «Показать разбивку» (04-ux §2.3). На телефоне MonthGrid сам переворачивает ось: чипы месяцев
 * + карточки по фиче. Три пустоты — три вида: 0 · «нет данных до …» · «—» (04-ux §2.5).
 */
const SEED_KEY = 'money:features_seed'
function readSeed(): boolean {
  try {
    return localStorage.getItem(SEED_KEY) === '1'
  } catch {
    return false
  }
}
const seed = ref(readSeed())
watch(seed, (v) => {
  try {
    localStorage.setItem(SEED_KEY, v ? '1' : '0')
  } catch {
    /* приватный режим Safari бросает в watcher — без записи переживём */
  }
})

const block = useBlock<FeaturesMonthlyOut>(() => getMoneyFeatures(12, seed.value))
onMounted(() => void block.load())
watch(seed, () => void block.load())

const breakdown = ref(false)
/** Один выбранный месяц на все сетки в мобильном виде — чипы переключают все разом.
 *  Стартовое значение — по часам устройства; после ответа бэка (15 M6) — его `months`:
 *  1-го числа в другом часовом поясе локальный месяц мог не входить в список, и ни один чип
 *  не был активен. */
const qMonth = useRoute().query.month
// Волна 7: из «Бюджетов» приходят с `?month=` — тот же месяц, что смотрели там.
const month = ref(
  typeof qMonth === 'string' && /^\d{4}-\d{2}$/.test(qMonth) ? qMonth : lastCompletedMonth(),
)

const d = computed(() => block.data)
const months = computed(() => d.value?.months ?? [])

watch(d, (data) => {
  if (!data || !data.months.length) return
  if (data.months.includes(month.value)) return
  const done = data.months.filter((m) => m !== data.current_month)
  month.value = done[done.length - 1] ?? data.months[data.months.length - 1]!
})

const noDataBefore = computed<Record<string, string>>(() => {
  const out: Record<string, string> = {}
  for (const f of d.value?.features ?? []) {
    if (f.no_data_before) out[f.key] = f.no_data_before
    // У разреза своя дата (полная, `YYYY-MM-DD`): «из них товары магазинов» появились 22.09, а
    // строка «Вещь в гардероб» ведётся с лета — иначе сентябрь у разреза читался бы нулём.
    for (const sub of f.subs ?? []) if (sub.no_data_before) out[sub.key] = sub.no_data_before
  }
  return out
})
/** До этой даты числа фичи — оценка по косвенным строкам (детект — по добавленным вещам): в
 *  клетке «≈». Бэк отдаёт `estimate_before` только там, где считал не сами вызовы. */
const estimateBefore = computed<Record<string, string>>(() => {
  const out: Record<string, string> = {}
  for (const f of d.value?.features ?? []) if (f.estimate_before) out[f.key] = f.estimate_before
  return out
})

function rowsOf(field: 'calls' | 'rub' | 'per_active_rub' | 'share_pct' | 'quota_hits_users'): MonthGridRow[] {
  const out: MonthGridRow[] = []
  for (const f of d.value?.features ?? []) {
    out.push({
      key: f.key,
      title: f.title,
      sub: field === 'quota_hits_users' ? undefined : `${rub(f.unit_rub)} ${f.unit_label}`,
      values: f[field],
    })
    // Разрез ВНУТРИ строки (D-0.47: «из них товары магазинов» у «Вещь в гардероб») — ЧАСТЬ
    // вызовов строки выше, в ИТОГО не входит. Есть только у рублей и вызовов: «на активного» и
    // долю бэк для разреза не считает намеренно, второй набор тех же процентов читался бы как
    // ещё одна фича. Тот же плоский приём, что у ряда «событий, не людей» ниже.
    if (field === 'rub' || field === 'calls') {
      for (const sub of f.subs ?? []) {
        out.push({
          key: sub.key,
          title: `${f.title} — ${sub.title}`,
          sub: 'часть строки выше, в ИТОГО не входит',
          values: sub[field],
        })
      }
    }
  }
  return out
}
const rubRows = computed(() => rowsOf('rub'))
const callRows = computed(() => rowsOf('calls'))
const perActiveRows = computed(() => rowsOf('per_active_rub'))
const shareRows = computed(() => rowsOf('share_pct'))
/** Люди по журналу — плюс, до журнала, отдельный ряд СОБЫТИЙ «кошелёк пуст» у примерок: те же
 *  клетки не смешиваем, потому что один человек за месяц упирается много раз. Ряд событий есть
 *  только у фич, где бэк его отдал (хоть одно не-`null` значение). */
const quotaRows = computed<MonthGridRow[]>(() => {
  const out: MonthGridRow[] = []
  for (const f of d.value?.features ?? []) {
    out.push({ key: f.key, title: f.title, values: f.quota_hits_users })
    if ((f.quota_hits_events ?? []).some((v) => v != null)) {
      out.push({
        key: `${f.key}:events`,
        title: `${f.title} — событий, не людей`,
        sub: f.quota_hits_note || undefined,
        values: f.quota_hits_events,
      })
    }
  }
  return out
})

/** Подписи к точности (у нейромодерации рубли — оценка по кадрам) — под сеткой «Расход». */
const notes = computed(() =>
  (d.value?.features ?? []).flatMap((f) => [
    ...(f.note ? [`${f.title}: ${f.note}`] : []),
    ...(f.subs ?? []).filter((s) => s.note).map((s) => `${f.title} — ${s.title}: ${s.note}`),
  ]),
)

const rubTotals = computed<MonthGridTotals | undefined>(() =>
  d.value ? { title: 'ИТОГО', values: d.value.totals.rub } : undefined,
)
const callTotals = computed<MonthGridTotals | undefined>(() =>
  d.value ? { title: 'ИТОГО', values: d.value.totals.calls } : undefined,
)
const perActiveTotals = computed<MonthGridTotals | undefined>(() =>
  d.value ? { title: 'ИТОГО', values: d.value.totals.per_active_rub } : undefined,
)

const activeRows = computed<MonthGridRow[]>(() =>
  d.value ? [{ key: 'active', title: 'Активных пользователей', sub: 'календарный месяц по Москве', values: d.value.active_users }] : [],
)
const wasteRenders = computed<MonthGridRow[]>(() =>
  d.value ? [{ key: 'renders', title: 'Рендеров впустую', sub: 'образ дня нарисован, человек не зашёл', values: d.value.daily_look_waste.renders }] : [],
)
const wasteRub = computed<MonthGridRow[]>(() =>
  d.value ? [{ key: 'lost', title: 'Потеряно, ₽', values: d.value.daily_look_waste.lost_rub }] : [],
)
const wasteNoData = computed<Record<string, string>>(() => {
  const out: Record<string, string> = {}
  if (d.value?.usage_since) {
    out.renders = d.value.usage_since
    out.lost = d.value.usage_since
  }
  return out
})

const ratesLine = computed(() => {
  const r = d.value?.rates
  if (!r) return ''
  const map: Record<string, string> = {
    override: 'курс задан вручную',
    market: 'рыночный курс',
    cache: 'рыночный курс из кэша',
    stale: 'несвежий курс: источник недоступен',
    fallback: 'источник недоступен, курс из конфига',
  }
  const src = map[r.usd_rub_source] ?? r.usd_rub_source
  const when = r.usd_rub_at ? `, ${fmtDate(r.usd_rub_at)}` : ''
  const markup = r.usd_rub_markup_pct ? `, надбавка ${r.usd_rub_markup_pct}%` : ''
  return `Ставки: код входа ${rub(r.sms_rub)} · вызов fashn ${rub(r.fashn_call_rub)} · пэкшот ${rub(r.packshot_rub)} (${r.packshot_credits} кр.) · проход модерации ≈ ${rub(r.neuro_pass_rub_est)} · доллар ${r.usd_rub.toLocaleString('ru-RU')}${NBSP}₽ (${src}${when}${markup}). Цены за раз из дашборда, курс на момент отчёта.`
})
</script>

<template>
  <div class="bar">
    <p class="lede">
      Раз в месяц: число вызовов по каждой фиче и активных. Цена за раз наша, из дашборда.
      Месяцы до включения счётчика подписаны «нет данных до …» по каждой фиче отдельно.
    </p>
    <div class="spacer" />
    <label class="chk">
      <input v-model="seed" type="checkbox" />
      с посевными
    </label>
    <label class="chk">
      <input v-model="breakdown" type="checkbox" />
      Показать разбивку
    </label>
  </div>

  <AsyncBlock :block="block" skeleton="table">
    <template v-if="d">
      <Section title="Расход, ₽">
        <MonthGrid v-model="month" :months="months" :rows="rubRows" format="rub" :current-month="d.current_month" :no-data-before="noDataBefore" :estimate-before="estimateBefore" :totals="rubTotals" />
        <template #explain>
          Цена за раз × вызовов. «≈» — оценка по косвенным строкам, не счёт вызовов.
          <template v-for="n in notes" :key="n"> {{ n }}.</template>
        </template>
      </Section>

      <template v-if="breakdown">
        <Section title="Вызовов за месяц" explain="Считаем допущенные вызовы, а не удачные: провайдер списывает за факт запроса. «≈» — оценка.">
          <MonthGrid v-model="month" :months="months" :rows="callRows" format="int" :current-month="d.current_month" :no-data-before="noDataBefore" :estimate-before="estimateBefore" :totals="callTotals" />
        </Section>
        <Section title="На одного активного, ₽" explain="Расход фичи за месяц ÷ активных за тот же месяц. Прочерк: активных ноль.">
          <MonthGrid v-model="month" :months="months" :rows="perActiveRows" format="rub" :current-month="d.current_month" :no-data-before="noDataBefore" :estimate-before="estimateBefore" :totals="perActiveTotals" />
        </Section>
        <Section title="Доля в расходе" explain="Расход фичи ÷ расход всех фич за месяц.">
          <MonthGrid v-model="month" :months="months" :rows="shareRows" format="pct" :current-month="d.current_month" :no-data-before="noDataBefore" :estimate-before="estimateBefore" />
        </Section>
      </template>

      <!-- M-3 (приёмка шага 3а): у «Сводки» та же пометка приходит с бэка (`explain`), здесь
           пояснений с бэка нет, поэтому строка своя. -->
      <Section title="Активных пользователей" explain="Тот же набор источников, что у «активных за 30 дней» на дашборде, но окно: календарный месяц по Москве. В один ряд их не ставить: скользящее окно почти всегда больше. Свайпы в лентах хранятся 90 дней и пишутся с 25.09: месяцы до октября и старше трёх месяцев занижены.">
        <MonthGrid v-model="month" :months="months" :rows="activeRows" format="int" :current-month="d.current_month" />
      </Section>

      <Section title="Образ дня: рендеров для тех, кто не заходил" explain="Образ дня тратит без действия человека, за ним следить отдельно. Потеряно = рендеров впустую × цена вызова fashn.">
        <MonthGrid v-model="month" :months="months" :rows="wasteRenders" format="int" :current-month="d.current_month" :no-data-before="wasteNoData" />
        <div class="gap" />
        <MonthGrid v-model="month" :months="months" :rows="wasteRub" format="rub" :current-month="d.current_month" :no-data-before="wasteNoData" />
      </Section>

      <Section title="Упёрлись в лимит (человек)" explain="Если в лимит никто не упёрся, платить было не за что. Это ответ про монетизацию. Уникальных людей за месяц; у кодов входа лимит живёт до входа, человека там нет, поэтому прочерк. До журнала у примерок есть только события «кошелёк пуст» — они в отдельном ряду и это разы, не люди.">
        <MonthGrid v-model="month" :months="months" :rows="quotaRows" format="int" :current-month="d.current_month" :no-data-before="noDataBefore" />
      </Section>

      <p class="hint rates">{{ ratesLine }}</p>
    </template>
  </AsyncBlock>
</template>

<style scoped>
.bar {
  display: flex;
  align-items: flex-end;
  gap: var(--s-4);
  flex-wrap: wrap;
  margin-bottom: var(--s-4);
}
.bar .lede {
  flex: 1 1 320px;
}
.chk {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--t-sm);
  font-weight: 600;
  white-space: nowrap;
}
.chk input {
  width: 16px;
  height: 16px;
  accent-color: var(--primary-deep);
}
.gap {
  height: var(--s-3);
}
.rates {
  margin-top: var(--s-4);
}
:deep(.section + .section) {
  margin-top: var(--s-4);
}
</style>
