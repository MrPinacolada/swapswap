<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { getMoney } from '../api/analytics'
import {
  ANALYTICS_SUBNAV,
  AsyncBlock,
  DataTable,
  FilterBar,
  PageHeader,
  Pager,
  Section,
  StatCard,
  SubNav,
  useBlock,
} from '../components/ui'
import type { Column } from '../components/ui'
import { fmtDate, plural, rub } from '../lib/format'
import type { MoneyFeature, MoneyUserRow } from '../types'

/**
 * Себестоимость пользователя (owner 2026-09-07, D-136). UX 04 §1.1: путь `/analytics/money`
 * остаётся, имя — «Себестоимость»; «Деньги» — только новый раздел FE-M.
 *
 * Страница отвечает на три вопроса и разводит их НАМЕРЕННО, а не для красоты вёрстки:
 * сколько человек стоит обязательно (вход по номеру — случается у каждого), сколько зависит от
 * его поведения (нейромодерация вещей и вызовы fashn), и сколько уже потрачено — на каждого и
 * на всех.
 *
 * ПОСТОЯННЫЕ РАСХОДЫ НЕ РАЗМАЗАНЫ ПО ЛЮДЯМ. Сервер и VDS платятся и при нуле пользователей,
 * поэтому они стоят отдельной карточкой, а не колонкой в таблице. Колонка создавала бы ложную
 * линейность: пришёл ещё один человек — «расходы выросли», хотя не выросло ничего.
 *
 * СТАВКИ ВСЕГДА НА ЭКРАНЕ. Отчёт о деньгах, в котором нельзя проверить курс и прайс, бесполезен:
 * спорить с ним нечем, а верить ему нельзя. Отсюда же честная подпись про долю оценки: до
 * 2026-09-07 расход токенов не записывался, и та часть суммы посчитана по числу кадров.
 */
const LIMIT = 50
/** Свои номера переживают перезагрузку страницы: фильтр, который надо перенабирать каждый раз,
 *  не используют — а именно от него зависит, «с нашим учётом» цифра или без. */
const EXCL_KEY = 'money:exclude_phones'

const page = ref(1)
const seed = ref(false)
const days = ref(30)
const excludePhones = ref(localStorage.getItem(EXCL_KEY) ?? '')

const money = useBlock(() => getMoney(page.value, LIMIT, seed.value, days.value, excludePhones.value))
onMounted(() => void money.load())

function apply(): void {
  page.value = 1
  localStorage.setItem(EXCL_KEY, excludePhones.value)
  void money.load()
}
function goTo(p: number): void {
  page.value = Math.max(1, p)
  void money.load()
}

const pages = computed(() => Math.max(1, Math.ceil((money.data?.users_total ?? 0) / LIMIT)))

const src = computed(() => {
  const r = money.data?.rates
  if (!r) return ''
  const map: Record<string, string> = {
    override: 'курс задан вручную',
    market: 'рыночный курс',
    cache: 'рыночный курс из кэша',
    stale: 'несвежий курс — источник недоступен',
    fallback: 'источник недоступен, курс из конфига',
  }
  const base = map[r.usd_rub_source] ?? r.usd_rub_source
  const when = r.usd_rub_at ? `, ${fmtDate(r.usd_rub_at)}` : ''
  const markup = r.usd_rub_markup_pct ? `, надбавка ${r.usd_rub_markup_pct}%` : ''
  return `${base}${when}${markup}`
})

const estShare = computed(() => {
  const d = money.data
  if (!d) return 0
  return Math.round((1 - d.neuro_exact_share) * 100)
})

/** Доли сегментов сплит-бара: три серии (обязательное / нейро / fashn), фиксированный порядок
 *  и цвета --viz-1..3; между сегментами 2px зазор бумаги (dataviz). */
const split = computed(() => {
  const d = money.data
  if (!d) return []
  const parts = [
    { key: 'mand', label: 'Коды входа', rub: d.mandatory_total_rub },
    { key: 'neuro', label: 'Нейромодерация', rub: d.neuro_total_rub },
    { key: 'fashn', label: 'fashn', rub: d.fashn_total_rub },
  ]
  const total = parts.reduce((s, p) => s + Math.max(p.rub, 0), 0)
  return parts.map((p) => ({ ...p, share: total ? Math.max(p.rub, 0) / total : 1 / 3 }))
})

