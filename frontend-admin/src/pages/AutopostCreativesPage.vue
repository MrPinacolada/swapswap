<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { listCreativeTemplates, type AutopostCreativeTemplate, type AutopostKind } from '../api/autopost'
import { EmptyState, PageHeader, SubNav } from '../components/ui'
import { AUTOPOST_SUBNAV, KIND_LABEL } from '../lib/autopost'
import { plural } from '../lib/format'
import { toast } from '../stores/toast'

/**
 * §7 «Шаблоны креативов» — только просмотр. Шаблоны заливает скрипт один раз и не меняет (§3.2):
 * новый дизайн = новый ключ, выключение — флагом из миграции. Поэтому здесь нет ни одной кнопки.
 */
const rows = ref<AutopostCreativeTemplate[]>([])
const loading = ref(true)
const failed = ref(false)

async function load(): Promise<void> {
  loading.value = true
  try {
    rows.value = await listCreativeTemplates()
    failed.value = false
  } catch (e) {
    failed.value = true
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

const groups = computed(() =>
  (['daily_look', 'deal_done'] as AutopostKind[]).map((k) => {
    const items = rows.value
      .filter((r) => r.kind === k)
      .sort((a, b) => Number(b.is_active) - Number(a.is_active) || a.key.localeCompare(b.key))
    return { kind: k, items, active: items.filter((r) => r.is_active).length }
  }),
)

function slots(layouts: number[]): string {
  const sorted = [...layouts].sort((a, b) => a - b)
  if (!sorted.length) return 'раскладок нет'
  return `мест под фото: ${sorted.join(', ')}`
}
</script>

<template>
  <PageHeader
    title="Автопостинг"
    subtitle="Подложки, на которые генератор кладёт фото и текст. Заливаются скриптом один раз и не меняются: новый дизайн получает новый ключ."
  />
  <SubNav :items="AUTOPOST_SUBNAV" aria-label="Разделы автопостинга" class="section-nav" />

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <EmptyState v-else-if="failed" text="Не удалось загрузить шаблоны креативов.">
    <button class="btn small ghost" type="button" @click="load">Повторить</button>
  </EmptyState>
  <EmptyState
    v-else-if="!rows.length"
    text="Шаблонов креативов пока нет."
    hint="Их заливает скрипт upload_autopost_creatives.py из backend/assets/autopost. Без активного шаблона посты не собираются."
  />
  <template v-else>
    <section v-for="g in groups" :key="g.kind" class="group" :aria-labelledby="`cr-${g.kind}`">
      <div class="group__head">
        <h2 :id="`cr-${g.kind}`">{{ KIND_LABEL[g.kind] }}</h2>
        <span class="muted cap">
          {{ plural(g.items.length, 'шаблон', 'шаблона', 'шаблонов') }}, активных {{ g.active }}
        </span>
      </div>
      <p v-if="!g.items.length" class="muted cap">Шаблонов этого вида нет: посты этого вида не соберутся.</p>
      <p v-else-if="!g.active" class="warn-line cap">Ни одного активного: посты этого вида не соберутся.</p>
      <ul v-if="g.items.length" class="grid">
        <li v-for="c in g.items" :key="c.id" class="tile" :class="{ off: !c.is_active }">
          <a :href="c.png_url" target="_blank" rel="noopener" class="tile__img" :aria-label="`Открыть ${c.key} целиком`">
            <img :src="c.png_url" alt="" loading="lazy" />
          </a>
          <div class="tile__meta">
            <span class="mono">{{ c.key }}</span>
            <span class="badge" :class="c.is_active ? 'green' : 'grey'">{{ c.is_active ? 'активен' : 'выключен' }}</span>
          </div>
          <span class="cap muted">{{ slots(c.layouts) }}</span>
        </li>
      </ul>
    </section>
  </template>
</template>

<style scoped>
.section-nav {
  margin-bottom: var(--s-5);
}
.group {
  margin-bottom: var(--s-6);
}
.group__head {
  display: flex;
  align-items: baseline;
  gap: var(--s-3);
  flex-wrap: wrap;
  margin-bottom: var(--s-3);
}
.cap {
  font-size: var(--t-cap);
}
.warn-line {
  color: var(--warn);
  font-weight: 600;
  margin-bottom: var(--s-3);
}
.grid {
  list-style: none;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: var(--s-4);
}
.tile {
  display: grid;
  gap: var(--s-2);
  align-content: start;
}
.tile__img {
  display: block;
  border-radius: var(--r-md);
  overflow: hidden;
  border: 1px solid var(--line);
  background: var(--surface-sunk);
  box-shadow: var(--shadow-card);
}
.tile__img img {
  width: 100%;
  aspect-ratio: 4 / 5;
  object-fit: cover;
}
.tile.off .tile__img {
  opacity: 0.55;
}
.tile__meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--s-2);
}
.mono {
  font-family: ui-monospace, 'SF Mono', Menlo, Consolas, monospace;
  font-size: var(--t-cap);
  font-weight: 600;
  overflow-wrap: anywhere;
}
</style>
