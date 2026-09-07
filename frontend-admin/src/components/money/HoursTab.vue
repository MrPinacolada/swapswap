<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { HOURS_CSV, createHours, deleteHours, listHours, updateHours } from '../../api/money'
import {
  ACTIVITIES,
  activityLabel,
  dateRu,
  int,
  monthShort,
  num,
  pct,
  plural,
  todayIso,
} from '../../lib/money'
import { refreshMoneyBadge } from '../../stores/money'
import { toast } from '../../stores/toast'
import type { HoursListOut, HoursRowIn, HoursRowOut } from '../../types'
import AsyncBlock from '../ui/AsyncBlock.vue'
import DataTable from '../ui/DataTable.vue'
import EmptyState from '../ui/EmptyState.vue'
import Section from '../ui/Section.vue'
import type { Column } from '../ui/contracts'
import { useBlock } from '../ui/useBlock'
import CsvButton from './CsvButton.vue'

/**
 * Лист «Часы» — настоящая себестоимость. Главная цифра — часов на переданную вещь.
 *
 * «Передано за 14 дней» заполняется через две недели после выкладки: строки, у которых срок
 * вышел, а поле пустое, закреплены сверху с меткой «● Пора заполнить» и вводом прямо в строке —
 * два тапа от бейджа в сайдбаре до сохранённой цифры (04-ux §4).
 */
const route = useRoute()
const router = useRouter()

const list = useBlock<HoursListOut>(() => listHours())
const onlyPending = ref(route.query.pending === '1')

function blank(): HoursRowIn {
  return {
    worked_on: todayIso(),
    activity: 'pickup_trip',
    hours: 1,
    items_brought: null,
    items_listed: null,
    handed_14d: null,
    comment: '',
  }
}
const form = reactive<HoursRowIn>(blank())
const editingId = ref<number | null>(null)
const formOpen = ref(false)
const saving = ref(false)
const formEl = ref<HTMLElement | null>(null)
/** Пустой input → null («не заполнено»), не 0 (BA 02 §0). */
function optInt(v: unknown): number | null {
  if (v == null || v === '') return null
  const n = Math.round(Number(v))
  return Number.isFinite(n) ? n : null
}

/** Значения инлайн-ввода «передано» по id строки (только для ждущих строк). */
const quick = reactive<Record<number, string>>({})
const quickBusy = ref<number | null>(null)

onMounted(() => {
  void list.load()
  if (route.query.add === '1') {
    openNew()
    void router.replace({ path: route.path, query: onlyPending.value ? { pending: '1' } : {} })
  }
})

/** «Пора заполнить» — считает бэк (`pending`): та же дата, что у бейджа в сайдбаре. */
function isPending(r: HoursRowOut): boolean {
  return r.pending
}
function isEarly(r: HoursRowOut): boolean {
  return r.handed_14d == null && !r.pending
}

const pending = computed(() => (list.data?.rows ?? []).filter(isPending))
const rows = computed(() => {
  const all = list.data?.rows ?? []
  if (onlyPending.value) return all.filter(isPending)
  // Ждущие — сверху, дальше по дате, свежие первыми. Сортируем КОПИИ: `.sort()` на месте
  // мутировал бы кэш computed `pending` (15 L10).
  const byDateDesc = (a: HoursRowOut, b: HoursRowOut): number => (a.worked_on < b.worked_on ? 1 : -1)
  const rest = all.filter((r) => !isPending(r)).sort(byDateDesc)
  return [...[...pending.value].sort(byDateDesc), ...rest]
})

