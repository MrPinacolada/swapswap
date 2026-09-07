<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref } from 'vue'

import {
  FIXED_COSTS_CSV,
  createFixedCost,
  deleteFixedCost,
  listFixedCosts,
  updateFixedCost,
} from '../../api/money'
import { PERIODS, periodLabel, rub } from '../../lib/money'
import { toast } from '../../stores/toast'
import type { FixedCostIn, FixedCostOut, FixedCostsListOut } from '../../types'
import AsyncBlock from '../ui/AsyncBlock.vue'
import DataTable from '../ui/DataTable.vue'
import EmptyState from '../ui/EmptyState.vue'
import Section from '../ui/Section.vue'
import type { Column } from '../ui/contracts'
import { useBlock } from '../ui/useBlock'
import CsvButton from './CsvButton.vue'

/**
 * Лист «Постоянные». Отличие от Excel (BA 02 §A3): вводится СЫРАЯ сумма за период, «в месяц»
 * — производная бэка (годовую ÷ 12). Буквальная копия заголовка «В месяц, ₽» как поля ввода
 * воспроизвела бы ловушку двойного деления, которую бэк как раз должен убрать.
 */
const list = useBlock<FixedCostsListOut>(() => listFixedCosts())
onMounted(() => void list.load())

function blank(): FixedCostIn {
  return { title: '', period: 'monthly', amount_rub: 0, comment: '' }
}
const form = reactive<FixedCostIn>(blank())
const editingId = ref<number | null>(null)
const formOpen = ref(false)
const saving = ref(false)
const formEl = ref<HTMLElement | null>(null)

function openNew(): void {
  Object.assign(form, blank())
  editingId.value = null
  formOpen.value = true
  void nextTick(() => formEl.value?.querySelector<HTMLInputElement>('input')?.focus())
}
function openEdit(r: FixedCostOut): void {
  Object.assign(form, { title: r.title, period: r.period, amount_rub: r.amount_rub, comment: r.comment ?? '' })
  editingId.value = r.id
  formOpen.value = true
  void nextTick(() => formEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
}
function cancel(): void {
  formOpen.value = false
  editingId.value = null
}

async function save(): Promise<void> {
  if (saving.value) return
  const body: FixedCostIn = {
    title: form.title.trim(),
    period: form.period,
    amount_rub: Math.round(Number(form.amount_rub) || 0),
    comment: form.comment?.trim() || null,
  }
  if (!body.title) return toast.warn('Напиши, что это за расход.')
  if (body.amount_rub <= 0) return toast.warn('Сумма должна быть больше нуля.')
  saving.value = true
  try {
    if (editingId.value == null) await createFixedCost(body)
    else await updateFixedCost(editingId.value, body)
    toast.ok('Сохранили')
    cancel()
    await list.load()
  } catch (e) {
    toast.err(e)
  } finally {
    saving.value = false
  }
}

/** id строки, которая удаляется прямо сейчас: второй клик до ответа давал 404-тост (15 L10). */
const removing = ref<number | null>(null)
async function remove(r: FixedCostOut): Promise<void> {
  if (removing.value != null) return
  if (!confirm(`Удалить «${r.title}»?`)) return
  removing.value = r.id
  try {
    await deleteFixedCost(r.id)
    toast.ok('Удалили')
    await list.load()
  } catch (e) {
    toast.err(e)
  } finally {
    removing.value = null
  }
}

const monthlyPreview = computed(() => {
  const a = Number(form.amount_rub) || 0
  return form.period === 'yearly' ? a / 12 : a
})

const cols: Column[] = [
  { key: 'title', label: 'Что' },
  { key: 'period', label: 'Как часто', nowrap: true },
  { key: 'amount_rub', label: 'Сумма, ₽', align: 'right', format: 'rub' },
  { key: 'monthly_rub', label: 'В месяц, ₽', align: 'right', format: 'rub' },
  { key: 'comment', label: 'Комментарий' },
  { key: '_a', label: '', width: '1%' },
]
const rows = computed(() => list.data?.rows ?? [])
</script>

<template>
  <div class="bar">
    <p class="lede">
      Что платится и при нуле пользователей: сервер, домен, подписки. На человека не делится: это
      честная граница между «продукт живёт» и «продукт стоит».
    </p>
    <div class="spacer" />
    <CsvButton :path="FIXED_COSTS_CSV" filename="swap-постоянные.csv" />
    <button v-if="!formOpen" class="btn small" type="button" @click="openNew">+ Добавить расход</button>
  </div>

  <form v-if="formOpen" ref="formEl" class="card form" @submit.prevent="save">
    <h2 class="form__h">{{ editingId == null ? 'Новый расход' : 'Правка' }}</h2>
    <div class="fields">
      <label class="field wide">
        <span>Что</span>
        <input v-model="form.title" type="text" maxlength="120" placeholder="Хостинг / сервер" required />
      </label>
      <label class="field">
        <span>Как часто</span>
        <select v-model="form.period">
          <option v-for="p in PERIODS" :key="p.key" :value="p.key">{{ p.label }}</option>
        </select>
      </label>
      <label class="field">
        <span>Сумма, ₽</span>
        <input v-model.number="form.amount_rub" type="number" min="1" step="1" inputmode="numeric" required />
        <span class="hint">
          {{ form.period === 'yearly' ? `Годовую вписывай целиком, на 12 делим сами: ${rub(monthlyPreview)} в месяц.` : 'За один месяц.' }}
        </span>
      </label>
      <label class="field wide">
        <span>Комментарий</span>
        <input v-model="form.comment" type="text" maxlength="500" placeholder="растёт с числом вещей" />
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
        v-if="list.data.empty || !rows.length"
        text="Постоянные не расписаны"
        hint="По дашборду сейчас около 2 800 ₽/мес. Распиши, из чего: сервер, домен, Apple Developer, SMS-абонплата, хранилище фото."
      >
        <button class="btn small" type="button" @click="openNew">+ Добавить расход</button>
      </EmptyState>

      <Section v-else title="Постоянные" explain="Годовые платежи пересчитаны в месячные (÷ 12). Сами звонки и коды входа живут на вкладке «Фичи», здесь только абонплата.">
        <DataTable :columns="cols" :rows="rows" row-key="id" dense>
          <template #cell-title="{ row }"><span class="ttl">{{ row.title }}</span></template>
          <template #cell-period="{ row }">{{ periodLabel(row.period) }}</template>
          <template #cell-comment="{ row }"><span class="cmt">{{ row.comment || '' }}</span></template>
          <template #cell-_a="{ row }">
            <div class="acts">
              <button class="ib" type="button" @click="openEdit(row)">Изменить</button>
              <button class="ib danger" type="button" :disabled="removing === row.id" @click="remove(row)">Удалить</button>
            </div>
          </template>
          <template #footer>
            <tr>
              <td colspan="3">ИТОГО в месяц</td>
              <td class="r">{{ rub(list.data.monthly_total_rub) }}</td>
              <td colspan="2" />
            </tr>
          </template>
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
.r {
  text-align: right;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
@media (max-width: 720px) {
  .fields {
    grid-template-columns: 1fr 1fr;
  }
  .form__actions .btn {
    flex: 1;
  }
  /* Тач-таргеты (15 H5): «Удалить» необратимо; в столбик, по 44px каждая. */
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
