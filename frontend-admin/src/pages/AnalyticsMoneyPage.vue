<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { getMoney } from '../api/analytics'
import { fmtDate } from '../lib/format'
import { toast } from '../stores/toast'
import type { MoneyOut } from '../types'

/**
 * Себестоимость пользователя (owner 2026-09-07, D-136).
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

const data = ref<MoneyOut | null>(null)
const page = ref(1)
const seed = ref(false)
const days = ref(30)
const excludePhones = ref(localStorage.getItem(EXCL_KEY) ?? '')
const loading = ref(true)

async function load(): Promise<void> {
  loading.value = true
  try {
    data.value = await getMoney(page.value, LIMIT, seed.value, days.value, excludePhones.value)
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

function apply(): void {
  page.value = 1
  localStorage.setItem(EXCL_KEY, excludePhones.value)
  void load()
}
function go(delta: number): void {
  page.value = Math.max(1, page.value + delta)
  void load()
}

/** Русское склонение по числу: «1 проверка», «2 проверки», «5 проверок». Без него в отчёте
 *  появляются сокращения вроде «29 прох.», которые владелец справедливо не понял. */
function plural(n: number, one: string, few: string, many: string): string {
  const mod10 = n % 10
  const mod100 = n % 100
  let word = many
  if (mod10 === 1 && mod100 !== 11) word = one
  else if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) word = few
  return `${n} ${word}`
}

/** Рубли: копейки нужны только на мелких суммах, на крупных они шум. */
function rub(v: number): string {
  const digits = Math.abs(v) < 100 ? 2 : 0
  return `${v.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits })} ₽`
}

const src = computed(() => {
  const r = data.value?.rates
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
  const d = data.value
  if (!d) return 0
  return Math.round((1 - d.neuro_exact_share) * 100)
})
</script>