// Ровно 9 колонок — и ровно 9 ячеек в каждой строке (раньше «fashn» жила только в <th>).
const PEOPLE: Column[] = [
  { key: 'user', label: 'Человек', width: '200px' },
  { key: 'total_rub', label: 'Итого', align: 'right', format: 'rub' },
  { key: 'mandatory_rub', label: 'Обязат.', align: 'right', format: 'rub' },
  { key: 'neuro_rub', label: 'Нейро', align: 'right' },
  { key: 'fashn_rub', label: 'fashn', align: 'right', format: 'rub' },
  { key: 'revenue_rub', label: 'Заплатил', align: 'right' },
  { key: 'net_rub', label: 'Чисто', align: 'right' },
  { key: 'deals_period', label: 'Сделок', align: 'right' },
  { key: 'what', label: 'Из чего' },
]
const FEATURES: Column[] = [
  { key: 'title', label: 'Фича' },
  { key: 'unit_rub', label: 'За раз', align: 'right', format: 'rub' },
  { key: 'free', label: 'Бесплатно' },
  { key: 'cap', label: 'Замок' },
  { key: 'ceiling_rub', label: 'Потолок на юзера', align: 'right' },
]

function whatOf(r: MoneyUserRow): string {
  const parts = [plural(r.sms_count, 'код входа', 'кода входа', 'кодов входа')]
  if (r.items)
    parts.push(
      `${plural(r.items, 'вещь', 'вещи', 'вещей')} в ленте, ${plural(r.neuro_passes, 'проверка', 'проверки', 'проверок')} нейросетью`,
    )
  if (r.tryons) parts.push(plural(r.tryons, 'примерка', 'примерки', 'примерок'))
  if (r.look_calls) parts.push(`${plural(r.look_calls, 'кадр', 'кадра', 'кадров')} в образах`)
  if (r.packshots) parts.push(`${plural(r.packshots, 'пэкшот', 'пэкшота', 'пэкшотов')} в гардеробе`)
  return parts.join(' · ')
}
function ceilingKind(f: MoneyFeature): string {
  return f.ceiling_kind === 'day' ? 'в сутки' : 'за всю жизнь'
}
</script>

