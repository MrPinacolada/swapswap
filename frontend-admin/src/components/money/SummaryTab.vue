<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { getMoneySettings, getMoneySummary, putMoneySettings } from '../../api/money'
import { fmtDate } from '../../lib/format'
import {
  NBSP,
  currentMonth,
  int,
  lastCompletedMonth,
  monthLabel,
  monthsBack,
  num,
  pct,
  plural,
  rub,
} from '../../lib/money'
import { setMoneyBadge } from '../../stores/money'
import { toast } from '../../stores/toast'
import type { MoneySummaryOut } from '../../types'
import AsyncBlock from '../ui/AsyncBlock.vue'
import DataTable from '../ui/DataTable.vue'
import Section from '../ui/Section.vue'
import StatCard from '../ui/StatCard.vue'
import type { Column } from '../ui/contracts'
import { useBlock } from '../ui/useBlock'
import LedgerList, { type LedgerRow } from './LedgerList.vue'

/**
 * Лист «Сводка» — read-only, кроме одной жёлтой ячейки «Готовы вложить всего». Каждая цифра
 * подписана словами (серые комментарии Excel → `explain` с бэка, ключи `acquisition.*`,
 * `month_now.*`, `hours.*`; фолбэк — здесь). Блоки грузятся независимо (useBlock/AsyncBlock):
 * «Срок жизни» не должен ждать сетку фич.
 *
 * Иерархия: одна главная цифра на странице — «ЧАСОВ НА ОДНУ ПЕРЕДАННУЮ ВЕЩЬ» (жёлтая в Excel,
 * «единственная цифра, которая решает спор про толкач»). Остальное — списки под линейкой.
 *
 * Месяцы (15 M6): бэк считает по Москве и отдаёт `current_month` / `last_completed_month` в
 * каждом ответе. Часы устройства дают только стартовое значение до первого ответа; дальше
 * селектор и «текущий» берутся из ответа. Сохранённый выбор (15 L7): текущий месяц НЕ
 * персистится (07: «текущий — только по явному выбору»), иначе 1-го числа страница открылась
 * бы на месяце, который вчера был «явно выбранным текущим».
 */
const MONTH_KEY = 'money:summary_month'

function readSavedMonth(): string | null {
  try {
    return localStorage.getItem(MONTH_KEY)
  } catch {
    return null
  }
}
const saved = readSavedMonth()

// `month` объявлен ДО `summary` и без ссылки на `months`: иначе `summary → month → months →
// cur → d → summary` даёт кольцо для вывода типов (TS7022). Проверка «сохранённый месяц входит
// в список» — ниже, когда список уже есть, и до регистрации watcher'а (без лишнего запроса).
const month = ref<string>(saved ?? lastCompletedMonth())

const summary = useBlock<MoneySummaryOut>(() => getMoneySummary(month.value))
const settings = useBlock(() => getMoneySettings())
const d = computed(() => summary.data)

/** Текущий месяц по Москве (с бэка) либо по устройству до первого ответа. */
const cur = computed(() => d.value?.current_month ?? currentMonth())
/** Двенадцать месяцев до текущего включительно, от `cur`. */
const months = computed(() => monthsBack(cur.value, 12))

/** true — месяц выбран человеком (сохранён или переключён), автоподстройку под бэк не делаем. */
let userPicked = saved != null && months.value.includes(saved)
if (!userPicked) month.value = lastCompletedMonth()

watch(month, (m) => {
  try {
    if (m === cur.value) localStorage.removeItem(MONTH_KEY)
    else localStorage.setItem(MONTH_KEY, m)
  } catch {
    /* ок */
  }
  void summary.load()
})
function pickMonth(m: string): void {
  userPicked = true
  month.value = m
}