<template>
  <div class="page-head">
    <h1>Деньги: во что обходится юзер</h1>
    <RouterLink class="btn ghost link" to="/analytics">← К аналитике</RouterLink>
  </div>

  <div v-if="loading && !data" class="row"><div class="spinner" /></div>

  <template v-else-if="data">
    <p class="lede">
      Обязательное — вход по номеру, он случается у каждого. Переменное — нейромодерация вещей и
      вызовы fashn: примерки, шаги образов, пэкшоты в гардеробе. Постоянные расходы стоят
      отдельно и на человека не делятся: они платятся и при нуле пользователей.
    </p>

    <section class="cards">
      <article class="c">
        <span class="k">Чистый расход</span>
        <span class="v" :class="{ good: data.net_total_rub < 0 }">{{ rub(data.net_total_rub) }}</span>
        <span class="s">
          потрачено {{ rub(data.spend_total_rub) }} · получено {{ rub(data.revenue_total_rub) }}
        </span>
      </article>
      <article class="c">
        <span class="k">В среднем на человека</span>
        <span class="v">{{ rub(data.avg_per_user_rub) }}</span>
        <span class="s">чисто, медиана {{ rub(data.median_per_user_rub) }}</span>
      </article>
      <article class="c">
        <span class="k">Обязательно на человека</span>
        <span class="v">{{ rub(data.rates.sms_rub) }}</span>
        <span class="s">один код входа</span>
      </article>
      <article class="c">
        <span class="k">Сделок за {{ data.days }} дн.</span>
        <span class="v">{{ data.deals_period }}</span>
        <span class="s">
          всего {{ data.deals_total }}<template v-if="data.cost_per_deal_rub">
            · {{ rub(data.cost_per_deal_rub) }} за передачу</template
          >
        </span>
        <span class="s">только между людьми из отчёта</span>
      </article>
      <article class="c fixed">
        <span class="k">Постоянные</span>
        <span class="v">{{ rub(data.infra_monthly_rub) }}/мес</span>
        <span class="s">
          {{ rub(data.infra_per_active_user_rub) }} на активного ({{ data.active_users_30d }} за 30
          дней)
        </span>
      </article>
    </section>

    <section class="split">
      <div class="bar">
        <span
          class="seg mand"
          :style="{ flex: Math.max(data.mandatory_total_rub, 0.01) }"
          :title="`Обязательное: ${rub(data.mandatory_total_rub)}`"
        />
        <span
          class="seg neuro"
          :style="{ flex: Math.max(data.neuro_total_rub, 0.01) }"
          :title="`Нейромодерация: ${rub(data.neuro_total_rub)}`"
        />
        <span
          class="seg fashn"
          :style="{ flex: Math.max(data.fashn_total_rub, 0.01) }"
          :title="`fashn: ${rub(data.fashn_total_rub)}`"
        />
      </div>
      <ul class="legend">
        <li><i class="mand" />Коды входа — {{ rub(data.mandatory_total_rub) }}</li>
        <li><i class="neuro" />Нейромодерация — {{ rub(data.neuro_total_rub) }}</li>
        <li><i class="fashn" />fashn — {{ rub(data.fashn_total_rub) }}</li>
      </ul>
    </section>

    <p class="rates">
      Ставки: код входа {{ rub(data.rates.sms_rub) }} · вызов fashn
      {{ rub(data.rates.fashn_call_rub) }} · проход модерации ≈
      {{ rub(data.rates.neuro_pass_rub_est) }} · доллар
      {{ data.rates.usd_rub.toLocaleString('ru-RU') }} ₽ ({{ src }})
    </p>
    <p v-if="estShare > 0" class="warn">
      {{ estShare }}% расхода на модерацию посчитано оценкой: до 07.09.2026 фактический расход
      токенов не записывался. Строки, где сумма точная, помечены галочкой.
    </p>

    <form class="filters" @submit.prevent="apply">
      <label class="fld">
        Сделки за, дней
        <input v-model.number="days" class="input narrow" type="number" min="1" max="365" />
      </label>
      <label class="fld grow">
        Убрать наши номера
        <input
          v-model="excludePhones"
          class="input"
          type="text"
          placeholder="+7999, +7495 — префикса хватает"
        />
      </label>
      <label class="chk">
        <input v-model="seed" type="checkbox" />
        с посевными
      </label>
      <button class="btn small" type="submit">Обновить</button>
    </form>
    <p v-if="data.excluded_by_phone" class="rates">
      Фильтр убрал {{ data.excluded_by_phone }} аккаунт(ов) — их траты не входят ни в одну цифру
      выше.
    </p>

    <table class="tbl">
      <thead>
        <tr>
          <th>Человек</th>
          <th class="n">Итого</th>
          <th class="n">Обязат.</th>
          <th class="n">Нейро</th>
          <th class="n">fashn</th>
          <th class="n">Заплатил</th>
          <th class="n">Чисто</th>
          <th class="n">Сделок</th>
          <th>Из чего</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="r in data.rows" :key="r.user_id" :class="{ gone: r.deleted }">
          <td>
            <span class="who">{{ r.name || '—' }} #{{ r.user_id }}</span>
            <span class="sub">
              {{ r.city || 'город не указан' }} · с {{ fmtDate(r.created_at) }}
              <template v-if="r.is_seed"> · посевной</template>
              <template v-if="r.deleted"> · удалён</template>
            </span>
          </td>
          <td class="n">{{ rub(r.total_rub) }}</td>
          <td class="n">{{ rub(r.mandatory_rub) }}</td>
          <td class="n">
            {{ rub(r.neuro_rub) }}
            <span v-if="r.neuro_exact" class="exact" title="посчитано по фактическому расходу">✓</span>
          </td>
          <td class="n">{{ r.revenue_rub ? rub(r.revenue_rub) : '—' }}</td>
          <td class="n strong" :class="{ good: r.net_rub < 0 }">{{ rub(r.net_rub) }}</td>
          <td class="n">{{ r.deals_period || '—' }}</td>
          <td class="sub">
            {{ plural(r.sms_count, 'код входа', 'кода входа', 'кодов входа') }}
            <template v-if="r.items">
              · {{ plural(r.items, 'вещь', 'вещи', 'вещей') }} в ленте,
              {{ plural(r.neuro_passes, 'проверка', 'проверки', 'проверок') }} нейросетью
            </template>
            <template v-if="r.tryons">
              · {{ plural(r.tryons, 'примерка', 'примерки', 'примерок') }}
            </template>
            <template v-if="r.look_calls">
              · {{ plural(r.look_calls, 'кадр', 'кадра', 'кадров') }} в образах
            </template>
            <template v-if="r.packshots">
              · {{ plural(r.packshots, 'пэкшот', 'пэкшота', 'пэкшотов') }} в гардеробе
            </template>
          </td>
        </tr>
      </tbody>
    </table>

    <h2 class="h2">Что нам стоит каждая фича</h2>
    <p class="lede">
      Цена — наша, за одно использование. «Бесплатно» — сколько раз мы даём, не спрашивая денег.
      Потолок — предел ущерба от одного человека: у пожизненной квоты он один на всю жизнь, у
      суточного лимита набегает заново каждые сутки. Складывать их нельзя, поэтому итога два.
    </p>
    <table class="tbl feat">
      <thead>
        <tr>
          <th>Фича</th>
          <th class="n">За раз</th>
          <th>Бесплатно</th>
          <th>Замок</th>
          <th class="n">Потолок на юзера</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="f in data.features" :key="f.key">
          <td>
            <span class="who">{{ f.title }}</span>
            <span class="sub">
              {{ f.what }}<template v-if="f.note"> · {{ f.note }}</template>
            </span>
          </td>
          <td class="n">{{ rub(f.unit_rub) }}</td>
          <td>
            {{ f.free }}
            <span v-if="f.paid_by_user" class="sub">дальше платит человек</span>
          </td>
          <td class="sub">{{ f.cap }}</td>
          <td class="n">
            {{ rub(f.ceiling_rub) }}
            <span class="sub">{{ f.ceiling_kind === 'day' ? 'в сутки' : 'за всю жизнь' }}</span>
          </td>
        </tr>
      </tbody>
      <tfoot>
        <tr>
          <td colspan="4">Максимум на одного человека</td>
          <td class="n strong">
            {{ rub(data.max_per_user_lifetime_rub) }}
            <span class="sub">разово, по пожизненным квотам</span>
            <span class="warn2">+ {{ rub(data.max_per_user_daily_rub) }} в сутки</span>
          </td>
        </tr>
      </tfoot>
    </table>

    <div class="pager">
      <button class="btn small ghost" type="button" :disabled="page === 1" @click="go(-1)">
        ← назад
      </button>
      <span class="muted">стр. {{ page }} из {{ Math.max(1, Math.ceil(data.users_total / LIMIT)) }}</span>
      <button
        class="btn small ghost"
        type="button"
        :disabled="page * LIMIT >= data.users_total"
        @click="go(1)"
      >
        вперёд →
      </button>
    </div>
  </template>
