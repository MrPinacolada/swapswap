<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import {
  ACQUISITION_CSV,
  createAcquisition,
  deleteAcquisition,
  listAcquisition,
  updateAcquisition,
} from '../../api/money'
import { CHANNELS, channelLabel, dateRu, int, num, pct, rub, todayIso } from '../../lib/money'
import { toast } from '../../stores/toast'
import type { AcquisitionListOut, AcquisitionRowIn, AcquisitionRowOut } from '../../types'
import AsyncBlock from '../ui/AsyncBlock.vue'
import DataTable from '../ui/DataTable.vue'
import EmptyState from '../ui/EmptyState.vue'
import Section from '../ui/Section.vue'
import type { Column } from '../ui/contracts'
import { useBlock } from '../ui/useBlock'
import CsvButton from './CsvButton.vue'

/**
 * Лист «Реклама и офлайн». Одна строка = одна форма (мобильный ввод «сразу после ивента»):
 * дата по умолчанию сегодня, канал — те же четыре значения, что в Excel-списке. ₽ за
 * пользователя и за вещь считает бэк, прочерк при нуле.
 */
const route = useRoute()
const router = useRouter()

const from = ref('')
const to = ref('')
const list = useBlock<AcquisitionListOut>(() => listAcquisition(from.value || undefined, to.value || undefined))

function blank(): AcquisitionRowIn {
  return {
    spent_on: todayIso(),
    channel: 'offline_event',
    title: '',
    money_rub: 0,
    hours: null,
    users_came: null,
    reached_feed: null,
    items_brought: null,
    comment: '',
  }
}

/** Пустой input → null («не заполнено»), не 0 (BA 02 §0). */
function optInt(v: unknown): number | null {
  if (v == null || v === '') return null
  const n = Math.round(Number(v))
  return Number.isFinite(n) ? n : null
}
function optNum(v: unknown): number | null {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}
const form = reactive<AcquisitionRowIn>(blank())
const editingId = ref<number | null>(null)
const formOpen = ref(false)
const saving = ref(false)
const formEl = ref<HTMLElement | null>(null)

onMounted(() => {
  void list.load()
  // «+ Добавить событие/трату» со Сводки: форма сразу открыта, дата — сегодня (04-ux §1.4).
  if (route.query.add === '1') {
    openNew()
    void router.replace({ path: route.path })
  }
})

