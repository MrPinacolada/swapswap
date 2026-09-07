<script setup lang="ts">
import { startRegistration } from '@simplewebauthn/browser'
import { computed, onMounted, ref } from 'vue'

import {
  deletePasskey,
  disablePasskey,
  enablePasskey,
  listPasskeys,
  registerBegin,
  registerFinish,
} from '../api/passkeys'
import { ApiError } from '../api/client'
import { fmtDate } from '../lib/format'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'
import type { PasskeyRow } from '../types'

// D-87: управление ключами входа. Экран рабочий и редкий — сюда заходят дважды за всё время
// (завести два ключа) и потом только когда сменилось устройство.
// D-139: у именной учётки (не супер-админ) ключ обязателен всегда — последний рабочий ключ
// выключить/удалить нельзя (бэк отдаёт 409 passkey_last_one, R-29); второе устройство —
// синхронизированный ключ или второй ключ, заведённый из этой сессии.

const personal = computed(() => auth.me != null && !auth.isSuperadmin)

const rows = ref<PasskeyRow[]>([])
const loading = ref(true)
const busy = ref(false)
const label = ref('')

// Один ключ — это не второй фактор, а одна точка отказа: разбил телефон, и админка закрыта.
// Поэтому «заведи второй» — не совет мелким шрифтом, а состояние экрана.
const risky = computed(() => rows.value.length === 1)
const noSync = computed(() => rows.value.filter((r) => !r.backed_up).length)

