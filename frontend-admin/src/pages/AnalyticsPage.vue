<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { getFunnels, getLiquidity, getSummary } from '../api/analytics'
import LineChart from '../components/charts/LineChart.vue'
import FunnelBars from '../components/charts/FunnelBars.vue'
import { toast } from '../stores/toast'
import type { AnalyticsFunnels, AnalyticsSummary, LiquidityRow } from '../types'

// D-60: дашборд. Порядок блоков — PM-гейт: ликвидность (метрика №1) первой, потом воронки,
// SMS/лента — агрегатные ratio (не entity-joined воронки — визуально отдельным блоком), DAU.
const summary = ref<AnalyticsSummary | null>(null)
const funnels = ref<AnalyticsFunnels | null>(null)
const liquidity = ref<LiquidityRow[]>([])
const loading = ref(true)

onMounted(async () => {
  try {
    ;[summary.value, funnels.value, liquidity.value] = await Promise.all([
      getSummary(),
      getFunnels(),
      getLiquidity(),
    ])
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
})

// Пороги PM: ≥60 зелёная · 40–60 жёлтая · <40 красная.
const liqClass = computed(() => {
  const p = summary.value?.liquidity_14d_pct
  if (p == null) return 'na'
  return p >= 60 ? 'good' : p >= 40 ? 'warn' : 'bad'
})

// Тренд ликвидности по дням: агрегируем когорты по cohort_day поверх городов.
const liqTrend = computed(() => {
  const byDay = new Map<string, { act: number; done: number }>()
  for (const r of liquidity.value) {
    const d = byDay.get(r.cohort_day) ?? { act: 0, done: 0 }
    d.act += r.items_activated
    d.done += r.handed_over_72h
    byDay.set(r.cohort_day, d)
  }
  return [...byDay.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([day, d]) => ({ day, value: d.act ? Math.round((d.done / d.act) * 100) : 0 }))
})

// Когортная таблица: город × день (свежие дни слева не нужны — как в SQL, новые сверху).
const cities = computed(() => [...new Set(liquidity.value.map((r) => r.city ?? '—'))])
const cohortDays = computed(() =>
  [...new Set(liquidity.value.map((r) => r.cohort_day))].sort().reverse(),
)
function cohortCell(city: string, day: string): LiquidityRow | undefined {
  return liquidity.value.find((r) => (r.city ?? '—') === city && r.cohort_day === day)
}

const dauPoints = computed(
  () => summary.value?.dau_series.map((d) => ({ day: d.day, value: d.count })) ?? [],
)

function ratioPct(num: number, den: number): string {
  return den ? `${Math.round((num / den) * 100)}%` : '—'
}
</script>

<template>
  <div class="page-head">
    <h1>Аналитика</h1>
    <RouterLink class="btn ghost link" to="/analytics/events">Сырые события →</RouterLink>
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <template v-else-if="summary && funnels">
    <!-- KPI-ряд: метрика №1 крупно + активность -->
    <div class="kpi-row">
      <div class="card kpi hero-kpi" :class="liqClass">
        <div class="kpi-label">Ликвидность 72ч · 14 дней</div>
        <div class="kpi-value">
          {{ summary.liquidity_14d_pct != null ? `${summary.liquidity_14d_pct}%` : '—' }}
        </div>
        <div class="muted">
          {{ summary.liquidity_14d_handed_over_72h }} из {{ summary.liquidity_14d_activated }}
          вещей нашли дом за 72ч
        </div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">DAU сегодня</div>
        <div class="kpi-value">{{ summary.dau_today }}</div>
        <div class="muted">вчера {{ summary.dau_yesterday }} · за 7 дней {{ summary.wau_7d }}</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">Свайпы · 7 дней</div>
        <div class="kpi-value">{{ summary.swipes_7d_take + summary.swipes_7d_skip }}</div>
        <div class="muted">
          беру {{ summary.swipes_7d_take }} · мимо {{ summary.swipes_7d_skip }}
        </div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">Сделки · 7 дней</div>
        <div class="kpi-value">{{ summary.deals_7d_completed }}</div>
        <div class="muted">
          заявок {{ summary.deals_7d_requested }} · принято {{ summary.deals_7d_accepted }} ·
          загрузок {{ summary.items_7d_uploaded }}
        </div>
      </div>
    </div>

    <!-- Тренд ликвидности + DAU -->
    <div class="two-col">
      <div class="card block">
        <h2>Ликвидность по дням активации <span class="muted tz">UTC-когорты</span></h2>
        <LineChart :points="liqTrend" suffix="%" stroke="var(--give-deep)" />
      </div>
      <div class="card block">
        <h2>DAU <span class="muted tz">{{ summary.tz }}</span></h2>
        <LineChart :points="dauPoints" />
      </div>
    </div>

    <!-- Когорты город × день -->
    <div class="card block">
      <h2>Когорты 72ч: город × день активации</h2>
      <div class="cohort-scroll">
        <table class="table cohort">
          <thead>
            <tr>
              <th>Город</th>
              <th v-for="d in cohortDays" :key="d">{{ d.slice(5) }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="c in cities" :key="c">
              <td><strong>{{ c }}</strong></td>
              <td v-for="d in cohortDays" :key="d">
                <template v-if="cohortCell(c, d)">
                  <span
                    class="pct"
                    :class="{
                      good: (cohortCell(c, d)!.liquidity_pct ?? 0) >= 60,
                      bad: (cohortCell(c, d)!.liquidity_pct ?? 100) < 40,
                    }"
                  >
                    {{ cohortCell(c, d)!.liquidity_pct ?? '·' }}{{ cohortCell(c, d)!.liquidity_pct != null ? '%' : '' }}
                  </span>
                  <span class="muted frac">
                    {{ cohortCell(c, d)!.handed_over_72h }}/{{ cohortCell(c, d)!.items_activated }}
                  </span>
                </template>
                <span v-else class="muted">·</span>
              </td>
            </tr>
            <tr v-if="!cities.length">
              <td class="muted" colspan="99">Активаций за 14 дней пока нет.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Воронки (entity-joined — честный dropoff) -->
    <div class="two-col">
      <div class="card block">
        <h2>Вещь: загрузка → вердикт <span class="muted tz">{{ funnels.days }} дн · по item_id</span></h2>
        <FunnelBars :stages="funnels.items" bar-color="var(--accent-deep)" />
      </div>
      <div class="card block">
        <h2>Сделка: заявка → передача <span class="muted tz">{{ funnels.days }} дн · по deal_id</span></h2>
        <FunnelBars :stages="funnels.deals" bar-color="var(--give-deep)" />
        <div class="attrition">
          <span v-for="s in funnels.deals_attrition" :key="s.key" class="badge">
            {{ s.label }}: {{ s.count }}
          </span>
        </div>
      </div>
    </div>

    <!-- Агрегатные ratio: НЕ воронки (нет per-record джойна — BA) -->
    <div class="card block">
      <h2>Конверсии-ratio <span class="muted tz">агрегаты за {{ funnels.days }} дн, без per-record связи</span></h2>
      <div class="ratio-row">
        <div class="ratio">
          <div class="kpi-label">SMS → вход</div>
          <div class="ratio-value">{{ ratioPct(funnels.sms_verified, funnels.sms_sent) }}</div>
          <div class="muted">{{ funnels.sms_verified }} из {{ funnels.sms_sent }} отправок</div>
        </div>
        <div class="ratio">
          <div class="kpi-label">Лента → свайп «беру»</div>
          <div class="ratio-value">{{ ratioPct(funnels.swipe_right, funnels.feed_loaded) }}</div>
          <div class="muted">
            {{ funnels.swipe_right }} свайпов на {{ funnels.feed_loaded }} открытий ленты
          </div>
        </div>
      </div>
    </div>
  </template>
  <div v-else class="card empty">Не удалось загрузить аналитику. Обнови страницу.</div>
</template>

<style scoped>
.link {
  text-decoration: none;
}
.kpi-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 14px;
  margin-bottom: 18px;
}
.kpi {
  padding: 16px 18px;
}
.kpi-label {
  font-size: 12px;
  font-weight: 700;
  color: var(--muted);
  margin-bottom: 6px;
}
.kpi-value {
  font-family: var(--font-display);
  font-size: 34px;
  line-height: 1.1;
  letter-spacing: -0.5px;
  margin-bottom: 4px;
}
/* Пороговая подсветка метрики №1 (PM: ≥60 / 40–60 / <40) */
.hero-kpi.good .kpi-value {
  color: var(--give-deep);
}
.hero-kpi.warn .kpi-value {
  color: var(--accent-deep);
}
.hero-kpi.bad .kpi-value {
  color: var(--danger);
}
.two-col {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
  gap: 14px;
  margin-bottom: 18px;
}
.block {
  padding: 16px 18px;
}
.block h2 {
  font-size: 16px;
  margin-bottom: 12px;
}
.tz {
  font-size: 12px;
  font-weight: 400;
}
.cohort-scroll {
  overflow-x: auto;
}
.cohort td,
.cohort th {
  white-space: nowrap;
  text-align: center;
}
.cohort td:first-child,
.cohort th:first-child {
  text-align: left;
}
.pct {
  font-weight: 700;
}
.pct.good {
  color: var(--give-deep);
}
.pct.bad {
  color: var(--danger);
}
.frac {
  display: block;
  font-size: 11px;
}
.attrition {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 12px;
}
.ratio-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 14px;
}
.ratio-value {
  font-family: var(--font-display);
  font-size: 26px;
  letter-spacing: -0.4px;
  margin: 2px 0;
}
.card.block:last-of-type {
  margin-bottom: 24px;
}
</style>
