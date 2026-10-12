<script setup lang="ts">
import { computed } from 'vue'

/**
 * Список вариантов строками (DESIGN.md: длинный список — строки, а не облако чипов). Нативные
 * радио и галки: стрелки, пробел и скринридер работают сами, выбор ничего не отправляет и
 * дальше не переключает, так что стрелочная навигация радиогруппы тут безопасна.
 *
 * `multiple` + `max`: при достигнутом потолке невыбранные варианты выключаются, а подсказка
 * `limitHint` объясняет почему (иначе выключенная строка выглядит сломанной).
 */
const props = withDefaults(
  defineProps<{
    name: string
    legend: string
    /** Подпись группы видна только скринридеру: на экране её роль играет заголовок. */
    legendHidden?: boolean
    options: { value: string; label: string; sub?: string }[]
    modelValue: string | string[] | null
    multiple?: boolean
    max?: number
    limitHint?: string
  }>(),
  { legendHidden: true, multiple: false, max: 0, limitHint: '' },
)
const emit = defineEmits<{ 'update:modelValue': [value: string | string[]] }>()

const selected = computed<string[]>(() => {
  const v = props.modelValue
  if (Array.isArray(v)) return v
  return v ? [v] : []
})

const atLimit = computed(() => props.multiple && props.max > 0 && selected.value.length >= props.max)

function isOn(value: string): boolean {
  return selected.value.includes(value)
}

function onChange(value: string, checked: boolean) {
  if (!props.multiple) {
    emit('update:modelValue', value)
    return
  }
  const next = checked
    ? [...selected.value, value]
    : selected.value.filter((v) => v !== value)
  emit('update:modelValue', next)
}
</script>

<template>
  <fieldset class="mb-rows">
    <legend :class="legendHidden ? 'mb-sr' : 'mb-label'">{{ legend }}</legend>
    <label
      v-for="o in options"
      :key="o.value"
      class="mb-row"
      :class="{ 'mb-row--check': multiple }"
    >
      <input
        :type="multiple ? 'checkbox' : 'radio'"
        :name="name"
        :value="o.value"
        :checked="isOn(o.value)"
        :disabled="multiple && atLimit && !isOn(o.value)"
        @change="onChange(o.value, ($event.target as HTMLInputElement).checked)"
      />
      <span class="mb-row__box" aria-hidden="true"></span>
      <span class="mb-row__dot" aria-hidden="true"></span>
      <span class="mb-row__text">
        <span>{{ o.label }}</span>
        <span v-if="o.sub" class="mb-row__sub">{{ o.sub }}</span>
      </span>
    </label>
    <slot />
    <p v-if="atLimit && limitHint" class="mb-help" role="status">{{ limitHint }}</p>
  </fieldset>
</template>