// После первого ответа — «последний завершённый» по Москве, если человек ничего не выбирал.
// Разница с устройством бывает только 1-го числа в другом часовом поясе; тогда один лишний
// запрос, зато цифры за тот месяц, который бэк считает завершённым.
watch(d, (data) => {
  if (!data || userPicked) return
  if (data.last_completed_month !== month.value && months.value.includes(data.last_completed_month)) {
    month.value = data.last_completed_month
  }
})

onMounted(() => {
  void summary.load()
  void settings.load()
})

// ── «Готовы вложить всего, ₽» — единственное поле ввода на листе
const capitalDraft = ref<string>('')
const savingCapital = ref(false)
watch(
  () => settings.data?.capital_rub,
  (v) => {
    capitalDraft.value = v == null ? '' : String(v)
  },
  { immediate: true },
)
const capitalDirty = computed(
  () => (settings.data?.capital_rub == null ? '' : String(settings.data.capital_rub)) !== capitalDraft.value,
)
async function saveCapital(): Promise<void> {
  const raw = capitalDraft.value.replace(/\s/g, '')
  const v = raw === '' ? null : Number(raw)
  if (v != null && (!Number.isFinite(v) || v <= 0)) {
    toast.warn('Сумма: целое число рублей больше нуля. Пустое поле значит «не задано».')
    return
  }
  savingCapital.value = true
  try {
    settings.data = await putMoneySettings(v == null ? null : Math.round(v))
    toast.ok('Сохранили')
    void summary.load()
  } catch (e) {
    toast.err(e)
  } finally {
    savingCapital.value = false
  }
}

/** Пояснение к цифре: с бэка (`explain[key]`), иначе — серый комментарий из Excel. */
function ex(key: string, fallback = ''): string {
  return summary.data?.explain?.[key] ?? fallback
}

const acq = computed<LedgerRow[]>(() => {
  const a = d.value?.acquisition
  if (!a) return []
  return [
    { key: 'ads', label: 'Реклама всего', value: rub(a.ads_total_rub), hint: ex('acquisition.ads_total_rub', 'VK + Telegram + другая реклама') },
    { key: 'off', label: 'Офлайн-события всего', value: rub(a.offline_total_rub), hint: ex('acquisition.offline_total_rub', 'событие целиком: участие, печать, транспорт, материалы') },
    { key: 'tot', label: 'Привлечение всего', value: rub(a.total_rub), strong: true, hint: ex('acquisition.total_rub') },
    { key: 'pu', label: 'Пользователь из рекламы, ₽', value: rub(a.rub_per_user_ads), dim: a.rub_per_user_ads == null, hint: ex('acquisition.rub_per_user_ads', 'реклама ÷ пришедших из рекламы; часы в ₽ не входят') },
    { key: 'po', label: 'Пользователь из офлайн, ₽', value: rub(a.rub_per_user_offline), dim: a.rub_per_user_offline == null, hint: ex('acquisition.rub_per_user_offline') },
    { key: 'io', label: 'Вещь из офлайн, ₽', value: rub(a.rub_per_item_offline), dim: a.rub_per_item_offline == null, hint: ex('acquisition.rub_per_item_offline', 'сравнить с ценой вещи с выезда') },
    { key: 'feed', label: 'Дошли до ленты', value: a.users_came ? `${int(a.reached_feed)} из ${int(a.users_came)} · ${pct(a.feed_share_pct)}` : '—', dim: !a.users_came, hint: ex('acquisition.feed_share_pct') },
  ]
})