</template>

<style scoped>
.lede {
  color: var(--muted);
  max-width: 68ch;
  margin: 0 0 16px;
}
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}
.c {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-radius: var(--r-md, 10px);
  background: var(--surface);
}
.c.fixed {
  border-style: dashed;
}
.k {
  font-size: 12px;
  color: var(--muted);
}
.v {
  font-size: 22px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.s {
  font-size: 12px;
  color: var(--muted);
}
.split {
  margin-bottom: 14px;
}
.bar {
  display: flex;
  height: 12px;
  border-radius: 6px;
  overflow: hidden;
  background: var(--line);
}
.seg {
  display: block;
  min-width: 2px;
}
.seg.mand,
i.mand {
  background: #8a8f98;
}
.seg.neuro,
i.neuro {
  background: #6d5ae0;
}
.seg.fashn,
i.fashn {
  background: #d2694b;
}
.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  list-style: none;
  padding: 8px 0 0;
  margin: 0;
  font-size: 13px;
  color: var(--muted);
}
.legend i {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 3px;
  margin-right: 6px;
}
.rates,
.warn {
  font-size: 13px;
  color: var(--muted);
  margin: 0 0 6px;
}
.warn {
  color: var(--warn, #a05a2c);
}
.filters {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 14px;
  margin: 14px 0;
}
.fld {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.fld.grow {
  flex: 1 1 260px;
}
.input.narrow {
  width: 90px;
}
.tbl {
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
}
.tbl th,
.tbl td {
  padding: 9px 10px;
  border-bottom: 1px solid var(--line);
  text-align: left;
  vertical-align: top;
}
.tbl th {
  font-size: 12px;
  color: var(--muted);
  font-weight: 600;
}
.n {
  text-align: right;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.strong {
  font-weight: 700;
}
.who {
  display: block;
}
.sub {
  display: block;
  font-size: 12px;
  color: var(--muted);
}
.exact {
  color: var(--ok, #2f8f5b);
}
.h2 {
  margin: 26px 0 6px;
  font-size: 17px;
}
.tbl.feat tfoot td {
  border-top: 2px solid var(--line);
  border-bottom: none;
  padding-top: 12px;
}
.good {
  color: var(--ok, #2f8f5b);
}
.warn2 {
  display: block;
  font-size: 12px;
  color: var(--warn, #a05a2c);
}
tr.gone {
  opacity: 0.55;
}
.pager {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-top: 16px;
}
</style>
