<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { getAudience, getBotFunnel, getFunnels, getLiquidity, getSummary } from '../api/analytics'
import LineChart from '../components/charts/LineChart.vue'
import FunnelBars from '../components/charts/FunnelBars.vue'
import { toast } from '../stores/toast'
import type {
  AnalyticsAudience,
  AnalyticsFunnels,
  AnalyticsSummary,
  BotFunnel,
  LiquidityRow,
} from '../types'

// D-60: дашборд. Порядок блоков — PM-гейт: ликвидность (метрика №1) первой, потом воронки,
// SMS/лента — агрегатные ratio (не entity-joined воронки — визуально отдельным блоком), DAU.
// Owner 2026-08-12: + блок «Люди» (регистрации), + «Гардероб и примерка» (адопция), + пояснялка
// под каждой цифрой — страница обязана читаться без словаря.
const summary = ref<AnalyticsSummary | null>(null)
const funnels = ref<AnalyticsFunnels | null>(null)
const liquidity = ref<LiquidityRow[]>([])
const audience = ref<AnalyticsAudience | null>(null)
const bot = ref<BotFunnel | null>(null)
const loading = ref(true)

onMounted(async () => {
  try {
    ;[summary.value, funnels.value, liquidity.value, audience.value, bot.value] =
      await Promise.all([getSummary(), getFunnels(), getLiquidity(), getAudience(), getBotFunnel()])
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

const botWindows = computed(() =>
  bot.value
    ? [
        { label: '7д', win: bot.value.window_7d },
        { label: '14д', win: bot.value.window_14d },
        { label: 'всего', win: bot.value.window_all },
      ]
    : [],
)
function codeStage(key: string): number {
  return bot.value?.login_codes_14d.stages.find((s) => s.key === key)?.count ?? 0
}

const dauPoints = computed(
  () => summary.value?.dau_series.map((d) => ({ day: d.day, value: d.count })) ?? [],
)
const regPoints = computed(
  () => audience.value?.users_series.map((d) => ({ day: d.day, value: d.count })) ?? [],
)

function ratioPct(num: number, den: number): string {
  return den ? `${Math.round((num / den) * 100)}%` : '—'
}
</script>

<template>
  <div class="page-head">
    <h1>Аналитика</h1>
    <RouterLink class="btn ghost link" to="/analytics/looks">Образы дня →</RouterLink>
    <RouterLink class="btn ghost link" to="/analytics/money">Деньги →</RouterLink>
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
        <p class="hint">
          Метрика №1. Из вещей, прошедших модерацию за последние 14 дней — какая доля нашла
          нового хозяина в первые 72 часа. Зелёная от 60%, красная ниже 40%.
        </p>
      </div>
      <div class="card kpi">
        <div class="kpi-label">DAU сегодня</div>
        <div class="kpi-value">{{ summary.dau_today }}</div>
        <div class="muted">вчера {{ summary.dau_yesterday }} · за 7 дней {{ summary.wau_7d }}</div>
        <p class="hint">
          Сколько разных людей сегодня сделали хоть одно действие: свайп, загрузка вещи,
          сообщение, сделка. Просто открыть приложение — не считается. Посевные аккаунты
          исключены.
        </p>
      </div>
      <div class="card kpi">
        <div class="kpi-label">Свайпы · 7 дней</div>
        <div class="kpi-value">{{ summary.swipes_7d_take + summary.swipes_7d_skip }}</div>
        <div class="muted">
          беру {{ summary.swipes_7d_take }} · мимо {{ summary.swipes_7d_skip }}
        </div>
        <p class="hint">
          Движения в ленте за 7 дней: «беру» — свайп вправо (заявка + холд баллов), «мимо» —
          влево.
        </p>
      </div>
      <div class="card kpi">
        <div class="kpi-label">Сделки · 7 дней</div>
        <div class="kpi-value">{{ summary.deals_7d_completed }}</div>
        <div class="muted">
          заявок {{ summary.deals_7d_requested }} · принято {{ summary.deals_7d_accepted }} ·
          загрузок {{ summary.items_7d_uploaded }}
        </div>
        <p class="hint">
          Крупная цифра — вещи, реально переданные из рук в руки за 7 дней. Рядом — сколько
          было заявок «Хочу забрать» и сколько из них хозяйки приняли.
        </p>
      </div>
    </div>

    <!-- Люди: регистрации (owner 2026-08-12: «не понимаю, сколько юзеров зарегалось») -->
    <template v-if="audience">
      <div class="kpi-row">
        <div class="card kpi hero-kpi">
          <div class="kpi-label">Всего пользователей</div>
          <div class="kpi-value">{{ audience.users_total }}</div>
          <div class="muted">
            новых за 7 дней {{ audience.users_new_7d }} · сегодня {{ audience.users_new_today }}
          </div>
          <p class="hint">
            Живые обычные аккаунты за всё время. Не считаются: наши посевные, модераторы,
            удалённые и демо-аккаунт для ревью Apple. Регистрация = первый вход по SMS.
          </p>
        </div>
        <div class="card kpi wide">
          <div class="kpi-label">Регистрации по дням · 14 дней</div>
          <LineChart :points="regPoints" />
          <p class="hint">Сколько новых людей пришло каждый день, время московское.</p>
        </div>
        <div class="card kpi">
          <div class="kpi-label">Платформы</div>
          <div class="platform-rows">
            <div v-for="row in audience.platform_breakdown" :key="row.platform ?? 'null'" class="platform-row">
              <span>{{ row.platform === 'ios' ? 'iPhone' : row.platform === 'android' ? 'Android' : 'неизвестно' }}</span>
              <b>{{ row.users_total }}</b>
            </div>
          </div>
          <p class="hint">
            По последней активности приложения. «Неизвестно» — юзер ещё не прислал ни одной
            телеметрии после выката этой метрики; бакет рассосётся сам за несколько дней.
          </p>
        </div>
      </div>

      <!-- Гардероб и примерка: адопция фич (owner: «сколько воспользовались примеркой и луком») -->
      <div class="card block">
        <h2>Гардероб и примерка <span class="muted tz">за всё время</span></h2>
        <div class="ratio-row">
          <div class="ratio">
            <div class="kpi-label">Примерка вещи</div>
            <div class="ratio-value">{{ audience.tryon_item_users }} чел</div>
            <div class="muted">{{ audience.tryon_item_total }} примерок</div>
          </div>
          <div class="ratio">
            <div class="kpi-label">Примерка образа</div>
            <div class="ratio-value">{{ audience.tryon_look_users }} чел</div>
            <div class="muted">{{ audience.tryon_look_total }} образов с результатом</div>
          </div>
          <div class="ratio">
            <div class="kpi-label">Гардероб</div>
            <div class="ratio-value">{{ audience.wardrobe_users }} чел</div>
            <div class="muted">{{ audience.wardrobe_items_total }} вещей добавлено</div>
          </div>
          <div class="ratio">
            <div class="kpi-label">Собрали образ</div>
            <div class="ratio-value">{{ audience.look_users }} чел</div>
            <div class="muted">{{ audience.looks_total }} образов</div>
          </div>
          <div class="ratio">
            <div class="kpi-label">Платили за примерки</div>
            <div class="ratio-value">{{ audience.tryon_paid_users }} чел</div>
            <div class="muted">купили хотя бы один пакет</div>
          </div>
        </div>
        <p class="hint">
          «Чел» — сколько разных людей попробовали фичу хотя бы раз за всё время (посевные и
          демо не считаются). Примерка вещи — кнопка «Примерить» на карточке вещи, включая
          бесплатные welcome-примерки. Примерка образа — из гардероба, первая бесплатная.
          Неудавшиеся примерки с возвратом единицы в счёт не идут.
        </p>
      </div>

      <!-- Откуда пришли: UTM-мост «клик на лендинге → регистрация» (owner 2026-08-12) -->
      <div class="card block">
        <h2>Откуда пришли <span class="muted tz">клики за 14 дн · регистрации за всё время</span></h2>
        <div class="cohort-scroll">
          <table class="table">
            <thead>
              <tr>
                <th>Источник</th>
                <th>Кампания</th>
                <th>Метка</th>
                <th>Клики «скачать»</th>
                <th>Регистраций</th>
                <th>за 14 дн</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(r, i) in audience.acquisition" :key="i">
                <td><strong>{{ r.source ?? 'без метки' }}</strong></td>
                <td>{{ r.campaign ?? '—' }}</td>
                <td>{{ r.content ?? '—' }}</td>
                <td>{{ r.clicks_14d }}</td>
                <td><strong>{{ r.users_total }}</strong></td>
                <td>{{ r.users_14d }}</td>
              </tr>
              <tr>
                <td class="muted" colspan="4">не удалось опознать источник</td>
                <td><strong>{{ audience.users_unattributed }}</strong></td>
                <td class="muted">—</td>
              </tr>
              <tr v-if="!audience.acquisition.length">
                <td class="muted" colspan="6">Кликов с метками пока нет.</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="hint">
          Как это работает: клик «Скачать» (или скан QR) на лендинге записывается с UTM-метками
          и хэшем IP; когда человек регистрируется в приложении, ищем его IP среди кликов за
          последние 72 часа — совпало, значит источник его. Атрибуция ПРИМЕРНАЯ: если несколько
          человек сидят за одним IP оператора, возможны ошибки. «Без метки» — клик с лендинга
          без UTM (пришёл сам: закладка, прямой заход, поиск без рекламы). «Не удалось опознать» —
          зарегистрировался, но клика с его IP не нашли (например, поставил APK по прямой ссылке
          от знакомых, или между кликом и регистрацией прошло больше 72 часов).
        </p>
      </div>
    </template>

    <!-- Бот: платёжная воронка (owner 2026-08-27: «сколько видят просьбу оплатить и почему
         не видят») + доставка кодов входа + подключения. Нуджи и коды — РАЗДЕЛЬНО (BA-гейт):
         разные знаменатели и разные инциденты. -->
    <template v-if="bot">
      <div class="card block">
        <h2>Бот · просьбы оплатить <span class="muted tz">7 дней / 14 дней / всё время</span></h2>
        <table class="bot-table">
          <thead>
            <tr>
              <th></th>
              <th v-for="w in botWindows" :key="w.label">{{ w.label }}</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Попыток всего</td>
              <td v-for="w in botWindows" :key="w.label"><b>{{ w.win.attempts_total }}</b></td>
            </tr>
            <tr v-for="(stage, i) in bot.window_all.by_outcome" :key="stage.key" :class="{ good: stage.key === 'sent' }">
              <td>{{ stage.label }}</td>
              <td v-for="w in botWindows" :key="w.label">{{ w.win.by_outcome[i].count }}</td>
            </tr>
          </tbody>
        </table>
        <p class="hint">
          Попытка = юзер упёрся в пустой баланс. «Бот не подключен» — главное узкое место: этим
          людям просьбу оплатить показать некуда. «Доставлено» — сообщение реально ушло в Telegram.
        </p>
        <div class="ratio-row">
          <div class="ratio">
            <div class="ratio-label">Подключили бота</div>
            <div class="ratio-value">{{ bot.connected.active }} чел</div>
            <div class="muted">
              заблокировали {{ bot.connected.blocked }} · отвязались {{ bot.connected.disabled }} ·
              всего юзеров {{ bot.connected.users_total }}
            </div>
          </div>
          <div class="ratio">
            <div class="ratio-label">Коды входа · 14 дней</div>
            <div class="ratio-value">
              {{ codeStage('delivered') }} из {{ codeStage('issued') }}
            </div>
            <div class="muted">доставлено из выданных тикетов</div>
          </div>
        </div>
      </div>
    </template>

    <!-- Тренд ликвидности + DAU -->
    <div class="two-col">
      <div class="card block">
        <h2>Ликвидность по дням активации <span class="muted tz">UTC-когорты</span></h2>
        <LineChart :points="liqTrend" suffix="%" stroke="var(--give-deep)" />
        <p class="hint">
          Каждая точка — вещи, прошедшие модерацию в этот день: какой % из них ушёл за 72 часа.
          Дни здесь по UTC (это исторический формат метрики №1), поэтому на стыке суток может
          чуть расходиться с карточкой сверху.
        </p>
      </div>
      <div class="card block">
        <h2>DAU <span class="muted tz">{{ summary.tz }}</span></h2>
        <LineChart :points="dauPoints" />
        <p class="hint">Активные люди по дням за 14 дней (что считается действием — см. карточку «DAU сегодня»).</p>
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
      <p class="hint">
        Строка — город, столбец — день, когда вещь прошла модерацию. В клетке: процент вещей
        этого дня, ушедших за 72 часа, и «сколько из скольких». Точка = день без активаций.
      </p>
    </div>

    <!-- Воронки (entity-joined — честный dropoff) -->
    <div class="two-col">
      <div class="card block">
        <h2>Вещь: загрузка → вердикт <span class="muted tz">{{ funnels.days }} дн · по item_id</span></h2>
        <FunnelBars :stages="funnels.items" bar-color="var(--accent-deep)" />
        <p class="hint">
          Судьба загруженных вещей: сколько прошло нейромодерацию в ленту, сколько отклонено,
          сколько ушло на ручную проверку. Считается по конкретным вещам, поэтому проценты
          честные.
        </p>
      </div>
      <div class="card block">
        <h2>Сделка: заявка → передача <span class="muted tz">{{ funnels.days }} дн · по deal_id</span></h2>
        <FunnelBars :stages="funnels.deals" bar-color="var(--give-deep)" />
        <div class="attrition">
          <span v-for="s in funnels.deals_attrition" :key="s.key" class="badge">
            {{ s.label }}: {{ s.count }}
          </span>
        </div>
        <p class="hint">
          Путь заявки: «Хочу забрать» → хозяйка согласилась → вещь передана. Плашки ниже —
          почему сделки отвалились (отказ хозяйки, отмена или таймаут, спор).
        </p>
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
      <p class="hint">
        Это НЕ воронки: числитель и знаменатель между собой не связаны (SMS-отправка не
        привязана к конкретному входу, «открытие ленты» — страница из многих вещей). Грубый
        ориентир «в какую сторону движется», а не точный процент.
      </p>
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
/* Пояснялка (owner 2026-08-12): всегда видима, не тултип — страница читается без словаря. */
.hint {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--line);
  font-size: 12px;
  line-height: 1.5;
  color: var(--muted);
  max-width: 68ch;
}
.kpi.wide {
  grid-column: span 2;
}
@media (max-width: 720px) {
  .kpi.wide {
    grid-column: auto;
  }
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

.platform-rows { display: grid; gap: 0.35rem; margin-top: 0.3rem; }
.platform-row { display: flex; justify-content: space-between; font-size: 0.95rem; }
.bot-table { width: 100%; border-collapse: collapse; margin-top: 0.6rem; font-size: 0.92rem; }
.bot-table th, .bot-table td { text-align: right; padding: 0.3rem 0.6rem; border-bottom: 1px solid var(--line); }
.bot-table th:first-child, .bot-table td:first-child { text-align: left; }
.bot-table tr.good td { color: var(--ok, #1a7f37); font-weight: 600; }
</style>