const monthNow = computed<LedgerRow[]>(() => {
  const m = d.value?.month_now
  if (!m) return []
  return [
    { key: 'fixed', label: 'Постоянные', value: rub(m.fixed_rub), hint: ex('month_now.fixed_rub', 'Σ вкладки «Постоянные», годовые ÷ 12') },
    { key: 'var', label: `Фичи, ${monthLabel(d.value!.month)}`, value: rub(m.variable_rub), dim: m.variable_rub == null, hint: ex('month_now.variable_rub', 'итого расхода на фичи за месяц') },
    { key: 'total', label: 'Всего в месяц', value: rub(m.total_rub), strong: true, dim: m.total_rub == null, hint: ex('month_now.total_rub') },
    { key: 'active', label: 'Активных за месяц', value: int(m.active_users), hint: ex('month_now.active_users', 'календарный месяц по Москве, без посевных и без нас') },
    { key: 'vpa', label: 'Фичи на одного активного, ₽', value: rub(m.variable_per_active_rub), dim: m.variable_per_active_rub == null, hint: ex('month_now.variable_per_active_rub') },
    { key: 'pa', label: 'Всего на одного активного, ₽', value: rub(m.per_active_rub), dim: m.per_active_rub == null, hint: ex('month_now.per_active_rub', 'постоянные + переменные за месяц ÷ активных за месяц') },
    { key: 'share', label: 'Доля постоянных в расходе', value: pct(m.fixed_share_pct), dim: m.fixed_share_pct == null, hint: ex('month_now.fixed_share_pct', 'пока близко к 100%: продукт ещё не живёт') },
    { key: 'acq', label: 'Привлечение за месяц', value: rub(m.acq_rub), hint: ex('month_now.acq_rub') },
  ]
})

const topFeature = computed<LedgerRow[]>(() => {
  const t = d.value?.top_feature
  if (!t) return []
  return [
    { key: 'f', label: 'Фича', value: t.title, hint: ex('top_feature', `${plural(t.calls, 'вызов', 'вызова', 'вызовов')} за месяц`) },
    { key: 'r', label: 'Её расход', value: rub(t.rub) },
    { key: 's', label: 'Её доля в расходе на фичи', value: pct(t.share_pct), dim: t.share_pct == null, hint: ex('top_feature.share_pct') },
  ]
})

const forecastCols: Column[] = [
  { key: 'k', label: 'Рост' },
  { key: 'active_users', label: 'Активных', align: 'right', format: 'int' },
  { key: 'fixed_rub', label: 'Постоянные', align: 'right', format: 'rub' },
  { key: 'variable_rub', label: 'Фичи', align: 'right', format: 'rub' },
  { key: 'total_rub', label: 'Всего в месяц', align: 'right', format: 'rub' },
  { key: 'per_active_rub', label: 'На активного', align: 'right', format: 'rub' },
]
const forecastRows = computed(() => (d.value?.forecast ?? []).map((r) => ({ ...r, k: `× ${r.k}` })))

const fxCols: Column[] = [
  { key: 'title', label: 'Фича' },
  { key: 'calls', label: 'Вызовов', align: 'right', format: 'int' },
  { key: 'rub', label: 'Расход', align: 'right', format: 'rub' },
  { key: 'share_pct', label: 'Доля', align: 'right', format: 'pct' },
]
const fxRows = computed(() => d.value?.forecast_features_x10 ?? [])

const runway = computed<LedgerRow[]>(() => {
  const r = d.value?.runway
  if (!r || r.capital_rub == null) return []
  return [
    { key: 'cap', label: 'Готовы вложить всего', value: rub(r.capital_rub) },
    { key: 'burn', label: 'Всего в месяц', value: rub(r.monthly_total_rub), dim: r.monthly_total_rub == null, hint: ex('month_now.total_rub', 'постоянные + фичи за выбранный месяц') },
    { key: 'months', label: 'Месяцев при текущем расходе', value: r.runway_months == null ? '—' : num(r.runway_months, 1), strong: true, dim: r.runway_months == null, hint: ex('runway.runway_months') },
    { key: 'until', label: 'Хватит до', value: r.runway_until ? monthLabel(r.runway_until) : '—', dim: !r.runway_until, hint: ex('runway.runway_until') },
  ]
})

