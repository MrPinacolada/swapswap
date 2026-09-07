<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'

import {
  createInvite,
  disableAccount,
  enableAccount,
  listAccounts,
  listInvites,
  resetAccount,
  revokeInvite,
} from '../api/admins'
import AsyncBlock from '../components/ui/AsyncBlock.vue'
import { loadAll, useBlock } from '../components/ui/useBlock'
import { fmtDate } from '../lib/format'
import { daysSince, plural } from '../lib/money'
import { toast } from '../stores/toast'
import type { AccountRow, InviteCreated, InviteRow, InviteStatus } from '../types'

/**
 * D-139: учётки админов и приглашения. Только супер-админ (R-41): бэк отдаёт 403 остальным,
 * фронт просто не рисует пункт в меню.
 *
 * Ссылка-приглашение показывается ОДИН раз, сразу после создания (R-2, R-52): в списке — только
 * статус. Токен идёт во фрагменте адреса, поэтому в access-логах, Referer и истории сервера его
 * нет (R-3).
 *
 * Обе таблицы — на useBlock/AsyncBlock (15 H4): ошибка загрузки показывается карточкой с
 * «Повторить», а не пустым «Пока только ты» — иначе при 5xx владелец решил бы, что учёток нет,
 * и выписал второй инвайт.
 */
const accounts = useBlock<AccountRow[]>(() => listAccounts())
const invites = useBlock<InviteRow[]>(() => listInvites())
const busy = ref(false)
const label = ref('')

// Одноразовый показ ссылки — нативный <dialog>: стандартная модалка, закрывается Esc, не даёт
// уйти со страницы «случайно» до того, как ссылка скопирована.
const dlg = ref<HTMLDialogElement | null>(null)
const linkInput = ref<HTMLInputElement | null>(null)
const created = ref<InviteCreated | null>(null)
const createdKind = ref<'invite' | 'reset'>('invite')
const copied = ref(false)

const link = computed(() =>
  created.value ? `${window.location.origin}/invite#${created.value.token}` : '',
)

onMounted(() => void loadAll(accounts, invites))

const pendingInvites = computed(() => (invites.data ?? []).filter((i) => i.status === 'pending'))
const pastInvites = computed(() => (invites.data ?? []).filter((i) => i.status !== 'pending'))

/** Заменить строку учётки в кэше блока (новый массив: useBlock — shallowReactive). */
function patchAccount(next: AccountRow): void {
  accounts.data = (accounts.data ?? []).map((x) => (x.id === next.id ? next : x))
}

function showLink(res: InviteCreated, kind: 'invite' | 'reset'): void {
  created.value = res
  createdKind.value = kind
  copied.value = false
  void nextTick(() => {
    dlg.value?.showModal()
    linkInput.value?.select()
  })
}

