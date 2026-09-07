<script setup lang="ts">
/**
 * «Бухгалтерский» список: подпись слева, цифра справа, серое пояснение под подписью — ровно
 * так читалась Сводка в Excel (B = что, C = сколько, D = серый комментарий). Не сетка карточек:
 * одинаковых плиток с иконкой тут нечего показывать, а колонка чисел под одной линейкой
 * сравнивается глазом лучше любых плиток.
 */
export interface LedgerRow {
  key: string
  label: string
  value: string
  hint?: string
  /** Итоговая строка блока: жирнее и с линией сверху. */
  strong?: boolean
  /** Приглушить цифру (прочерк / нет данных). */
  dim?: boolean
}
defineProps<{ rows: LedgerRow[] }>()
</script>

<template>
  <dl class="ledger">
    <div v-for="r in rows" :key="r.key" class="ledger__row" :class="{ strong: r.strong }">
      <dt class="ledger__label">
        <span>{{ r.label }}</span>
        <span v-if="r.hint" class="hint">{{ r.hint }}</span>
      </dt>
      <dd class="ledger__value" :class="{ dim: r.dim }">{{ r.value }}</dd>
    </div>
  </dl>
</template>

<style scoped>
.ledger {
  margin: 0;
  display: grid;
  gap: 0;
}
.ledger__row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--s-2) var(--s-4);
  align-items: baseline;
  padding: var(--s-2) 0;
  border-bottom: 1px solid var(--line);
}
.ledger__row:last-child {
  border-bottom: 0;
}
.ledger__row.strong {
  border-top: 2px solid var(--line);
  margin-top: var(--s-1);
}
.ledger__row.strong .ledger__value,
.ledger__row.strong .ledger__label > span:first-child {
  font-weight: 700;
}
.ledger__label {
  display: grid;
  gap: 2px;
  min-width: 0;
  font-size: 14px;
}
.ledger__value {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  text-align: right;
}
.ledger__value.dim {
  color: var(--muted);
  font-weight: 500;
}
</style>