const hours = computed(() => d.value?.hours ?? null)
const hoursRows = computed<LedgerRow[]>(() => {
  const h = hours.value
  if (!h) return []
  return [
    { key: 'ht', label: 'Часов всего', value: num(h.hours_total, 1) },
    { key: 'ib', label: 'Вещей привезено', value: int(h.items_brought) },
    { key: 'il', label: 'Вещей выложено', value: int(h.items_listed) },
    { key: 'hd', label: 'Из них передано за 14 дней', value: int(h.handed_14d), hint: h.pending_rows ? `ещё ${plural(h.pending_rows, 'строка ждёт', 'строки ждут', 'строк ждут')} заполнения` : undefined },
    { key: 'sh', label: 'Доля переданного от выложенного', value: pct(h.handed_share_pct), dim: h.handed_share_pct == null, hint: ex('hours.handed_share_pct', `цель ${h.target_share_pct}%`) },
    { key: 'hl', label: 'Часов на выложенную', value: h.hours_per_listed == null ? '—' : num(h.hours_per_listed, 2), dim: h.hours_per_listed == null, hint: ex('hours.hours_per_listed') },
    { key: 'tg', label: `Часов на переданную при ${h.target_share_pct}%`, value: h.hours_per_handed_at_target == null ? '—' : num(h.hours_per_handed_at_target, 2), dim: h.hours_per_handed_at_target == null, hint: ex('hours.hours_per_handed_at_target', 'если бы передавалась треть выложенного') },
    { key: 'lm', label: h.last_month_with_handed ? `Часов на переданную, ${monthLabel(h.last_month_with_handed)}` : 'Часов на переданную, последний месяц', value: h.hours_per_handed_last_month == null ? '—' : num(h.hours_per_handed_last_month, 2), dim: h.hours_per_handed_last_month == null, hint: ex('hours.hours_per_handed_last_month', 'падает: хорошо, стоит: плохо') },
  ]
})

const partialNote = computed(() =>
  d.value?.partial || month.value === cur.value ? `${monthLabel(month.value)} ещё идёт: цифры неполные.` : '',
)

const ratesLine = computed(() => {
  const r = d.value?.rates
  if (!r) return ''
  const when = r.usd_rub_at ? `, ${fmtDate(r.usd_rub_at)}` : ''
  return `Ставки: код входа ${rub(r.sms_rub)} · вызов fashn ${rub(r.fashn_call_rub)} · пэкшот ${rub(r.packshot_rub)} (${r.packshot_credits} кр.) · проход модерации ≈ ${rub(r.neuro_pass_rub_est)} · доллар ${r.usd_rub.toLocaleString('ru-RU')}${NBSP}₽ (${r.usd_rub_source}${when}).`
})

// Бейдж в сайдбаре берёт то же число, что плашка, прямо из этого ответа (15 M3): второго
// запроса ради одной цифры не делаем.
watch(
  () => d.value?.hours.pending_rows,
  (n) => {
    if (typeof n === 'number') setMoneyBadge(n)
  },
)
</script>

