<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { listUserReports, resolveUserReport } from '../api/userReports'
import MoodReportsTab from '../components/MoodReportsTab.vue'
import StylistReportsTab from '../components/StylistReportsTab.vue'
import { SubNav, type SubNavItem } from '../components/ui'
import { fmtDate } from '../lib/format'
import { toast } from '../stores/toast'
import type { AdminUserReportItem, UserReportReason, UserReportResolution } from '../types'

// D-63: очередь жалоб на пользователей. Открытые по умолчанию; сортировку задаёт бэк
// (больше уникальных репортёров на цель — выше, потом новизна). Вкладка «Нить» (волна 4, 5.3) —
// жалобы на ответы Нити, своя очередь; «Мудборд» (волна 5, 9.4) — жалобы на коллаж. Раздел в адресе
// (`?section=`), как вкладки «Моды».
type Section = 'people' | 'stylist' | 'mood'
const route = useRoute()
const router = useRouter()
const pick = (v: unknown): Section => (v === 'stylist' || v === 'mood' ? v : 'people')
const section = ref<Section>(pick(route.query.section))
const sections: SubNavItem[] = [
  { key: 'people', label: 'Люди' },
  { key: 'stylist', label: 'Нить' },
  { key: 'mood', label: 'Мудборд' },
]
function setSection(next: string): void {
  section.value = pick(next)
  void router.replace({ query: section.value === 'people' ? {} : { section: section.value } })
}

const tab = ref<'open' | 'resolved'>('open')
const reports = ref<AdminUserReportItem[]>([])
const loading = ref(true)
const busy = ref(false)

const REASON: Record<UserReportReason, string> = {
  HARASSMENT: 'Оскорбления',
  SCAM_NO_SHOW: 'Обман / не пришёл',
  INAPPROPRIATE_PROFILE: 'Неприемлемый профиль',
  INAPPROPRIATE_CONTENT: 'Неприемлемое фото или сообщение',
  SPAM: 'Спам',
  FAKE_ACCOUNT: 'Фейковый аккаунт',
  OTHER: 'Другое',
}

const RESOLUTION: Record<UserReportResolution, string> = {
  DISMISSED: 'Отклонена',
  WARNED: 'Предупреждение',
  BANNED: 'Бан',
}

async function load(): Promise<void> {
  loading.value = true
  try {
    reports.value = await listUserReports(tab.value === 'resolved')
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
function switchTab(next: 'open' | 'resolved'): void {
  if (tab.value === next) return
  tab.value = next
  void load()
}
onMounted(load)

async function resolve(r: AdminUserReportItem, resolution: UserReportResolution): Promise<void> {
  const who = r.target.name ?? `#${r.target.id}`
  const msg =
    resolution === 'BANNED'
      ? `Забанить ${who} на 30 дней? Жалоба закроется, пользователь не сможет забирать вещи.`
      : resolution === 'WARNED'
        ? `Отметить «предупреждение» для ${who}? Жалоба закроется.`
        : `Отклонить жалобу на ${who}? Действий по пользователю не будет.`
  if (!confirm(msg)) return
  busy.value = true
  try {
    await resolveUserReport(r.id, resolution)
    toast.ok('Жалоба рассмотрена')
    await load()
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="page-head">
    <h1>Жалобы</h1>
    <div v-if="section === 'people'" class="tabs">
      <button
        class="btn small"
        :class="tab === 'open' ? '' : 'ghost'"
        type="button"
        @click="switchTab('open')"
      >
        Открытые
      </button>
      <button
        class="btn small"
        :class="tab === 'resolved' ? '' : 'ghost'"
        type="button"
        @click="switchTab('resolved')"
      >
        Решённые
      </button>
    </div>
  </div>

  <SubNav
    :items="sections"
    :model-value="section"
    aria-label="Разделы жалоб"
    class="sections"
    @update:model-value="setSection"
  />

  <StylistReportsTab v-if="section === 'stylist'" />
  <MoodReportsTab v-else-if="section === 'mood'" />
  <div v-else-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!reports.length" class="empty">
    {{ tab === 'resolved' ? 'Решённых жалоб нет.' : 'Открытых жалоб нет.' }}
  </div>
  <table v-else class="table">
    <thead>
      <tr>
        <th>Кто</th>
        <th>На кого</th>
        <th>Причина</th>
        <th>Комментарий</th>
        <th>Когда</th>
        <th />
      </tr>
    </thead>
    <tbody>
      <tr v-for="r in reports" :key="r.id">
        <td>
          <div class="person">
            <img v-if="r.reporter.avatar_url" :src="r.reporter.avatar_url" class="ava" alt="" />
            <div v-else class="ava" />
            <span>{{ r.reporter.name ?? '—' }} <span class="muted">#{{ r.reporter.id }}</span></span>
          </div>
        </td>
        <td>
          <div class="person">
            <img v-if="r.target.avatar_url" :src="r.target.avatar_url" class="ava" alt="" />
            <div v-else class="ava" />
            <span>
              <strong>{{ r.target.name ?? '—' }}</strong>
              <span class="muted"> #{{ r.target.id }}</span>
              <span v-if="r.reporter_count > 1" class="badge danger count">
                {{ r.reporter_count }} жалоб.
              </span>
            </span>
          </div>
        </td>
        <td><span class="badge grey">{{ REASON[r.reason] }}</span></td>
        <td class="note muted">
          {{ r.note ?? '—' }}
          <!-- D-80: жалоба из чата ведёт прямо на нужное сообщение. Без этой ссылки модератор
               открывает сделку и ищет кадр глазами — а именно он исчезнет по ретеншну раньше
               остальной переписки. -->
          <RouterLink
            v-if="r.source_deal_id"
            class="anchor-link"
            :to="{
              path: `/deals/${r.source_deal_id}`,
              query: r.source_message_id ? { msg: String(r.source_message_id) } : {},
            }"
          >
            Открыть сообщение в сделке #{{ r.source_deal_id }} →
          </RouterLink>
        </td>
        <td class="muted">{{ fmtDate(r.created_at) }}</td>
        <td>
          <span v-if="r.resolution" class="badge" :class="r.resolution === 'BANNED' ? 'danger' : 'grey'">
            {{ RESOLUTION[r.resolution] }}
          </span>
          <div v-else class="actions">
            <button class="btn small ghost" type="button" :disabled="busy" @click="resolve(r, 'DISMISSED')">
              Отклонить
            </button>
            <button class="btn small ghost" type="button" :disabled="busy" @click="resolve(r, 'WARNED')">
              Предупредить
            </button>
            <button class="btn small danger" type="button" :disabled="busy" @click="resolve(r, 'BANNED')">
              Забанить 30д
            </button>
          </div>
        </td>
      </tr>
    </tbody>
  </table>
</template>

<style scoped>
.sections {
  margin-bottom: var(--s-5);
}
.tabs {
  display: flex;
  gap: 8px;
}
.person {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ava {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  object-fit: cover;
  background: var(--surface-sunk);
  flex: 0 0 auto;
}
.note {
  max-width: 260px;
  white-space: pre-wrap;
}
.anchor-link {
  display: inline-block;
  margin-top: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--primary);
}
.count {
  margin-left: 6px;
}
.actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
</style>
