<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import {
  addTarget,
  deleteTarget,
  listTargets,
  searchCandidates,
  sendTest,
  setTargetEnabled,
} from '../api/notifyTargets'
import { fmtDate } from '../lib/format'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'
import type { OpsNotifyCandidate, OpsNotifyTarget } from '../types'

// D-88: кому уходят служебные сигналы в Telegram (`services/ops_notify.OpsEvent`): просевший
// каталог магазина, черновик или сбой автопостинга, жалобы на Нить и на коллаж, остановка сборки
// коллажа и раз в неделю — просьбы об удалении её фото у провайдера. Сигналы посевных аккаунтов,
// сделок и вывоза ушли вместе с Даром 25.10.

const rows = ref<OpsNotifyTarget[]>([])
const loading = ref(true)
const busy = ref(false)
const query = ref('')
const found = ref<OpsNotifyCandidate[]>([])
const searching = ref(false)

const live = computed(() => rows.value.filter((r) => r.enabled && r.deliverable).length)
const broken = computed(() => rows.value.filter((r) => r.enabled && !r.deliverable))

async function load(): Promise<void> {
  loading.value = true
  try {
    rows.value = await listTargets()
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

let timer: number | undefined
watch(query, () => {
  window.clearTimeout(timer)
  timer = window.setTimeout(run, 250)
})
onMounted(run)

async function run(): Promise<void> {
  searching.value = true
  try {
    found.value = await searchCandidates(query.value)
  } catch (e) {
    toast.err(e)
  } finally {
    searching.value = false
  }
}

const added = computed(() => new Set(rows.value.map((r) => r.user_id)))

async function add(c: OpsNotifyCandidate): Promise<void> {
  busy.value = true
  try {
    rows.value = [...rows.value, await addTarget(c.user_id)]
    toast.ok(`${c.name ?? 'Адресат'} будет получать уведомления`)
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function toggle(r: OpsNotifyTarget): Promise<void> {
  busy.value = true
  try {
    const next = await setTargetEnabled(r.id, !r.enabled)
    rows.value = rows.value.map((x) => (x.id === next.id ? next : x))
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function remove(r: OpsNotifyTarget): Promise<void> {
  if (!confirm(`Убрать ${r.name ?? 'адресата'} из получателей?`)) return
  busy.value = true
  try {
    await deleteTarget(r.id)
    rows.value = rows.value.filter((x) => x.id !== r.id)
    toast.ok('Адресат убран')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function test(): Promise<void> {
  busy.value = true
  try {
    const { sent } = await sendTest()
    if (sent > 0) toast.ok(`Отправлено сообщений: ${sent}. Проверь Telegram.`)
    else toast.err(new Error('Никуда не ушло: проверь, что канал включён и адресат доставляем.'))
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
    <h1>Уведомления в Telegram</h1>
    <button class="btn" type="button" :disabled="busy" @click="test">Отправить тест</button>
  </div>

  <section class="card lead">
    <p>
      Сюда уходят служебные сигналы: каталог магазина просел, черновик автопостинга ждёт или пост не
      ушёл, жалоба на ответ Нити или на коллаж, сборка коллажа встала, просьбы об удалении фото у
      провайдера.
    </p>
    <p class="muted small">
      В сообщении нет персональных данных — только факт события и номер. Подробности видно здесь,
      в CRM: Telegram зарубежный, и данные людей туда не уезжают.
    </p>
  </section>

  <div v-if="loading" class="row"><div class="spinner" /></div>

  <template v-else>
    <div v-if="broken.length" class="warn card">
      <b>Уведомления не доходят.</b>
      <span v-for="r in broken" :key="r.id">
        {{ r.name ?? `#${r.user_id}` }}<template v-if="r.last_error">
          — {{ r.last_error }}, {{ r.last_error_at ? fmtDate(r.last_error_at) : '' }}</template
        >.
      </span>
      Обычно это значит, что бот заблокирован или отвязан в приложении.
    </div>
    <div v-else-if="!live" class="warn card">
      <b>Получателей нет.</b> Жалобу на Нить или на коллаж никто не увидит, пока не откроет
      вкладку CRM, а убрать такой ответ или коллаж нужно быстро.
    </div>

    <table v-if="rows.length" class="table">
      <thead>
        <tr>
          <th>Адресат</th>
          <th>Канал</th>
          <th>Последняя доставка</th>
          <th />
        </tr>
      </thead>
      <tbody>
        <tr v-for="r in rows" :key="r.id" :class="{ off: !r.enabled }">
          <td>
            <div class="name">{{ r.name ?? `#${r.user_id}` }}</div>
            <div class="muted small">добавлен {{ fmtDate(r.created_at) }}</div>
          </td>
          <td>
            <span class="badge" :class="r.deliverable ? 'green' : 'danger'">
              {{ r.deliverable ? 'Бот привязан' : 'Не доходит' }}
            </span>
          </td>
          <td class="muted small">
            {{ r.last_sent_at ? fmtDate(r.last_sent_at) : 'ещё не отправляли' }}
          </td>
          <td>
            <div class="actions">
              <button class="btn small ghost" type="button" :disabled="busy" @click="toggle(r)">
                {{ r.enabled ? 'Выключить' : 'Включить' }}
              </button>
              <!-- D-139 R-42: удаление — только супер-админ; бэк вернёт 403 остальным -->
              <button
                v-if="auth.isSuperadmin"
                class="btn small ghost"
                type="button"
                :disabled="busy"
                @click="remove(r)"
              >
                Убрать
              </button>
            </div>
          </td>
        </tr>
      </tbody>
    </table>

    <section class="card add">
      <h2>Добавить получателя</h2>
      <div class="field">
        <label for="nt-q">Поиск по имени или телефону</label>
        <input id="nt-q" v-model="query" type="search" placeholder="Например: Марина" />
        <span class="hint">
          Показаны люди, привязавшие бота в приложении. Добавить можно только модератора:
          остальные подключали бота под свои коды входа, а не под операционку платформы.
        </span>
      </div>

      <div v-if="searching" class="row"><div class="spinner" /></div>
      <p v-else-if="!found.length" class="muted">Никого не нашлось.</p>
      <div v-for="c in found" v-else :key="c.user_id" class="cand">
        <div>
          <div class="name">{{ c.name ?? `#${c.user_id}` }}</div>
          <div class="muted small">
            {{ c.is_moderator ? 'модератор' : 'обычный пользователь — добавить нельзя' }}
          </div>
        </div>
        <button
          class="btn small"
          type="button"
          :disabled="busy || !c.can_add || added.has(c.user_id)"
          :title="c.can_add ? '' : 'Сделай его модератором, если он правда работает с CRM'"
          @click="add(c)"
        >
          {{ added.has(c.user_id) ? 'Уже добавлен' : 'Добавить' }}
        </button>
      </div>
    </section>
  </template>
</template>

<style scoped>
.lead {
  margin-bottom: 18px;
}
.lead p {
  margin: 0;
}
.lead p + p {
  margin-top: 8px;
}
.warn {
  margin-bottom: 16px;
  border-color: var(--danger);
  background: var(--danger-tint);
  font-size: 14px;
  line-height: 1.5;
}
.name {
  font-weight: 600;
}
.off td {
  opacity: 0.55;
}
.actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
}
.add {
  margin-top: 20px;
}
.add h2 {
  margin: 0 0 14px;
  font-size: 16px;
}
.cand {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 10px 0;
  border-top: 1px solid var(--line);
}
</style>