<template>
  <PageHeader title="Себестоимость" subtitle="Во что обходится один человек: обязательное, переменное, постоянные — отдельно.">
    <template #actions><SubNav :items="ANALYTICS_SUBNAV" /></template>
  </PageHeader>

  <div class="page-body">
    <p class="lede">
      Обязательное — вход по номеру, он случается у каждого. Переменное — нейромодерация вещей и
      вызовы fashn: примерки, шаги образов, пэкшоты в гардеробе. Постоянные расходы стоят
      отдельно и на человека не делятся: они платятся и при нуле пользователей.
    </p>

    <FilterBar :busy="money.loading" @submit="apply">
      <label class="fld narrow">
        Сделки за, дней
        <input v-model.number="days" type="number" min="1" max="365" />
      </label>
      <label class="fld grow">
        Убрать наши номера
        <input v-model="excludePhones" type="text" placeholder="+7999, +7495 — префикса хватает" />
      </label>
      <label class="chk">
        <input v-model="seed" type="checkbox" />
        с посевными
      </label>
    </FilterBar>

    <AsyncBlock :block="money" skeleton="kpi">
      <template v-if="money.data">
        <div class="stack-blocks">
          <div class="kpi-row">
            <StatCard
              label="Чистый расход"
              :value="rub(money.data.net_total_rub)"
              :tone="money.data.net_total_rub < 0 ? 'ok' : undefined"
              :sub="`потрачено ${rub(money.data.spend_total_rub)} · получено ${rub(money.data.revenue_total_rub)}`"
            />
            <StatCard
              label="В среднем на человека"
              :value="rub(money.data.avg_per_user_rub)"
              :sub="`чисто, медиана ${rub(money.data.median_per_user_rub)}`"
            />
            <StatCard label="Обязательно на человека" :value="rub(money.data.rates.sms_rub)" sub="один код входа" />
            <StatCard
              :label="`Сделок за ${money.data.days} дн.`"
              :value="money.data.deals_period"
              :sub="`всего ${money.data.deals_total}${money.data.cost_per_deal_rub ? ` · ${rub(money.data.cost_per_deal_rub)} за передачу` : ''} · только между людьми из отчёта`"
            />
            <StatCard
              class="fixed"
              label="Постоянные · в месяц"
              :value="rub(money.data.infra_monthly_rub)"
              :sub="`${rub(money.data.infra_per_active_user_rub)} на активного (${money.data.active_users_30d} за 30 дней)`"
              explain="Сервер и VDS. На человека не делятся: платятся и при нуле пользователей."
            />
          </div>
          <!-- Шаг 3а аналитики v2: активные здесь те же, что на «Обзоре» и в «Окупаемости»
               (`activity`). Старая формула ушла из кода, поэтому скачок объясняется словами. -->
          <p class="hint">
            Активные в карточке «Постоянные»: сделали хотя бы одно действие за 30 московских суток,
            включая сегодня, в любой ленте, гардеробе или примерке. Автоподбор образа дня не
            считается. Без посевных, учёток CRM, номеров команды, модераторов и демо-аккаунта.<br />
            Активные здесь теперь считаются по общему правилу. Раньше считались иначе: без Shop и с
            автоподбором образа дня, поэтому расход на активного сменился скачком.
          </p>

          <Section title="Из чего сложился расход" :meta="`всего ${rub(money.data.spend_total_rub)}`">
            <div class="split" role="img" :aria-label="split.map((p) => `${p.label} ${rub(p.rub)}`).join(', ')">
              <span
                v-for="p in split"
                :key="p.key"
                class="seg"
                :class="p.key"
                :style="{ flexGrow: Math.max(p.share, 0.01) }"
                :title="`${p.label}: ${rub(p.rub)}`"
              />
            </div>
            <ul class="legend">
              <li v-for="p in split" :key="p.key">
                <i :class="p.key" aria-hidden="true" />{{ p.label }} — <b>{{ rub(p.rub) }}</b>
              </li>
            </ul>
            <p class="rates">
              Ставки: код входа {{ rub(money.data.rates.sms_rub) }} · вызов fashn
              {{ rub(money.data.rates.fashn_call_rub) }} · пэкшот
              {{ rub(money.data.rates.packshot_rub) }} ({{ money.data.rates.packshot_credits }} кр.)
              · проход модерации ≈
              {{ rub(money.data.rates.neuro_pass_rub_est) }} · доллар
              {{ money.data.rates.usd_rub.toLocaleString('ru-RU') }} ₽ ({{ src }})
            </p>
            <p v-if="estShare > 0" class="warn-note">
              {{ estShare }}% расхода на модерацию посчитано оценкой: до 07.09.2026 фактический
              расход токенов не записывался. Строки, где сумма точная, помечены галочкой.
            </p>
            <p v-if="money.data.excluded_by_phone" class="muted small">
              Фильтр убрал {{ money.data.excluded_by_phone }} аккаунт(ов) — их траты не входят ни в
              одну цифру выше.
            </p>
          </Section>

          <Section title="По людям" :meta="`${money.data.users_total} чел · стр. ${page} из ${pages}`">
            <DataTable
              :columns="PEOPLE"
              :rows="money.data.rows"
              row-key="user_id"
              :row-class="(r) => (r.deleted ? 'gone' : undefined)"
              empty="Под фильтр никто не попал."
            >
              <template #cell-user="{ row }">
                <span class="who">{{ row.name || '—' }} #{{ row.user_id }}</span>
                <span class="sub">
                  {{ row.city || 'город не указан' }} · с {{ fmtDate(row.created_at) }}
                  <template v-if="row.is_seed"> · посевной</template>
                  <template v-if="row.deleted"> · удалён</template>
                </span>
              </template>
              <template #cell-neuro_rub="{ row }">
                {{ rub(row.neuro_rub) }}
                <span v-if="row.neuro_exact" class="exact" title="посчитано по фактическому расходу">✓</span>
              </template>
              <template #cell-revenue_rub="{ row }">{{ row.revenue_rub ? rub(row.revenue_rub) : '—' }}</template>
              <template #cell-net_rub="{ row }">
                <strong :class="{ good: row.net_rub < 0 }">{{ rub(row.net_rub) }}</strong>
              </template>
              <template #cell-deals_period="{ row }">{{ row.deals_period || '—' }}</template>
              <template #cell-what="{ row }"><span class="sub what">{{ whatOf(row) }}</span></template>
            </DataTable>
            <Pager class="pager" :page="page" :pages="pages" :has-next="page < pages" :disabled="money.loading" @change="goTo" />
          </Section>

          <Section
            title="Что нам стоит каждая фича"
            explain="Цена — наша, за одно использование. «Бесплатно» — сколько раз мы даём, не спрашивая денег. Потолок — предел ущерба от одного человека: у пожизненной квоты он один на всю жизнь, у суточного лимита набегает заново каждые сутки. Складывать их нельзя, поэтому итога два."
          >
            <DataTable :columns="FEATURES" :rows="money.data.features" row-key="key" sticky-footer>
              <template #cell-title="{ row }">
                <span class="who">{{ row.title }}</span>
                <span class="sub">{{ row.what }}<template v-if="row.note"> · {{ row.note }}</template></span>
              </template>
              <template #cell-free="{ row }">
                {{ row.free }}
                <span v-if="row.paid_by_user" class="sub">дальше платит человек</span>
              </template>
              <template #cell-cap="{ row }"><span class="sub">{{ row.cap }}</span></template>
              <template #cell-ceiling_rub="{ row }">
                {{ rub(row.ceiling_rub) }}
                <span class="sub">{{ ceilingKind(row) }}</span>
              </template>
              <template #footer>
                <tr>
                  <td colspan="4">Максимум на одного человека</td>
                  <td class="right">
                    {{ rub(money.data.max_per_user_lifetime_rub) }}
                    <span class="sub">разово, по пожизненным квотам</span>
                    <span class="sub warn-text">+ {{ rub(money.data.max_per_user_daily_rub) }} в сутки</span>
                  </td>
                </tr>
              </template>
            </DataTable>
          </Section>
        </div>
      </template>
    </AsyncBlock>
  </div>
