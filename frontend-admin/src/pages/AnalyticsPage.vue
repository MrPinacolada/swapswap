<script setup lang="ts">
import { computed, onMounted } from 'vue'

import { getAudience, getBotFunnel, getFunnels, getLiquidity, getSummary } from '../api/analytics'
import FunnelBars from '../components/charts/FunnelBars.vue'
import LineChart from '../components/charts/LineChart.vue'
import {
  ANALYTICS_SUBNAV,
  AsyncBlock,
  DataTable,
  PageHeader,
  Section,
  StatCard,
  SubNav,
  loadAll,
  useBlock,
} from '../components/ui'
import type { Column, Tone } from '../components/ui'
import { fmtDate, int } from '../lib/format'
import type { AnalyticsAcquisitionRow, AppVersionRow, LiquidityRow } from '../types'

// D-60: дашборд. Порядок блоков — PM-гейт: ликвидность (метрика №1) первой, потом воронки,
// SMS/лента — агрегатные ratio (не entity-joined воронки — визуально отдельным блоком), DAU.
// Owner 2026-08-12: + блок «Люди» (регистрации), + «Гардероб и примерка» (адопция), + пояснялка
// под каждой цифрой — страница обязана читаться без словаря.
// 2026-09-07: пять эндпоинтов грузятся НЕЗАВИСИМО (useBlock) — падение одного больше не
// гасит страницу целиком; у каждого блока свой скелет, своя ошибка и своё «Повторить».
const summary = useBlock(getSummary)
const funnels = useBlock(() => getFunnels())
const liquidity = useBlock(getLiquidity)
const audience = useBlock(getAudience)
const bot = useBlock(getBotFunnel)

onMounted(() => {
  void loadAll(summary, funnels, liquidity, audience, bot)
})

// Пороги PM: ≥60 зелёная · 40–60 жёлтая · <40 красная.
const liqTone = computed<Tone>(() => {
  const p = summary.data?.liquidity_14d_pct
  if (p == null) return 'na'
  return p >= 60 ? 'ok' : p >= 40 ? 'warn' : 'bad'
})

// Тренд ликвидности по дням: агрегируем когорты по cohort_day поверх городов.
const liqTrend = computed(() => {
  const byDay = new Map<string, { act: number; done: number }>()
  for (const r of liquidity.data ?? []) {
    const d = byDay.get(r.cohort_day) ?? { act: 0, done: 0 }
    d.act += r.items_activated
    d.done += r.handed_over_72h
    byDay.set(r.cohort_day, d)
  }
  return [...byDay.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([day, d]) => ({ day, value: d.act ? Math.round((d.done / d.act) * 100) : 0 }))
})

// Когортная таблица: город × день (новые дни сверху → слева, как в SQL).
const cohortDays = computed(() =>
  [...new Set((liquidity.data ?? []).map((r) => r.cohort_day))].sort().reverse(),
)
const cohortColumns = computed<Column[]>(() => [
  { key: 'city', label: 'Город', nowrap: true },
  ...cohortDays.value.map((d) => ({ key: d, label: d.slice(5), align: 'center' as const })),
])
type CohortRow = { city: string } & Record<string, LiquidityRow | string | null>
const cohortRows = computed<CohortRow[]>(() => {
  const rows = liquidity.data ?? []
  const cities = [...new Set(rows.map((r) => r.city ?? '—'))]
  return cities.map((city) => {
    const row: CohortRow = { city }
    for (const d of cohortDays.value)
      row[d] = rows.find((r) => (r.city ?? '—') === city && r.cohort_day === d) ?? null
    return row
  })
})
function cohortTone(cell: LiquidityRow): Tone | undefined {
  if (cell.liquidity_pct == null) return undefined
  return cell.liquidity_pct >= 60 ? 'ok' : cell.liquidity_pct < 40 ? 'bad' : undefined
}