async function load(): Promise<void> {
  loading.value = true
  try {
    rows.value = await listPasskeys()
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function add(): Promise<void> {
  if (busy.value) return
  busy.value = true
  try {
    const optionsJSON = await registerBegin()
    const credential = await startRegistration({ optionsJSON: optionsJSON as never })
    const created = await registerFinish(label.value.trim() || 'Ключ', credential as never)
    rows.value = [...rows.value, created]
    label.value = ''
    toast.ok('Ключ заведён')
  } catch (e) {
    if (e instanceof Error && e.name === 'NotAllowedError') {
      toast.err(new Error('Регистрация отменена.'))
    } else if (e instanceof Error && e.name === 'InvalidStateError') {
      // Ровно то, ради чего на бэке стоит exclude_credentials: иначе на этом устройстве завёлся
      // бы второй ключ поверх первого, а человек считал бы, что у него два независимых.
      toast.err(new Error('На этом устройстве ключ уже заведён.'))
    } else {
      toast.err(e)
    }
  } finally {
    busy.value = false
  }
}

/**
 * Выключить ключ или вернуть в строй.
 *
 * Зачем это вообще: пасскей — ВТОРОЙ фактор, и вход требует его от самого факта, что рабочий
 * ключ существует. Первый же заведённый ключ запирал вход на всех остальных устройствах: пароль
 * сам по себе сессии не даёт, а пройти челлендж там нечем. Выключил на этом устройстве — зашёл
 * по паролю на втором и завёл там свой.
 *
 * При выключении ПОСЛЕДНЕГО рабочего ключа говорим цену вслух: панель остаётся на одном пароле.
 */
async function toggle(r: PasskeyRow): Promise<void> {
  const off = r.disabled_at == null
  if (off) {
    const lastOne = rows.value.filter((x) => x.disabled_at == null).length <= 1
    if (lastOne && personal.value) {
      toast.warn('Это единственный рабочий ключ — без него в учётку не войти. Сначала заведи второй.')
      return
    }
    const tail = lastOne
      ? '\n\nЭто последний рабочий ключ: до включения обратно вход в панель будет только по паролю.'
      : ''
    if (!confirm(`Выключить ключ «${r.label}»? Войти им будет нельзя, но он останется в списке.${tail}`))
      return
  }
  busy.value = true
  try {
    const next = off ? await disablePasskey(r.id) : await enablePasskey(r.id)
    rows.value = rows.value.map((x) => (x.id === next.id ? next : x))
    toast.ok(off ? 'Ключ выключен' : 'Ключ снова работает')
  } catch (e) {
    toast.err(lastKeyError(e))
  } finally {
    busy.value = false
  }
}

/** R-29: 409 passkey_last_one — бэк не даёт снять последний ключ у именной учётки. */
function lastKeyError(e: unknown): unknown {
  return e instanceof ApiError && e.code === 'passkey_last_one'
    ? new ApiError(e.code, 'Это единственный рабочий ключ — сначала заведи второй, потом снимай этот.', e.status)
    : e
}

async function remove(r: PasskeyRow): Promise<void> {
  const lastOne = rows.value.filter((x) => x.disabled_at == null && x.id !== r.id).length === 0
  if (lastOne && personal.value && r.disabled_at == null) {
    toast.warn('Это единственный рабочий ключ — без него в учётку не войти. Сначала заведи второй.')
    return
  }
  if (!confirm(`Удалить ключ «${r.label}»? Войти им больше будет нельзя.`)) return
  busy.value = true
  try {
    await deletePasskey(r.id)
    rows.value = rows.value.filter((x) => x.id !== r.id)
    toast.ok('Ключ удалён')
  } catch (e) {
    toast.err(lastKeyError(e))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="page-head">
    <h1>Ключи входа</h1>
  </div>

  <section v-if="personal" class="card lead">
    <p>
      Ключ — вторая половина входа в твою учётку: пароль без ключа сессии не даёт. Ключ привязан к
      домену этой админки, поэтому на локальной машине и на проде это разные ключи.
    </p>
    <p class="muted small">
      Последний рабочий ключ снять нельзя. Потеряла устройство — попроси владельца сбросить вход:
      он выдаст ссылку, по которой задашь новый пароль и ключ.
    </p>
  </section>
  <section v-else class="card lead">
    <p>
      Ключ — второй фактор к общему паролю: знать пароль станет недостаточно. Ключ привязан к
      домену этой админки, поэтому на локальной машине и на проде это разные ключи.
    </p>
    <p class="muted small">
      Персональный аудит это не чинит: учётка по-прежнему одна на всех, и в журнале действия
      двух человек неотличимы. Именные учётки для этого — в разделе «Админы».
    </p>
  </section>

  <div v-if="loading" class="row"><div class="spinner" /></div>

  <template v-else>
    <div v-if="risky" class="warn card">
      <b>Ключ только один.</b> Потеряешь устройство — потеряешь вход. Заведи второй: на другом
      телефоне, ноутбуке или аппаратный.
    </div>
    <div v-if="noSync" class="warn card">
      <b>{{ noSync }} ключ(а) не синхронизируются в облако.</b> Такой ключ живёт только на своём
      устройстве и умирает вместе с ним. Ключ из iCloud Keychain или Google Password Manager
      переживает потерю телефона.
    </div>

    <table v-if="rows.length" class="table">
      <thead>
        <tr>
          <th>Ключ</th>
          <th>Хранение</th>
          <th>Статус</th>
          <th>Последний вход</th>
          <th />
        </tr>
      </thead>
      <tbody>
        <tr v-for="r in rows" :key="r.id">
          <td>
            <div class="name">{{ r.label }}</div>
            <div class="muted small">заведён {{ fmtDate(r.created_at) }}</div>
          </td>
          <td>
            <span class="badge" :class="r.backed_up ? 'green' : 'rose'">
              {{ r.backed_up ? 'Синхронизируется' : 'Только на устройстве' }}
            </span>
          </td>
          <td>
            <span class="badge" :class="r.disabled_at ? 'grey' : 'green'">
              {{ r.disabled_at ? 'Выключен' : 'Работает' }}
            </span>
          </td>
          <td class="muted small">{{ r.last_used_at ? fmtDate(r.last_used_at) : 'ещё не входили' }}</td>
          <td>
            <div class="row-actions">
              <button class="btn small ghost" type="button" :disabled="busy" @click="toggle(r)">
                {{ r.disabled_at ? 'Включить' : 'Выключить' }}
              </button>
              <button class="btn small ghost" type="button" :disabled="busy" @click="remove(r)">
                Удалить
              </button>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
    <p v-else class="muted">Ключей пока нет — вход идёт по одному паролю.</p>

    <section class="card add">
      <h2>Завести ключ</h2>
      <div class="field">
        <label for="pk-label">Название</label>
        <input
          id="pk-label"
          v-model="label"
          maxlength="60"
          placeholder="Например: айфон Марины"
        />
        <span class="hint">Чтобы через полгода понять, какой ключ удалять.</span>
      </div>
      <button class="btn" type="button" :disabled="busy" @click="add">
        {{ busy ? 'Ждём подтверждения…' : 'Завести ключ' }}
      </button>
    </section>
  </template>
</template>

<style scoped>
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
.lead {
  margin-bottom: 18px;
}
.name {
  font-weight: 600;
}
.add {
  margin-top: 20px;
}
.add h2 {
  margin: 0 0 14px;
  font-size: 16px;
}
.row-actions {
  display: flex;
  gap: 8px;
}
/* Телефон: две кнопки в строке ключа не должны выдавливать колонки — уходят вниз во всю ширину.
   Промахнуться мимо «Выключить» в «Удалить» тут особенно дорого: удаление необратимо. */
@media (max-width: 720px) {
  .row-actions {
    flex-wrap: wrap;
  }
  .row-actions > * {
    flex: 1 1 auto;
    min-height: 40px;
  }
}
</style>