</template>

<style scoped>
.stack-blocks {
  display: grid;
  gap: var(--s-4);
}
/* Пять плиток одной строкой на 1280 (960 − 4 зазора ≥ 5×170); ниже — как лягут. */
.kpi-row {
  grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
}
:deep(.stat.fixed) {
  border-style: dashed;
  box-shadow: none;
}
/* Сплит-бар: часть-от-целого, три серии, 2px зазор бумаги между заливками. */
.split {
  display: flex;
  gap: 2px;
  height: 12px;
}
.seg {
  display: block;
  flex: 0 1 0;
  min-width: 3px;
  border-radius: 3px;
}
.seg.mand,
i.mand {
  background: var(--viz-1);
}
.seg.neuro,
i.neuro {
  background: var(--viz-2);
}
.seg.fashn,
i.fashn {
  background: var(--viz-3);
}
.legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--s-2) var(--s-4);
  list-style: none;
  padding: var(--s-2) 0 0;
  margin: 0;
  font-size: var(--t-sm);
  color: var(--muted);
}
.legend b {
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.legend i {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 3px;
  margin-right: 6px;
  vertical-align: -1px;
}
.rates,
.small {
  margin-top: var(--s-3);
  font-size: var(--t-sm);
  color: var(--muted);
}
.warn-note {
  margin-top: var(--s-2);
  padding: var(--s-2) var(--s-3);
  border-radius: var(--r-sm);
  background: var(--warn-tint);
  color: var(--warn);
  font-size: var(--t-sm);
  max-width: 72ch;
}
.who {
  display: block;
  font-weight: 600;
  white-space: nowrap;
}
.sub {
  display: block;
  font-size: var(--t-cap);
  font-weight: 400;
  color: var(--muted);
}
.what {
  min-width: 220px;
  white-space: normal;
}
.exact {
  color: var(--ok);
}
.good {
  color: var(--ok);
}
.warn-text {
  color: var(--warn);
}
.right {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
:deep(tr.gone td) {
  opacity: 0.55;
}
.pager {
  margin-top: var(--s-4);
}
</style>