async function invite(): Promise<void> {
  const l = label.value.trim()
  if (!l || busy.value) return
  busy.value = true
  try {
    const res = await createInvite(l)
    label.value = ''
    showLink(res, 'invite')
    void invites.load()
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function copy(): Promise<void> {
  try {
    await navigator.clipboard.writeText(link.value)
    copied.value = true
    toast.ok('Ссылка скопирована')
  } catch {
    // Нет secure context или запрет — выделяем текст, пусть скопирует руками (R-52 fallback).
    linkInput.value?.select()
    toast.warn('Скопировать автоматически не вышло: выдели и скопируй ссылку из поля.')
  }
}

function closeDlg(): void {
  dlg.value?.close()
  created.value = null
}

async function revoke(i: InviteRow): Promise<void> {
  if (!confirm(`Отозвать приглашение для «${i.label}»? Ссылка перестанет работать.`)) return
  busy.value = true
  try {
    await revokeInvite(i.id)
    await invites.load()
    toast.ok('Приглашение отозвано')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function toggle(a: AccountRow): Promise<void> {
  const off = a.disabled_at == null
  if (
    off &&
    !confirm(
      `Отключить учётку «${a.display_name}» (${a.login})? Вход закроется сразу, открытые вкладки тоже перестанут работать.`,
    )
  )
    return
  busy.value = true
  try {
    patchAccount(off ? await disableAccount(a.id) : await enableAccount(a.id))
    toast.ok(off ? 'Учётка отключена' : 'Учётка снова работает')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function reset(a: AccountRow): Promise<void> {
  if (
    !confirm(
      `Сбросить вход для «${a.display_name}»? Все ключи учётки выключатся, пароль обнулится, сессии погаснут. Ты получишь новую ссылку: она задаст пароль и ключ заново, логин останется прежним.`,
    )
  )
    return
  busy.value = true
  try {
    const res = await resetAccount(a.id)
    patchAccount(res.account)
    showLink(res.invite, 'reset')
    void invites.load()
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

const STATUS: Record<InviteStatus, { label: string; cls: string }> = {
  pending: { label: 'Ждёт', cls: 'rose' },
  used: { label: 'Принято', cls: 'green' },
  expired: { label: 'Истекло', cls: 'grey' },
  revoked: { label: 'Отозвано', cls: 'grey' },
}

/** «Ключа нет N дней» (04-ux §5.4) — по `no_passkey_since` бэка: человек застрял на регистрации. */
function noKeyFor(a: AccountRow): string {
  const d = daysSince(a.no_passkey_since ?? a.created_at)
  return d === 0 ? 'ключа нет, с сегодня' : `ключа нет ${plural(d, 'день', 'дня', 'дней')}`
}
</script>

<template>
  <div class="page-head">
    <h1>Админы</h1>
  </div>

  <section class="card lead">
    <p>
      Каждому человеку своя учётка: логин, пароль и обязательный ключ входа. В журнале действий
      решения будут подписаны именем, а не общим «владелец».
    </p>
    <p class="muted small">
      Приглашение: одноразовая ссылка на 72 часа. Отправь её лично: тот, у кого она есть, сможет
      создать учётку модератора.
    </p>
  </section>

  <form class="card invite-form" @submit.prevent="invite">
    <div class="field grow">
      <label for="inv-label">Кого приглашаешь</label>
      <input
        id="inv-label"
        v-model="label"
        maxlength="60"
        placeholder="Аня"
        autocomplete="off"
      />
      <span class="hint">Имя человека, не телефон и не почта: это подпись для тебя.</span>
    </div>
    <button class="btn" type="submit" :disabled="busy || !label.trim()">Пригласить</button>
  </form>

  <h2 class="h2">Учётки</h2>
  <AsyncBlock :block="accounts" skeleton="table">
    <template v-if="accounts.data">
      <table v-if="accounts.data.length" class="table">
        <thead>
          <tr>
            <th>Кто</th>
            <th>Ключи</th>
            <th>Статус</th>
            <th>Последний вход</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="a in accounts.data" :key="a.id" :class="{ off: a.disabled_at }">
            <td>
              <div class="name">{{ a.display_name }}</div>
              <div class="muted small">{{ a.login }} · с {{ fmtDate(a.created_at) }}</div>
            </td>
            <td>
              <span v-if="!a.password_set" class="badge grey" title="После сброса: пароля нет, ждём, пока человек примет новую ссылку">
                ждёт повторного входа
              </span>
              <span v-else-if="a.passkeys_enabled_count > 0" class="badge green">
                {{ plural(a.passkeys_enabled_count, 'ключ', 'ключа', 'ключей') }}
              </span>
              <span v-else class="badge warn" title="Учётка создана, ключ не заведён: человек застрял на регистрации ключа">
                {{ noKeyFor(a) }}
              </span>
            </td>
            <td>
              <span class="badge" :class="a.disabled_at ? 'grey' : 'green'">
                {{ a.disabled_at ? 'Отключена' : 'Работает' }}
              </span>
            </td>
            <td class="muted small">
              <template v-if="a.last_login_at">
                {{ fmtDate(a.last_login_at) }}<span v-if="a.last_login_ip"> · {{ a.last_login_ip }}</span>
              </template>
              <template v-else>входа ещё не было</template>
            </td>
            <td>
              <div class="row-actions">
                <button class="btn small ghost" type="button" :disabled="busy" @click="toggle(a)">
                  {{ a.disabled_at ? 'Включить' : 'Отключить' }}
                </button>
                <!-- После reset учётка стоит с password_set=false и ждёт ссылку — второй reset
                     только сожжёт первую. Отключённую (disable) сбрасывать можно: это и есть путь
                     «потерян ключ» (R-30). -->
                <button class="btn small ghost" type="button" :disabled="busy || !a.password_set" @click="reset(a)">
                  Сбросить вход
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="card empty-note">
        Пока только ты. Пригласи первого человека формой выше: учётка появится здесь после того,
        как ссылка будет принята.
      </p>
    </template>
  </AsyncBlock>

  <h2 class="h2">Приглашения</h2>
  <AsyncBlock :block="invites" skeleton="table">
    <template v-if="invites.data">
      <table v-if="invites.data.length" class="table">
        <thead>
          <tr>
            <th>Кому</th>
            <th>Статус</th>
            <th>Создано</th>
            <th>Действует до</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="i in [...pendingInvites, ...pastInvites]" :key="i.id">
            <td>
              <div class="name">{{ i.label }}</div>
              <div v-if="i.account_id" class="muted small">повторный вход для существующей учётки</div>
            </td>
            <td>
              <span class="badge" :class="STATUS[i.status]?.cls ?? 'grey'">
                {{ STATUS[i.status]?.label ?? i.status }}
              </span>
            </td>
            <td class="muted small">{{ fmtDate(i.created_at) }}</td>
            <td class="muted small">
              <template v-if="i.status === 'used' && i.used_at">принято {{ fmtDate(i.used_at) }}</template>
              <template v-else>{{ fmtDate(i.expires_at) }}</template>
            </td>
            <td>
              <button
                v-if="i.status === 'pending'"
                class="btn small ghost"
                type="button"
                :disabled="busy"
                @click="revoke(i)"
              >
                Отозвать
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="muted">Приглашений ещё не было.</p>
    </template>
  </AsyncBlock>

  <dialog ref="dlg" class="dlg" aria-labelledby="dlg-title" @close="created = null">
    <div v-if="created" class="dlg-body">
      <h2 id="dlg-title" class="dlg-h">
        {{ createdKind === 'reset' ? 'Ссылка для повторного входа' : 'Ссылка-приглашение' }}
        <span class="muted">· {{ created.label }}</span>
      </h2>
      <p class="dlg-p">
        Ссылка действует 72 часа, одноразовая, отправь лично. Больше она нигде не появится:
        закроешь окно, и увидеть её снова будет нельзя.
      </p>
      <div class="linkrow">
        <input ref="linkInput" class="linkfield" type="text" readonly :value="link" @focus="($event.target as HTMLInputElement).select()" />
        <button class="btn" type="button" @click="copy">{{ copied ? 'Скопировано' : 'Скопировать' }}</button>
      </div>
      <p class="muted small">Действует до {{ fmtDate(created.expires_at) }}.</p>
      <div class="dlg-actions">
        <button class="btn ghost" type="button" @click="closeDlg">Готово, отправила</button>
      </div>
    </div>
  </dialog>
</template>

<style scoped>
.lead p {
  margin: 0;
}
.lead p + p {
  margin-top: var(--s-2);
}
.lead {
  margin-bottom: var(--s-4);
}
.invite-form {
  display: flex;
  gap: 14px;
  align-items: flex-end;
  flex-wrap: wrap;
  margin-bottom: var(--s-5);
}
.invite-form .field {
  margin-bottom: 0;
}
.grow {
  flex: 1 1 260px;
}
.h2 {
  font-size: var(--t-h2);
  margin: 22px 0 10px;
}
.name {
  font-weight: 600;
}
.small {
  font-size: var(--t-cap);
}
tr.off td {
  opacity: 0.6;
}
/* `.badge.warn` — глобальный в base.css на токенах; scoped-копия с #f6e6d9 была другого оттенка (15 L1). */
.row-actions {
  display: flex;
  gap: var(--s-2);
}
.empty-note {
  color: var(--muted);
  font-size: var(--t-body);
}
/* — модалка ссылки — */
.dlg {
  width: min(560px, calc(100vw - 32px));
  border: 1px solid var(--line);
  border-radius: var(--r-lg);
  padding: 0;
  background: var(--surface);
  color: var(--ink);
  box-shadow: var(--shadow-float);
}
.dlg::backdrop {
  background: rgba(39, 33, 40, 0.45);
}
.dlg-body {
  padding: 22px var(--s-5);
}
.dlg-h {
  font-size: var(--t-h2);
  margin-bottom: var(--s-2);
}
.dlg-p {
  line-height: 1.5;
  margin-bottom: 14px;
  max-width: 56ch;
}
.linkrow {
  display: flex;
  gap: var(--s-2);
  margin-bottom: var(--s-2);
}
.linkfield {
  flex: 1;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: var(--t-sm);
  background: var(--surface-sunk);
}
.dlg-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--s-4);
}
@media (max-width: 720px) {
  .row-actions {
    flex-wrap: wrap;
  }
  .row-actions > * {
    flex: 1 1 auto;
    min-height: 44px;
  }
  .linkrow {
    flex-direction: column;
  }
}
</style>