function openNew(): void {
  Object.assign(form, blank())
  editingId.value = null
  formOpen.value = true
  void nextTick(() => formEl.value?.querySelector<HTMLInputElement>('input')?.focus())
}
function openEdit(r: AcquisitionRowOut): void {
  Object.assign(form, {
    spent_on: r.spent_on,
    channel: r.channel,
    title: r.title ?? '',
    money_rub: r.money_rub,
    hours: r.hours,
    users_came: r.users_came,
    reached_feed: r.reached_feed,
    items_brought: r.items_brought,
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

function payload(): AcquisitionRowIn {
  return {
    ...form,
    title: form.title?.trim() || null,
    comment: form.comment?.trim() || null,
    money_rub: Math.round(Number(form.money_rub) || 0),
    hours: optNum(form.hours),
    users_came: optInt(form.users_came),
    reached_feed: optInt(form.reached_feed),
    items_brought: optInt(form.items_brought),
  }
}

async function save(): Promise<void> {
  if (saving.value) return
  const body = payload()
  if (!body.spent_on) return toast.warn('Нужна дата.')
  if (body.reached_feed != null && body.users_came != null && body.reached_feed > body.users_came)
    return toast.warn('«Дошли до ленты» не может быть больше, чем «пришло пользователей».')
  saving.value = true
  try {
    if (editingId.value == null) {
      await createAcquisition(body)
      toast.ok('Строка добавлена')
    } else {
      await updateAcquisition(editingId.value, body)
      toast.ok('Сохранили')
    }
    cancel()
    await list.load()
  } catch (e) {
    toast.err(e)
  } finally {
    saving.value = false
  }
}

/** id строки, которая удаляется прямо сейчас: второй клик по «Удалить» до ответа давал 404-тост (15 L10). */
const removing = ref<number | null>(null)
async function remove(r: AcquisitionRowOut): Promise<void> {
  if (removing.value != null) return
  if (!confirm(`Удалить строку «${r.title || channelLabel(r.channel)}» от ${dateRu(r.spent_on)}?`)) return
  removing.value = r.id
  try {
    await deleteAcquisition(r.id)
    toast.ok('Удалили')
    await list.load()
  } catch (e) {
    toast.err(e)
  } finally {
    removing.value = null
  }
}

const cols: Column[] = [
  { key: 'spent_on', label: 'Дата', nowrap: true },
  { key: 'channel', label: 'Канал', nowrap: true },
  { key: 'title', label: 'Название' },
  { key: 'money_rub', label: 'Деньгами, ₽', align: 'right', format: 'rub' },
  { key: 'hours', label: 'Часов', align: 'right' },
  { key: 'users_came', label: 'Пришло пользователей', align: 'right', format: 'int' },
  { key: 'reached_feed', label: 'Дошли до ленты', align: 'right', format: 'int' },
  { key: 'items_brought', label: 'Привезли вещей', align: 'right', format: 'int' },
  { key: 'rub_per_user', label: '₽ за пользователя', align: 'right', format: 'rub' },
  { key: 'rub_per_item', label: '₽ за вещь', align: 'right', format: 'rub' },
  { key: 'comment', label: 'Комментарий' },
  { key: '_a', label: '', width: '1%' },
]
const rows = computed(() => list.data?.rows ?? [])

const chanCols: Column[] = [
  { key: 'channel', label: 'Канал' },
  { key: 'money_rub', label: 'Деньгами, ₽', align: 'right', format: 'rub' },
  { key: 'users_came', label: 'Пользователей', align: 'right', format: 'int' },
  { key: 'items_brought', label: 'Вещей', align: 'right', format: 'int' },
  { key: 'rub_per_user', label: '₽ за пользователя', align: 'right', format: 'rub' },
  { key: 'rub_per_item', label: '₽ за вещь', align: 'right', format: 'rub' },
]
/** Бэк отдаёт ровно четыре строки в порядке Excel (VK → Telegram → Другая → Офлайн). */
const chanRows = computed(() => list.data?.by_channel ?? [])
</script>

<template>
  <div class="bar">
    <form class="filters" @submit.prevent="list.load()">
      <label class="fld">
        С
        <input v-model="from" type="date" />
      </label>
      <label class="fld">
        По
        <input v-model="to" type="date" />
      </label>
      <button class="btn small ghost" type="submit" :disabled="list.loading">Показать</button>
    </form>
    <div class="spacer" />
    <CsvButton :path="ACQUISITION_CSV" filename="swap-реклама-и-офлайн.csv" />
    <button v-if="!formOpen" class="btn small" type="button" @click="openNew">+ Добавить событие/трату</button>
  </div>

  <form v-if="formOpen" ref="formEl" class="card form" @submit.prevent="save">
    <h2 class="form__h">{{ editingId == null ? 'Новая строка' : 'Правка строки' }}</h2>
    <div class="fields">
      <label class="field">
        <span>Дата</span>
        <input v-model="form.spent_on" type="date" required />
      </label>
      <label class="field">
        <span>Канал</span>
        <select v-model="form.channel">
          <option v-for="c in CHANNELS" :key="c.key" :value="c.key">{{ c.label }}</option>
        </select>
      </label>
      <label class="field wide">
        <span>Название</span>
        <input v-model="form.title" type="text" maxlength="120" placeholder="КультТорг" />
      </label>
      <label class="field">
        <span>Деньгами, ₽</span>
        <input v-model.number="form.money_rub" type="number" min="0" step="1" inputmode="numeric" />
        <span class="hint">Событие целиком: участие, печать, транспорт, материалы.</span>
      </label>
      <label class="field">
        <span>Часов</span>
        <!-- step 0.01: бэк принимает два знака (Numeric(6,2)); шаг 0.5 не пропускал бы 0,3. -->
        <input v-model.number="form.hours" type="number" min="0" step="0.01" inputmode="decimal" />
        <span class="hint">В ₽ за пользователя не входят.</span>
      </label>
      <label class="field">
        <span>Пришло пользователей</span>
        <input v-model.number="form.users_came" type="number" min="0" step="1" inputmode="numeric" />
      </label>
      <label class="field">
        <span>Дошли до ленты</span>
        <input v-model.number="form.reached_feed" type="number" min="0" step="1" inputmode="numeric" />
      </label>
      <label class="field">
        <span>Привезли вещей</span>
        <input v-model.number="form.items_brought" type="number" min="0" step="1" inputmode="numeric" />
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
      <EmptyState
        v-if="!rows.length"
        text="Пока ни одной траты и ни одного события"
        hint="Впиши первое, хотя бы часы: они тоже себестоимость, даже если денег не было."
      >
        <button class="btn small" type="button" @click="openNew">+ Добавить событие/трату</button>
      </EmptyState>

      <Section
        v-else
        title="Строки"
        explain="Реклама = VK + Telegram + другая. Офлайн = событие целиком: участие, печать, транспорт, материалы. Часы не входят в ₽ за пользователя."
      >
        <DataTable :columns="cols" :rows="rows" row-key="id" dense>
          <template #cell-spent_on="{ row }">{{ dateRu(row.spent_on) }}</template>
          <template #cell-channel="{ row }">{{ row.channel_title || channelLabel(row.channel) }}</template>
          <template #cell-title="{ row }"><span class="ttl">{{ row.title || '—' }}</span></template>
          <template #cell-hours="{ row }">{{ row.hours == null ? '—' : num(row.hours, 1) }}</template>
          <template #cell-comment="{ row }"><span class="cmt">{{ row.comment || '' }}</span></template>
          <template #cell-_a="{ row }">
            <div class="acts">
              <button class="ib" type="button" @click="openEdit(row)">Изменить</button>
              <button class="ib danger" type="button" :disabled="removing === row.id" @click="remove(row)">Удалить</button>
            </div>
          </template>
          <template #footer>
            <tr>
              <td colspan="3">ИТОГО</td>
              <td class="r">{{ rub(list.data.totals.money_rub) }}</td>
              <td class="r">{{ num(list.data.totals.hours, 1) }}</td>
              <td class="r">{{ int(list.data.totals.users_came) }}</td>
              <td class="r">{{ int(list.data.totals.reached_feed) }}<span v-if="list.data.totals.feed_share_pct != null" class="sub"> · {{ pct(list.data.totals.feed_share_pct) }}</span></td>
              <td class="r">{{ int(list.data.totals.items_brought) }}</td>
              <td class="r">{{ rub(list.data.totals.rub_per_user) }}</td>
              <td class="r">{{ rub(list.data.totals.rub_per_item) }}</td>
              <td colspan="2" />
            </tr>
          </template>
        </DataTable>
      </Section>

      <Section v-if="rows.length" title="По каналам" explain="Порядок как в Excel: реклама тремя каналами, офлайн отдельно.">
        <DataTable :columns="chanCols" :rows="chanRows" row-key="channel" dense>
          <template #cell-channel="{ row }">{{ row.channel_title || channelLabel(row.channel) }}</template>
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
.filters {
  display: flex;
  align-items: flex-end;
  gap: var(--s-3);
  flex-wrap: wrap;
}
.fld {
  display: flex;
  flex-direction: column;
  gap: var(--s-1);
  font-size: var(--t-cap);
  font-weight: 600;
  color: var(--muted);
}
.fld input {
  min-height: 34px;
  padding: 6px 10px;
  width: auto;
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
.ttl {
  font-weight: 600;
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
.sub {
  color: var(--muted);
  font-weight: 500;
  font-size: var(--t-sm);
}
.r {
  text-align: right;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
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
  /* Тач-таргеты (15 H5): раздел задуман «вписать с телефона после ивента», а «Удалить»
     необратимо и стояло вплотную к «Изменить» в 18px строке. В столбик, по 44px каждая. */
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
  .fld input {
    min-height: 44px;
  }
}
</style>