// «Откуда пришли»: обычные строки + строка «не удалось опознать» тем же контрактом.
type AcqRow = AnalyticsAcquisitionRow & { unattributed?: boolean }
const acquisitionRows = computed<AcqRow[]>(() => {
  const a = audience.data
  if (!a) return []
  return [
    ...a.acquisition,
    {
      source: 'не удалось опознать источник',
      medium: null,
      campaign: null,
      content: null,
      clicks_14d: 0,
      users_total: a.users_unattributed,
      users_14d: 0,
      unattributed: true,
    },
  ]
})
// Окно кликов подписывается тем, что реально есть в базе (`clicks_window_days`), а не числом из
// имени поля: `clicks_14d` считается по 14 дням, но сами клики живут короче (сегодня 7), и
// подпись «14д» обещала окно, которого нет. Пока число не приехало, окно не называем вовсе.
function clicksLabel(days: number | undefined): string {
  return days != null ? `Клики «скачать», ≤${days} дн.` : 'Клики «скачать»'
}
const acqColumns = computed<Column[]>(() => [
  { key: 'source', label: 'Источник' },
  { key: 'campaign', label: 'Кампания' },
  { key: 'content', label: 'Метка' },
  {
    key: 'clicks_14d',
    label: clicksLabel(audience.data?.clicks_window_days),
    align: 'right',
    format: 'int',
  },
  { key: 'users_total', label: 'Регистраций', align: 'right', format: 'int' },
  { key: 'users_14d', label: 'за 14 дн', align: 'right', format: 'int' },
])

// Топ фраз (P2.5): отдельная таблица, а не колонка в «Откуда пришли». Окно кликов у них общее,
// поэтому подпись берётся той же функцией: разъедься они, владелец сравнивал бы разные окна.
const termColumns = computed<Column[]>(() => [
  { key: 'term', label: 'Фраза' },
  {
    key: 'clicks_14d',
    label: clicksLabel(audience.data?.clicks_window_days),
    align: 'right',
    format: 'int',
  },
  { key: 'users_14d', label: 'Регистраций за 14 дн', align: 'right', format: 'int' },
])

// Бот: подключения и коды входа. Нуджи «купи ещё» — в «Платных функциях» (D-160).
function codeStage(key: string): number {
  return bot.data?.login_codes_14d.stages.find((s) => s.key === key)?.count ?? 0
}

const dauPoints = computed(
  () => summary.data?.dau_series.map((d) => ({ day: d.day, value: d.count })) ?? [],
)
const regPoints = computed(
  () => audience.data?.users_series.map((d) => ({ day: d.day, value: d.count })) ?? [],
)

// D-161: кто на какой сборке и OTA. Строки и порядок — с бэка, здесь только подписи.
const versionColumns: Column[] = [
  { key: 'platform', label: 'Платформа' },
  { key: 'app_version', label: 'Сборка' },
  { key: 'update_id', label: 'Бандл поверх сборки' },
  { key: 'users_total', label: 'Людей', align: 'right', format: 'int' },
  // Шаг 3а: «открывали» и «активные» разные числа. Открыть приложение не действие.
  { key: 'opened_7d', label: 'Открывали за 7 дн', align: 'right', format: 'int' },
  { key: 'active_7d', label: 'Активных за 7 дн', align: 'right', format: 'int' },
]
function bundleLabel(r: AppVersionRow): string {
  if (!r.app_version) return '—'
  if (!r.update_id) return 'встроенный, без OTA'
  const when = r.update_created_at ? ` от ${fmtDate(r.update_created_at)}` : ''
  return `OTA ${r.update_id.slice(0, 8)}${when}`
}

function platformName(p: string | null): string {
  return p === 'ios' ? 'iPhone' : p === 'android' ? 'Android' : 'неизвестно'
}
function ratioPct(num: number, den: number): string {
  return den ? `${Math.round((num / den) * 100)}%` : '—'
}
</script>

