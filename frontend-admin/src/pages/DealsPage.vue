<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listDeals, listPostDisputes } from '../api/deals'
import { fmtDate } from '../lib/format'
import { toast } from '../stores/toast'
import type { AdminDealListItem } from '../types'

// D-59: две очереди — обычные споры (DISPUTED) и пост-споры по авто-закрытым сделкам.
const tab = ref<'disputes' | 'post'>('disputes')
const deals = ref<AdminDealListItem[]>([])
const loading = ref(true)

async function load(): Promise<void> {
  loading.value = true
  try {
    deals.value = tab.value === 'post' ? await listPostDisputes() : await listDeals('DISPUTED')
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
function switchTab(next: 'disputes' | 'post'): void {
  if (tab.value === next) return
  tab.value = next
  void load()
}
onMounted(load)
</script>

<template>
  <div class="page-head">
    <h1>Споры</h1>
    <div class="tabs">
      <button
        class="btn small"
        :class="tab === 'disputes' ? '' : 'ghost'"
        type="button"
        @click="switchTab('disputes')"
      >
        Открытые
      </button>
      <button
        class="btn small"
        :class="tab === 'post' ? '' : 'ghost'"
        type="button"
        @click="switchTab('post')"
      >
        Пост-споры
      </button>
    </div>
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!deals.length" class="empty">
    {{ tab === 'post' ? 'Открытых пост-споров нет.' : 'Открытых споров нет.' }}
  </div>
  <table v-else class="table">
    <thead>
      <tr>
        <th />
        <th>Вещь</th>
        <th>Отдаёт</th>
        <th>Забирает</th>
        <th>Открыт</th>
        <th />
      </tr>
    </thead>
    <tbody>
      <tr v-for="d in deals" :key="d.deal_id">
        <td>
          <img v-if="d.item_photo_url" :src="d.item_photo_url" class="thumb" alt="" />
          <div v-else class="thumb" />
        </td>
        <td><strong>{{ d.item_title }}</strong></td>
        <td>{{ d.giver.name ?? '—' }}</td>
        <td>{{ d.receiver.name ?? '—' }}</td>
        <td class="muted">
          {{
            tab === 'post'
              ? (d.post_dispute_opened_at ? fmtDate(d.post_dispute_opened_at) : '—')
              : (d.disputed_at ? fmtDate(d.disputed_at) : '—')
          }}
        </td>
        <td>
          <RouterLink class="btn small ghost link" :to="`/deals/${d.deal_id}`">Разобрать</RouterLink>
        </td>
      </tr>
    </tbody>
  </table>
</template>

<style scoped>
.link {
  text-decoration: none;
}
.tabs {
  display: flex;
  gap: 8px;
}
</style>