<template>
  <div class="toolbar">
    <label class="fld">
      Месяц
      <select :value="month" @change="pickMonth(($event.target as HTMLSelectElement).value)">
        <option v-for="m in months" :key="m" :value="m">
          {{ monthLabel(m) }}{{ m === cur ? ' · идёт' : '' }}
        </option>
      </select>
    </label>
    <div class="spacer" />
    <RouterLink class="btn small" to="/money/acquisition?add=1">+ Добавить событие/трату</RouterLink>
    <RouterLink class="btn small" to="/money/hours?add=1">+ Добавить часы</RouterLink>
  </div>
  <p v-if="partialNote" class="hint partial">{{ partialNote }}</p>

  <AsyncBlock :block="summary" skeleton="kpi" :stale-label="d ? `за ${monthLabel(d.month)}` : undefined">
    <template v-if="d">
      <div v-if="d.hours.pending_rows > 0" class="plashka" role="status">
        <span>
          Часы: {{ plural(d.hours.pending_rows, 'запись ждёт', 'записи ждут', 'записей ждут') }}. Прошло
          14 дней с выкладки, впиши, сколько передалось.
        </span>
        <RouterLink class="btn small" to="/money/hours?pending=1">Заполнить →</RouterLink>
      </div>
      <div v-if="d.month_now.fixed_costs_empty" class="plashka warn" role="status">
        <span>Постоянные не заполнены: сервер, домен, подписки. Без них «всего в месяц» врёт в меньшую сторону.</span>
        <RouterLink class="btn small ghost" to="/money/fixed">Расписать →</RouterLink>
      </div>

      <StatCard
        hero
        label="Часов на одну переданную вещь"
        :value="d.hours.hours_per_handed == null ? '—' : num(d.hours.hours_per_handed, 2)"
        :tone="d.hours.hours_per_handed == null ? 'na' : undefined"
        :sub="d.hours.hours_per_handed == null ? 'пока ни одна строка «Часов» не дожила до «передано», заполни через 14 дней после выкладки' : `${num(d.hours.hours_total, 1)} ч ÷ ${int(d.hours.handed_14d)} переданных, за всё время`"
        :explain="ex('hours.hours_per_handed', 'Единственная цифра, которая решает спор про толкач. Падает от месяца к месяцу: машина заводится. Стоит: толкач.')"
        class="hero"
      />

      <div class="grid">
        <Section title="Часы: настоящая себестоимость" meta="за всё время" explain="Стоимость часа: твоя оценка. Даже при 500 ₽/час труд за два месяца стоит больше всех денег вместе.">
          <template #actions><RouterLink class="lnk" to="/money/hours">к таблице →</RouterLink></template>
          <LedgerList :rows="hoursRows" />
        </Section>

        <Section title="В месяц сейчас" :meta="monthLabel(d.month)">
          <LedgerList :rows="monthNow" />
        </Section>

        <Section title="Привлечение" meta="за всё время" explain="Реклама = VK + Telegram + другая. Офлайн = событие целиком: участие, печать, транспорт, материалы. Часы не входят в ₽ за пользователя.">
          <template #actions><RouterLink class="lnk" to="/money/acquisition">к таблице →</RouterLink></template>
          <LedgerList v-if="d.acquisition.total_rub > 0 || d.acquisition.users_came > 0" :rows="acq" />
          <p v-else class="hint">
            Ни одной строки с деньгами или людьми. Добавь событие или трату, и тут появится цена пользователя и вещи.
          </p>
          <details v-if="d.acquisition.by_channel.length" class="more">
            <summary>По каналам</summary>
            <ul class="chan">
              <li v-for="c in d.acquisition.by_channel" :key="c.channel">
                <span>{{ c.channel_title }}</span>
                <span class="num">{{ rub(c.money_rub) }} · {{ int(c.users_came) }} чел. · {{ int(c.items_brought) }} вещ. · {{ rub(c.rub_per_user) }}/чел.</span>
              </li>
            </ul>
          </details>
        </Section>

        <Section title="Самая дорогая фича" :meta="monthLabel(d.month)">
          <LedgerList v-if="topFeature.length" :rows="topFeature" />
          <p v-else class="hint">За этот месяц расхода на фичи нет, сравнивать нечего.</p>
        </Section>
      </div>

      <Section
        title="Прогноз в месяц при росте активных"
        :explain="ex('forecast', 'Постоянные + фичи на человека × людей. Постоянные не растут вместе с людьми: при ×50 сервер придётся расширить, это отдельная строка.')"
      >
        <DataTable v-if="forecastRows.length" :columns="forecastCols" :rows="forecastRows" row-key="k" dense />
        <p v-else class="hint">Прогноз строится от активных за выбранный месяц, а их пока ноль.</p>
      </Section>

      <Section title="Прогноз по фичам при росте × 10" :explain="ex('forecast_features_x10', 'На активного за выбранный месяц × активных × 10, по каждой фиче отдельно.')">
        <DataTable v-if="fxRows.length" :columns="fxCols" :rows="fxRows" row-key="key" dense />
        <p v-else class="hint">Нет данных за выбранный месяц.</p>
      </Section>
    </template>
  </AsyncBlock>

  <Section title="Срок жизни" explain="Единственная ячейка ввода на всём листе. Пустое поле значит «не задано»: срок тогда не считается.">
    <AsyncBlock :block="settings" skeleton="text">
      <form class="capital" @submit.prevent="saveCapital">
        <label class="fld grow">
          Готовы вложить всего, ₽
          <input
            v-model="capitalDraft"
            type="text"
            inputmode="numeric"
            placeholder="50 000"
            autocomplete="off"
          />
        </label>
        <button class="btn small" type="submit" :disabled="savingCapital || !capitalDirty">
          {{ savingCapital ? 'Сохраняем…' : 'Сохранить' }}
        </button>
      </form>
      <LedgerList v-if="runway.length" :rows="runway" />
      <p v-else-if="settings.data?.capital_rub == null" class="hint">
        Впиши сумму, посчитаем, на сколько месяцев её хватит при текущем расходе.
      </p>
    </AsyncBlock>
  </Section>

  <p v-if="ratesLine" class="hint rates">{{ ratesLine }}</p>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: flex-end;
  gap: var(--s-3);
  flex-wrap: wrap;
  margin-bottom: var(--s-3);
}
.fld {
  display: flex;
  flex-direction: column;
  gap: var(--s-1);
  font-size: var(--t-cap);
  font-weight: 600;
  color: var(--muted);
}
.fld select,
.fld input {
  min-height: 34px;
  padding: 6px 10px;
  width: auto;
}
.fld.grow {
  flex: 1 1 200px;
}
.fld.grow input {
  width: 100%;
}
.toolbar .btn {
  text-decoration: none;
}
.partial {
  margin: calc(-1 * var(--s-1)) 0 var(--s-3);
  color: var(--warn);
}
.plashka {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--s-3);
  flex-wrap: wrap;
  padding: var(--s-3) var(--s-4);
  margin-bottom: var(--s-3);
  border-radius: var(--r-md);
  background: var(--accent-tint);
  color: var(--ink);
  font-size: var(--t-body);
  line-height: 1.45;
}
.plashka.warn {
  background: var(--warn-tint);
}
.plashka .btn {
  text-decoration: none;
  flex: none;
}
.hero {
  margin-bottom: var(--s-4);
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
  gap: var(--s-4);
  margin-bottom: var(--s-4);
}
.lnk {
  font-size: var(--t-sm);
  font-weight: 600;
  text-decoration: none;
}
.more {
  margin-top: var(--s-3);
  font-size: var(--t-sm);
}
.more summary {
  cursor: pointer;
  color: var(--primary-deep);
  font-weight: 600;
}
.chan {
  list-style: none;
  margin: var(--s-2) 0 0;
  padding: 0;
  display: grid;
  gap: var(--s-1);
}
.chan li {
  display: flex;
  justify-content: space-between;
  gap: var(--s-3);
  flex-wrap: wrap;
}
.chan .num {
  color: var(--muted);
}
.capital {
  display: flex;
  align-items: flex-end;
  gap: var(--s-3);
  flex-wrap: wrap;
  margin-bottom: var(--s-3);
}
.rates {
  margin-top: var(--s-4);
}
:deep(.section + .section) {
  margin-top: var(--s-4);
}
@media (max-width: 720px) {
  .grid {
    grid-template-columns: 1fr;
  }
  .toolbar .btn {
    flex: 1 1 auto;
  }
  /* Тач-таргет (15 H5): селектор месяца и поле «готовы вложить» — 44px на телефоне. */
  .fld select,
  .fld input {
    min-height: 44px;
  }
}
</style>