<template>
  <PageHeader title="Аналитика" subtitle="Ликвидность, люди, воронки. Посевные аккаунты везде исключены.">
    <template #actions><SubNav :items="ANALYTICS_SUBNAV" /></template>
  </PageHeader>

  <div class="page-body">
    <!-- KPI-ряд: метрика №1 крупно + активность -->
    <AsyncBlock :block="summary" skeleton="kpi">
      <div v-if="summary.data" class="kpi-row">
        <StatCard
          hero
          label="Ликвидность 72ч · 14 дней"
          :value="summary.data.liquidity_14d_pct != null ? `${summary.data.liquidity_14d_pct}%` : '—'"
          :tone="liqTone"
          :sub="`${summary.data.liquidity_14d_handed_over_72h} из ${summary.data.liquidity_14d_activated} вещей нашли дом за 72ч`"
          explain="Метрика №1. Из вещей, прошедших модерацию за последние 14 дней — какая доля нашла нового хозяина в первые 72 часа. Зелёная от 60%, красная ниже 40%."
        />
        <StatCard
          label="DAU сегодня"
          :value="int(summary.data.dau_today)"
          :sub="`вчера ${summary.data.dau_yesterday} · за 7 дней ${summary.data.wau_7d}`"
          explain="Сколько разных людей сегодня по Москве сделали хотя бы одно действие. Shop: свайпы и сердечки, поиск, уход в магазин, товар в шкаф. Даром: свайпы и сердечки, выложить вещь, заявка, шаги сделки, чат. Гардероб: добавить вещь, собрать образ. И примерка. Не действие: открыть приложение, показы экранов, пуши, автоподбор образа дня. Не считаем посевные аккаунты, учётки CRM, номера команды, модераторов и демо-аккаунт. «За 7 дней»: 7 московских суток, включая сегодня."
        />
        <!-- Шаг 3а: Shop и Даром раздельно, окна московскими сутками. Kids внутри Shop: в журнале
             решений Shop разбивки по лентам нет. -->
        <StatCard
          label="Свайпы · 7 дней"
          :value="int(summary.data.shop_swipes_7d_heart + summary.data.shop_swipes_7d_skip + summary.data.swipes_7d_take + summary.data.swipes_7d_skip)"
          explain="Решения по карточке за 7 московских суток, включая сегодня. Вправо в Shop: сердечко, товар в сохранённом. Вправо в Даром: закладка, баллы не замораживаются. Влево: пропуск. Kids входит в Shop и отдельно не выделяется."
        >
          <template #sub>
            Shop: вправо {{ int(summary.data.shop_swipes_7d_heart) }} · влево {{ int(summary.data.shop_swipes_7d_skip) }}<br />
            Даром: вправо {{ int(summary.data.swipes_7d_take) }} · влево {{ int(summary.data.swipes_7d_skip) }}
          </template>
        </StatCard>
        <StatCard
          label="Сделки · 7 дней"
          :value="int(summary.data.deals_7d_completed)"
          :sub="`заявок ${summary.data.deals_7d_requested} · принято ${summary.data.deals_7d_accepted} · загрузок ${summary.data.items_7d_uploaded}`"
          explain="Крупная цифра — вещи, реально переданные из рук в руки за 7 дней. Рядом — сколько было заявок «Хочу забрать» и сколько из них хозяйки приняли."
        />
      </div>
    </AsyncBlock>

    <!-- Люди: регистрации (owner 2026-08-12: «не понимаю, сколько юзеров зарегалось») -->
    <AsyncBlock :block="audience" skeleton="kpi">
      <template v-if="audience.data">
        <div class="kpi-row people">
          <StatCard
            label="Всего пользователей"
            :value="int(audience.data.users_total)"
            :sub="`новых за 7 дней ${audience.data.users_new_7d} · сегодня ${audience.data.users_new_today}`"
            explain="Живые обычные аккаунты за всё время. Не считаются: наши посевные, учётки CRM, номера команды, модераторы, удалённые и демо-аккаунт для ревью Apple. Регистрация = первый вход по SMS."
          />
          <StatCard wide label="Регистрации по дням · 14 дней" :value="''" explain="Сколько новых людей пришло каждый день, время московское.">
            <LineChart :points="regPoints" />
          </StatCard>
          <StatCard label="Платформы" :value="''" explain="По последней активности приложения. «Неизвестно» — юзер ещё не прислал ни одной телеметрии после выката этой метрики; бакет рассосётся сам за несколько дней.">
            <dl class="platforms">
              <template v-for="row in audience.data.platform_breakdown" :key="row.platform ?? 'null'">
                <dt>{{ platformName(row.platform) }}</dt>
                <dd>{{ int(row.users_total) }}</dd>
              </template>
            </dl>
          </StatCard>
        </div>

        <!-- D-161: «кто на какой версии апки сидит» (owner 2026-09-26) -->
        <Section
          title="Версии приложения"
          meta="по последнему заходу"
          explain="Сборка: нативная версия из стора или APK (0.1.3). Бандл: какой OTA работает поверх неё. «Встроенный» значит, что OTA не применялась: свежая установка, или обновление скачалось, но ещё не включилось. «Нет данных»: приложение ещё не присылало версию, у человека бандл старше этой метрики. «Открывали за 7 дн»: открыли приложение хотя бы раз за 7 московских суток, включая сегодня. Это отделяет тех, кто реально сидит на версии, от тех, кто перестал открывать приложение. «Активных за 7 дн»: сделали за те же 7 суток хотя бы одно действие (что это, см. «DAU сегодня»). Открыть приложение не действие, поэтому активных обычно меньше."
        >
          <DataTable
            :columns="versionColumns"
            :rows="audience.data.version_breakdown"
            :row-class="(r) => (r.app_version ? undefined : 'muted-row')"
          >
            <template #cell-platform="{ row }">{{ platformName(row.platform) }}</template>
            <template #cell-app_version="{ row }">
              <strong v-if="row.app_version">{{ row.app_version }}</strong>
              <template v-else>нет данных</template>
            </template>
            <template #cell-update_id="{ row }">{{ bundleLabel(row) }}</template>
          </DataTable>
        </Section>

        <!-- Гардероб и примерка: адопция фич (owner: «сколько воспользовались примеркой и луком») -->
        <Section
          title="Гардероб и примерка"
          meta="за всё время"
          explain="«Чел» — сколько разных людей попробовали фичу хотя бы раз за всё время (посевные и демо не считаются). Примерка вещи — кнопка «Примерить» на карточке вещи, включая бесплатные welcome-примерки. Примерка образа — из гардероба, первая бесплатная. Неудавшиеся примерки с возвратом единицы в счёт не идут."
        >
          <div class="stat-row">
            <StatCard flat label="Примерка вещи" :value="`${int(audience.data.tryon_item_users)} чел`" :sub="`${int(audience.data.tryon_item_total)} примерок`" />
            <StatCard flat label="Примерка образа" :value="`${int(audience.data.tryon_look_users)} чел`" :sub="`${int(audience.data.tryon_look_total)} образов с результатом`" />
            <StatCard flat label="Гардероб" :value="`${int(audience.data.wardrobe_users)} чел`" :sub="`${int(audience.data.wardrobe_items_total)} вещей добавлено`" />
            <StatCard flat label="Собрали образ" :value="`${int(audience.data.look_users)} чел`" :sub="`${int(audience.data.looks_total)} образов`" />
            <StatCard flat label="Платили за примерки" :value="`${int(audience.data.tryon_paid_users)} чел`" sub="купили хотя бы один пакет" />
          </div>
        </Section>

        <!-- Откуда пришли: UTM-мост «клик на лендинге → регистрация» (owner 2026-08-12) -->
        <Section
          title="Откуда пришли"
          :meta="`клики за ${audience.data.clicks_window_days} дн · регистрации за всё время`"
          explain="Как это работает: клик «Скачать» (или скан QR) на лендинге записывается с UTM-метками и хэшем IP; когда человек регистрируется в приложении, ищем его IP среди кликов за последние 72 часа — совпало, значит источник его. Атрибуция ПРИМЕРНАЯ: если несколько человек сидят за одним IP оператора, возможны ошибки. «Без метки» — клик с лендинга без UTM (пришёл сам: закладка, прямой заход, поиск без рекламы). «Не удалось опознать» — зарегистрировался, но клика с его IP не нашли (например, поставил APK по прямой ссылке от знакомых, или между кликом и регистрацией прошло больше 72 часов)."
        >
          <DataTable
            :columns="acqColumns"
            :rows="acquisitionRows"
            :row-class="(r) => (r.unattributed ? 'muted-row' : undefined)"
          >
            <template #cell-source="{ row }">
              <strong v-if="!row.unattributed">{{ row.source ?? 'без метки' }}</strong>
              <span v-else class="muted">{{ row.source }}</span>
            </template>
            <template #cell-clicks_14d="{ row }">{{ row.unattributed ? '—' : int(row.clicks_14d) }}</template>
            <template #cell-users_total="{ row }"><strong>{{ int(row.users_total) }}</strong></template>
            <template #cell-users_14d="{ row }">{{ row.unattributed ? '—' : int(row.users_14d) }}</template>
          </DataTable>
          <p v-if="!audience.data.acquisition.length" class="muted small">Кликов с метками пока нет.</p>
        </Section>

        <!-- Топ фраз (P2.5): отдельным блоком под «Откуда пришли», а не колонкой внутри него.
             С фразой в ключе группировки таблица выше распалась бы на сотни строк по одной
             регистрации, то есть перестала бы отвечать на свой вопрос. -->
        <Section
          title="Топ фраз"
          meta="топ-30 по регистрациям"
          explain="Фраза, по которой человек реально искал: Директ подставляет её в метку utm_term макросом {keyword}. Окно кликов то же, что в блоке выше, регистрации за 14 дней."
        >
          <DataTable
            :columns="termColumns"
            :rows="audience.data.acquisition_terms"
            row-key="term"
            dense
            empty="Фраз нет: в ссылках Директа не стоит utm_term."
          />
        </Section>
      </template>
    </AsyncBlock>

    <!-- Бот: подключения и доставка кодов входа. Просьбы оплатить (нуджи) с 2026-09-26 живут в
         «Платных функциях» (D-160): они только про iOS и рядом с кассой читаются честно, а здесь
         давали «0 попыток при 216 юзерах». -->
    <AsyncBlock :block="bot" skeleton="table">
      <Section
        v-if="bot.data"
        title="Бот · подключения и коды входа"
        explain="Просьбы оплатить — в разделе «Платные функции»."
      >
        <div class="stat-row">
          <StatCard
            flat
            label="Подключили бота"
            :value="`${int(bot.data.connected.active)} чел`"
            :sub="`заблокировали ${bot.data.connected.blocked} · отвязались ${bot.data.connected.disabled} · всего юзеров ${bot.data.connected.users_total}`"
          />
          <StatCard
            flat
            label="Коды входа · 14 дней"
            :value="`${codeStage('delivered')} из ${codeStage('issued')}`"
            sub="доставлено из выданных тикетов"
          />
        </div>
      </Section>
    </AsyncBlock>

    <!-- Тренд ликвидности + DAU -->
    <div class="two-col">
      <AsyncBlock :block="liquidity" skeleton="chart">
        <Section
          title="Ликвидность по дням активации"
          meta="UTC-когорты"
          explain="Каждая точка — вещи, прошедшие модерацию в этот день: какой % из них ушёл за 72 часа. Дни здесь по UTC (это исторический формат метрики №1), поэтому на стыке суток может чуть расходиться с карточкой сверху."
        >
          <LineChart :points="liqTrend" suffix="%" stroke="var(--give-deep)" />
        </Section>
      </AsyncBlock>
      <AsyncBlock :block="summary" skeleton="chart">
        <Section
          v-if="summary.data"
          title="DAU"
          :meta="summary.data.tz"
          explain="Активные люди по дням за 14 дней, сутки московские. Что считается действием и кого не считаем, см. карточку «DAU сегодня»."
        >
          <LineChart :points="dauPoints" />
        </Section>
      </AsyncBlock>
    </div>

    <!-- Когорты город × день -->
    <AsyncBlock :block="liquidity" skeleton="table">
      <Section
        title="Когорты 72ч: город × день активации"
        explain="Строка — город, столбец — день, когда вещь прошла модерацию. В клетке: процент вещей этого дня, ушедших за 72 часа, и «сколько из скольких». Точка = день без активаций."
      >
        <DataTable :columns="cohortColumns" :rows="cohortRows" dense empty="Активаций за 14 дней пока нет.">
          <template #cell="{ column, value }">
            <strong v-if="column.key === 'city'">{{ value }}</strong>
            <template v-else-if="value && typeof value === 'object'">
              <span class="pct" :class="cohortTone(value as LiquidityRow)">
                {{ (value as LiquidityRow).liquidity_pct != null ? `${(value as LiquidityRow).liquidity_pct}%` : '·' }}
              </span>
              <span class="muted frac">{{ (value as LiquidityRow).handed_over_72h }}/{{ (value as LiquidityRow).items_activated }}</span>
            </template>
            <span v-else class="muted">·</span>
          </template>
        </DataTable>
      </Section>
    </AsyncBlock>

    <!-- Воронки (entity-joined — честный dropoff) -->
    <AsyncBlock :block="funnels" skeleton="chart">
      <template v-if="funnels.data">
        <div class="two-col">
          <Section
            title="Вещь: загрузка → вердикт"
            :meta="`${funnels.data.days} дн · по item_id`"
            explain="Судьба загруженных вещей: сколько прошло нейромодерацию в ленту, сколько отклонено, сколько ушло на ручную проверку. Считается по конкретным вещам, поэтому проценты честные."
          >
            <FunnelBars :stages="funnels.data.items" bar-color="var(--accent-deep)" />
          </Section>
          <Section
            title="Сделка: заявка → передача"
            :meta="`${funnels.data.days} дн · по deal_id`"
            explain="Путь заявки: «Хочу забрать» → хозяйка согласилась → вещь передана. Плашки ниже — почему сделки отвалились (отказ хозяйки, отмена или таймаут, спор)."
          >
            <FunnelBars :stages="funnels.data.deals" bar-color="var(--give-deep)" />
            <div class="attrition">
              <span v-for="s in funnels.data.deals_attrition" :key="s.key" class="badge">{{ s.label }}: {{ s.count }}</span>
            </div>
          </Section>
        </div>

        <div class="two-col">
          <!-- Вход в приложение (P3.5): ряд стоит ВПЛОТНУЮ к SMS-ряду справа, и между ними
               печатается серверная пометка. Иначе первое, что сделает читатель, это поделит
               «дошли до кода» на «SMS отправлено» и получит красивое неверное число. -->
          <Section
            title="Вход в приложение"
            :meta="`${funnels.data.days} дн · по запускам`"
            explain="Первый шаг, который раньше не измерялся ничем: между «поставила приложение» и «ввела номер» событий не было, а на дешёвом трафике теряется там больше всего. Считается по уникальным запускам, поэтому повторный заход на тот же экран внутри запуска не удваивает цифру."
          >
            <FunnelBars :stages="funnels.data.app_entry" />
            <p class="hint note">{{ funnels.data.app_entry_note }}</p>
          </Section>

          <!-- Агрегатные ratio: НЕ воронки (нет per-record джойна — BA) -->
          <Section
            title="Конверсии-ratio"
            :meta="`агрегаты за ${funnels.data.days} дн, без per-record связи`"
            explain="Это НЕ воронки: числитель и знаменатель между собой не связаны (SMS-отправка не привязана к конкретному входу, «открытие ленты» — страница из многих вещей). Грубый ориентир «в какую сторону движется», а не точный процент."
          >
            <div class="stat-row">
              <StatCard
                flat
                label="SMS → вход"
                :value="ratioPct(funnels.data.sms_verified, funnels.data.sms_sent)"
                :sub="`${funnels.data.sms_verified} из ${funnels.data.sms_sent} отправок`"
              />
              <StatCard
                flat
                label="Лента → свайп «беру»"
                :value="ratioPct(funnels.data.swipe_right, funnels.data.feed_loaded)"
                :sub="`${funnels.data.swipe_right} свайпов на ${funnels.data.feed_loaded} открытий ленты`"
              />
            </div>
          </Section>
        </div>
      </template>
    </AsyncBlock>
  </div>