function openNew(): void {
  Object.assign(form, blank())
  editingId.value = null
  formOpen.value = true
  void nextTick(() => formEl.value?.querySelector<HTMLInputElement>('input')?.focus())
}
function openEdit(r: HoursRowOut): void {
  Object.assign(form, {
    worked_on: r.worked_on,
    activity: r.activity,
    hours: r.hours,
    items_brought: r.items_brought,
    items_listed: r.items_listed,
    handed_14d: r.handed_14d,
    comment: r.comment ?? '',
  })
  editingId.value = r.id
  formOpen.value = true
  void nextTick(() => formEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
}
function cancel(): void {
  formOpen.value = false
  editingId.value = null
}

async function afterChange(): Promise<void> {
  await list.load()
  void refreshMoneyBadge()
}

async function save(): Promise<void> {
  if (saving.value) return
  const body: HoursRowIn = {
    worked_on: form.worked_on,
    activity: form.activity,
    hours: Number(form.hours) || 0,
    items_brought: optInt(form.items_brought),
    items_listed: optInt(form.items_listed),
    handed_14d: optInt(form.handed_14d),
    comment: form.comment?.trim() || null,
  }
  if (!body.worked_on) return toast.warn('Нужна дата.')
  if (body.hours <= 0) return toast.warn('Часов должно быть больше нуля.')
  if (body.handed_14d != null && body.items_listed != null && body.handed_14d > body.items_listed)
    return toast.warn('Передано не может быть больше, чем выложено.')
  saving.value = true
  try {
    if (editingId.value == null) await createHours(body)
    else await updateHours(editingId.value, body)
    toast.ok('Сохранили')
    cancel()
    await afterChange()
  } catch (e) {
    toast.err(e)
  } finally {
    saving.value = false
  }
}

/** Инлайн-заполнение «передано за 14 дней» у ждущей строки. */
async function fill(r: HoursRowOut): Promise<void> {
  const raw = quick[r.id]
  if (raw == null || raw === '') return toast.warn('Впиши число, можно ноль.')
  const v = Math.round(Number(raw))
  if (!Number.isFinite(v) || v < 0) return toast.warn('Число не меньше нуля.')
  if (r.items_listed != null && v > r.items_listed)
    return toast.warn(`Выложено было ${r.items_listed}, передано не может быть больше.`)
  quickBusy.value = r.id
  try {
    await updateHours(r.id, { handed_14d: v })
    toast.ok('Записали')
    delete quick[r.id]
    await afterChange()
  } catch (e) {
    toast.err(e)
  } finally {
    quickBusy.value = null
  }
}

/** id строки, которая удаляется прямо сейчас: второй клик до ответа давал 404-тост (15 L10). */
const removing = ref<number | null>(null)
async function remove(r: HoursRowOut): Promise<void> {
  if (removing.value != null) return
  if (!confirm(`Удалить строку «${activityLabel(r.activity)}» от ${dateRu(r.worked_on)}?`)) return
  removing.value = r.id
  try {
    await deleteHours(r.id)
    toast.ok('Удалили')
    await afterChange()
  } catch (e) {
    toast.err(e)
  } finally {
    removing.value = null
  }
}

const cols: Column[] = [
  { key: 'worked_on', label: 'Дата', nowrap: true },
  { key: 'activity', label: 'Что делали', nowrap: true },
  { key: 'hours', label: 'Часов', align: 'right' },
  { key: 'items_brought', label: 'Вещей привезли', align: 'right', format: 'int' },
  { key: 'items_listed', label: 'Вещей выложили', align: 'right', format: 'int' },
  { key: 'handed_14d', label: 'Передано за 14 дней', align: 'right' },
  { key: 'hours_per_handed', label: 'Часов на переданную', align: 'right' },
  { key: 'comment', label: 'Комментарий' },
  { key: '_a', label: '', width: '1%' },
]

const monthCols: Column[] = [
  { key: 'month', label: 'Месяц' },
  { key: 'hours', label: 'Часов', align: 'right' },
  { key: 'items_listed', label: 'Выложили', align: 'right', format: 'int' },
  { key: 'handed_14d', label: 'Передано', align: 'right', format: 'int' },
  { key: 'hours_per_handed', label: 'Часов на переданную вещь', align: 'right' },
  { key: 'hours_per_listed', label: 'Часов на выложенную', align: 'right' },
]
const monthRows = computed(() => list.data?.by_month ?? [])

function rowClass(r: HoursRowOut): string | undefined {
  return isPending(r) ? 'pending' : undefined
}
</script>

<template>
  <div class="bar">
    <p class="lede">
      «Передано за 14 дней» заполняй через две недели после выкладки. Главная цифра: часов на
      переданную вещь. Падает от месяца к месяцу, значит машина заводится; стоит, значит толкач.
    </p>
    <div class="spacer" />
    <CsvButton :path="HOURS_CSV" filename="swap-часы.csv" />
    <button v-if="!formOpen" class="btn small" type="button" @click="openNew">+ Добавить часы</button>
  </div>

  <form v-if="formOpen" ref="formEl" class="card form" @submit.prevent="save">
    <h2 class="form__h">{{ editingId == null ? 'Новая запись' : 'Правка записи' }}</h2>
    <div class="fields">
      <label class="field">
        <span>Дата</span>
        <input v-model="form.worked_on" type="date" required />
      </label>
      <label class="field">
        <span>Что делали</span>
        <select v-model="form.activity">
          <option v-for="a in ACTIVITIES" :key="a.key" :value="a.key">{{ a.label }}</option>
        </select>
      </label>
      <label class="field">
        <span>Часов</span>
        <!-- step 0.01: бэк принимает два знака (Numeric(6,2)); шаг 0.25 не пропускал бы 0,3 (15 L11). -->
        <input v-model.number="form.hours" type="number" min="0.01" step="0.01" inputmode="decimal" required />
      </label>
      <label class="field">
        <span>Вещей привезли</span>
        <input v-model.number="form.items_brought" type="number" min="0" step="1" inputmode="numeric" />
      </label>
      <label class="field">
        <span>Вещей выложили</span>
        <input v-model.number="form.items_listed" type="number" min="0" step="1" inputmode="numeric" />
      </label>
      <label class="field">
        <span>Из них передано за 14 дней</span>
        <input v-model.number="form.handed_14d" type="number" min="0" step="1" inputmode="numeric" placeholder="пока пусто" />
        <span class="hint">Оставь пустым, напомним через 14 дней.</span>
      </label>
      <label class="field wide">
        <span>Комментарий</span>
        <input v-model="form.comment" type="text" maxlength="500" />
      </label>
    </div>
    <div class="form__actions">
      <button class="btn" type="submit" :disabled="saving">{{ saving ? 'Сохраняем…' : editingId == null ? 'Добавить' : 'Сохранить' }}</button>
      <button class="btn ghost" type="button" :disabled="saving" @click="cancel">Отмена</button>
    </div>
  </form>

  <AsyncBlock :block="list" skeleton="table">
    <template v-if="list.data">
      <div v-if="pending.length" class="plashka" role="status">
        <span>
          <b>● Пора заполнить:</b> {{ plural(pending.length, 'строка ждёт', 'строки ждут', 'строк ждут') }}.
          Впиши, сколько передалось, прямо в таблице.
        </span>
        <label class="chk">
          <input v-model="onlyPending" type="checkbox" />
          только ждущие
        </label>
      </div>
      <p v-else-if="onlyPending" class="hint filt">
        Ждущих строк нет.
        <RouterLink to="/money/hours" @click="onlyPending = false">Показать все</RouterLink>
      </p>

      <EmptyState
        v-if="!list.data.rows.length"
        text="Часов ещё не записано"
        hint="Первая же запись (выезд, съёмка, модерация) начнёт считать настоящую себестоимость: не рубли, а часы на переданную вещь."
      >
        <button class="btn small" type="button" @click="openNew">+ Добавить часы</button>
      </EmptyState>

      <Section v-else title="Записи" explain="Часов на переданную вещь в строке = часы этой строки ÷ передано из этой строки, как в Excel.">
        <DataTable :columns="cols" :rows="rows" row-key="id" :row-class="rowClass" dense>
          <template #cell-worked_on="{ row }">
            <span :class="{ mark: isPending(row) }">{{ dateRu(row.worked_on) }}</span>
            <span v-if="isPending(row)" class="pend">● Пора заполнить</span>
          </template>
          <template #cell-activity="{ row }">{{ row.activity_title || activityLabel(row.activity) }}</template>
          <template #cell-hours="{ row }">{{ num(row.hours, 1) }}</template>
          <template #cell-handed_14d="{ row }">
            <form v-if="isPending(row)" class="quick" @submit.prevent="fill(row)">
              <input
                v-model="quick[row.id]"
                type="number"
                min="0"
                :max="row.items_listed ?? undefined"
                step="1"
                inputmode="numeric"
                placeholder="0"
                :aria-label="`Передано за 14 дней, ${dateRu(row.worked_on)}`"
              />
              <button class="btn small" type="submit" :disabled="quickBusy === row.id">Ок</button>
            </form>
            <span v-else-if="isEarly(row)" class="early" :title="`заполнить после ${dateRu(row.fill_after)}`">
              после {{ dateRu(row.fill_after).slice(0, 5) }}
            </span>
            <template v-else>{{ int(row.handed_14d) }}</template>
          </template>
          <template #cell-hours_per_handed="{ row }">{{ row.hours_per_handed == null ? '—' : num(row.hours_per_handed, 2) }}</template>
          <template #cell-comment="{ row }"><span class="cmt">{{ row.comment || '' }}</span></template>
          <template #cell-_a="{ row }">
            <div class="acts">
              <button class="ib" type="button" @click="openEdit(row)">Изменить</button>
              <button class="ib danger" type="button" :disabled="removing === row.id" @click="remove(row)">Удалить</button>
            </div>
          </template>
          <template #footer>
            <tr>
              <td colspan="2">ИТОГО</td>
              <td class="r">{{ num(list.data.totals.hours, 1) }}</td>
              <td class="r">{{ int(list.data.totals.items_brought) }}</td>
              <td class="r">{{ int(list.data.totals.items_listed) }}</td>
              <td class="r">{{ int(list.data.totals.handed_14d) }}</td>
              <td class="r">{{ list.data.totals.hours_per_handed == null ? '—' : num(list.data.totals.hours_per_handed, 2) }}</td>
              <td colspan="2" class="sub">
                доля переданного {{ pct(list.data.totals.handed_share_pct) }} · цель 30%
              </td>
            </tr>
          </template>
        </DataTable>
      </Section>

      <Section v-if="monthRows.length" title="По месяцам" explain="Месяц берётся по дате записи. «Передано» считается только у строк, где поле уже заполнено.">
        <DataTable :columns="monthCols" :rows="monthRows" row-key="month" dense>
          <template #cell-month="{ row }">{{ monthShort(row.month) }}</template>
          <template #cell-hours="{ row }">{{ num(row.hours, 1) }}</template>
          <template #cell-hours_per_handed="{ row }">{{ row.hours_per_handed == null ? '—' : num(row.hours_per_handed, 2) }}</template>
          <template #cell-hours_per_listed="{ row }">{{ row.hours_per_listed == null ? '—' : num(row.hours_per_listed, 2) }}</template>
        </DataTable>
      </Section>
    </template>
  </AsyncBlock>
</template>

<style scoped>
.bar {
  display: flex;
  align-items: flex-end;
  gap: var(--s-3);
  flex-wrap: wrap;
  margin-bottom: var(--s-4);
}
.bar .lede {
  flex: 1 1 320px;
}
.form {
  margin-bottom: var(--s-4);
}
.form__h {
  font-size: var(--t-h2);
  margin-bottom: var(--s-3);
}
.fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: var(--s-3) var(--s-4);
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--s-1);
  margin: 0;
}
.field > span:first-child {
  font-weight: 600;
  font-size: var(--t-sm);
}
.field.wide {
  grid-column: 1 / -1;
}
.form__actions {
  display: flex;
  gap: var(--s-2);
  margin-top: var(--s-4);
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
  background: var(--warn-tint);
  color: var(--ink);
  font-size: var(--t-body);
  line-height: 1.45;
}
.plashka b {
  color: var(--warn);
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
.filt {
  margin-bottom: var(--s-3);
}
.mark {
  font-weight: 600;
}
.pend {
  display: block;
  font-size: var(--t-cap);
  font-weight: 700;
  color: var(--warn);
  white-space: nowrap;
}
:deep(tr.pending td) {
  background: color-mix(in srgb, var(--warn-tint) 55%, transparent);
}
.quick {
  display: inline-flex;
  gap: var(--s-1);
  align-items: center;
}
.quick input {
  width: 72px;
  min-height: 32px;
  padding: 4px 8px;
  text-align: right;
}
.quick .btn {
  min-height: 32px;
  padding: 0 10px;
}
.early {
  color: var(--muted);
  font-size: var(--t-sm);
  white-space: nowrap;
}
.cmt {
  color: var(--muted);
  font-size: var(--t-sm);
}
.acts {
  display: flex;
  gap: var(--s-2);
  white-space: nowrap;
}
.ib {
  background: none;
  border: 0;
  padding: 0;
  font-size: var(--t-sm);
  font-weight: 600;
  color: var(--primary-deep);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.ib.danger {
  color: var(--danger);
}
.r {
  text-align: right;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.sub {
  color: var(--muted);
  font-weight: 500;
  font-size: var(--t-sm);
}
:deep(.section + .section) {
  margin-top: var(--s-4);
}
@media (max-width: 720px) {
  .fields {
    grid-template-columns: 1fr 1fr;
  }
  .form__actions .btn {
    flex: 1;
  }
  /* Тач-таргеты (15 H5): раздел «вписать с телефона после ивента». Инлайн-ввод «передано»
     и «Ок» 32px → 44px; «Изменить/Удалить» в столбик, по 44px, «Удалить» необратимо. */
  .quick input,
  .quick .btn {
    min-height: 44px;
  }
  .quick input {
    width: 84px;
  }
  .acts {
    flex-direction: column;
    align-items: stretch;
    gap: 0;
  }
  .ib {
    display: inline-flex;
    align-items: center;
    min-height: 44px;
    padding: 0 var(--s-3);
  }
}
</style>