</template>

<style scoped>
/* Люди: 1 + 2 (график) + 1 колонки — одной строкой, иначе «Платформы» падали вниз одни. */
.kpi-row.people {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}
@media (max-width: 900px) {
  .kpi-row.people {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 720px) {
  .kpi-row.people {
    grid-template-columns: 1fr;
  }
}
.platforms {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: var(--s-1) var(--s-3);
  font-size: var(--t-body);
}
.platforms dd {
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  text-align: right;
}
.small {
  font-size: var(--t-sm);
  margin-top: var(--s-2);
}
/* Пометка «это два ряда, а не воронка» живёт вплотную под столбиками, а не в общей пояснялке
   внизу блока: её должен прочитать тот, кто смотрит на цифры, а не тот, кто дочитал до конца. */
.note {
  margin-top: var(--s-3);
}
:deep(tr.good-row td) {
  color: var(--ok);
  font-weight: 600;
}
:deep(tr.muted-row td) {
  color: var(--muted);
}
.pct {
  font-weight: 700;
  display: block;
}
.pct.ok {
  color: var(--ok);
}
.pct.bad {
  color: var(--bad);
}
.frac {
  display: block;
  font-size: 11px;
}
.attrition {
  display: flex;
  gap: var(--s-2);
  flex-wrap: wrap;
  margin-top: var(--s-3);
}
</style>
