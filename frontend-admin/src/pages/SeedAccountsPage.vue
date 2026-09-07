<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createSeedAccount,
  deleteSeedAccount,
  issueSeedToken,
  listSeedAccounts,
  setSeedAccountPaused,
} from '../api/seedAccounts'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'
import type { SeedAccountItem } from '../types'

// D-86: посевные («сервисные») аккаунты. Владелец забирает вещи на выездном расхламлении и
// публикует их отсюда, чтобы в ленте не выглядело, будто всё отдаёт один человек. Профили
// помечены в приложении как сервисные — скрытую подмену личности завернули legal- и PM-гейты.
//
// Экран рабочий, не витринный: с него работают каждый день партиями. Отсюда таблица (не карточки),
// инлайновая форма (не отдельный роут) и «Войти как» на фиксированном месте — по этой кнопке
// кликают десятки раз в неделю, её положение должно стать мышечной памятью.

const CITIES = ['Москва', 'Санкт-Петербург', 'Казань'] as const

const rows = ref<SeedAccountItem[]>([])
const loading = ref(true)
const busy = ref<number | 'new' | null>(null)
const creating = ref(false)
const form = ref({ slug: '', name: '', city: CITIES[2] as string, bio: '' })

// Город — первый ключ сортировки: оператор мыслит «я сейчас в Казани», а не «аккаунт №7».
const sorted = computed(() =>
  [...rows.value].sort(
    (a, b) => (a.city ?? '').localeCompare(b.city ?? '') || a.id - b.id,
  ),
)
const canSubmit = computed(
  () => form.value.slug.trim().length >= 3 && form.value.name.trim() !== '' && !busy.value,
)

async function load(): Promise<void> {
  loading.value = true
  try {
    rows.value = await listSeedAccounts()
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

function openForm(): void {
  creating.value = true
  form.value = { slug: '', name: '', city: CITIES[2], bio: '' }
}

async function submit(): Promise<void> {
  busy.value = 'new'
  try {
    const created = await createSeedAccount({
      slug: form.value.slug.trim().toLowerCase(),
      name: form.value.name.trim(),
      city: form.value.city,
      bio: form.value.bio.trim() || undefined,
    })
    rows.value = [...rows.value, created]
    creating.value = false
    toast.ok(`Аккаунт «${created.name ?? created.slug}» заведён`)
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = null
  }
}

async function togglePause(r: SeedAccountItem): Promise<void> {
  busy.value = r.id
  try {
    const next = await setSeedAccountPaused(r.id, r.disabled_at == null)
    rows.value = rows.value.map((x) => (x.id === next.id ? next : x))
    toast.ok(next.disabled_at ? 'Аккаунт на паузе' : 'Аккаунт снова активен')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = null
  }
}

async function remove(r: SeedAccountItem): Promise<void> {
  // Цифры из строки прямо в вопрос: «Удалить?» без последствий — это согласие вслепую.
  const items = r.items_active ? ` Активных вещей: ${r.items_active} — снимутся с публикации.` : ''
  if (!confirm(`Удалить аккаунт «${r.name ?? r.slug}» безвозвратно?${items}`)) return
  busy.value = r.id
  try {
    await deleteSeedAccount(r.id)
    rows.value = rows.value.filter((x) => x.id !== r.id)
    toast.ok('Аккаунт удалён')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = null
  }
}

/**
 * Вход в аккаунт — ОТДЕЛЬНАЯ вкладка, а не подмена токена в текущей.
 *
 * В CRM один токен на весь модуль (`api/client.ts`). Подмени его здесь — и следующий клик по
 * «Модерации» уйдёт с посевным bearer'ом: бэк ответит отказом, но выглядеть это будет как
 * поломка, а не как защита. Отдельная вкладка — свой JS-рантайм, свой токен, и сам по себе
 * сигнал «это другое место».
 *
 * Токен уходит во ФРАГМЕНТЕ адреса: фрагмент не отправляется на сервер и не попадает в логи
 * прокси, в отличие от query-параметра.
 */
async function enter(r: SeedAccountItem): Promise<void> {
  busy.value = r.id
  try {
    const { access_token, expires_in } = await issueSeedToken(r.id)
    const url = `/seed-session/${r.id}#token=${encodeURIComponent(access_token)}&ttl=${expires_in}`
    const tab = window.open(url, '_blank', 'noopener')
    if (!tab) toast.err(new Error('Браузер заблокировал вкладку — разреши всплывающие окна'))
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = null
  }
}
</script>

<template>
  <div class="page-head">
    <h1>Посевные аккаунты</h1>
    <button v-if="!creating && rows.length" class="btn" type="button" @click="openForm">
      Завести аккаунт
    </button>
  </div>

  <form v-if="creating" class="card create" @submit.prevent="submit">
    <div class="create__grid">
      <div class="field">
        <label for="seed-slug">Слаг</label>
        <input
          id="seed-slug"
          v-model="form.slug"
          maxlength="40"
          placeholder="vahitovsky"
          autocomplete="off"
        />
        <span class="hint">Латиница и дефис, минимум одна буква. Потом не меняется.</span>
      </div>
      <div class="field">
        <label for="seed-name">Имя в приложении</label>
        <input id="seed-name" v-model="form.name" maxlength="120" placeholder="Марина" />
      </div>
      <div class="field">
        <label for="seed-city">Город</label>
        <select id="seed-city" v-model="form.city">
          <option v-for="c in CITIES" :key="c" :value="c">{{ c }}</option>
        </select>
      </div>
      <div class="field create__bio">
        <label for="seed-bio">О себе</label>
        <input id="seed-bio" v-model="form.bio" maxlength="120" placeholder="Разбираю шкафы" />
      </div>
    </div>
    <p class="forward">
      Аватар и точку на карте зададите позже — внутри аккаунта, кнопкой «Войти как».
    </p>
    <div class="create__actions">
      <button class="btn" type="submit" :disabled="!canSubmit">Завести</button>
      <button class="btn ghost" type="button" :disabled="busy === 'new'" @click="creating = false">
        Отмена
      </button>
    </div>
  </form>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!rows.length && !creating" class="empty">
    <p>Посевных аккаунтов пока нет.</p>
    <button class="btn" type="button" @click="openForm">Завести аккаунт</button>
  </div>
  <!-- Скроллится таблица, а не документ: три nowrap-кнопки в строке действий шире вьюпорта
       на узком экране, и без этой обёртки вбок уезжала вся страница. -->
  <div v-else-if="rows.length" class="scroll">
  <table class="table">
    <thead>
      <tr>
        <th>Город</th>
        <th>Аккаунт</th>
        <th class="num">В ленте</th>
        <th>Статус</th>
        <th />
      </tr>
    </thead>
    <tbody>
      <tr v-for="r in sorted" :key="r.id" :class="{ paused: r.disabled_at }">
        <td>{{ r.city ?? '—' }}</td>
        <td>
          <div class="name">{{ r.name ?? '—' }}</div>
          <div class="muted small">
            <template v-if="r.slug">{{ r.slug }} · </template>{{ r.items_total }} всего ·
            {{ r.deals_live }} в сделке · {{ r.deals_done }} завершено
          </div>
        </td>
        <td class="num active-count">{{ r.items_active }}</td>
        <td>
          <span v-if="r.disabled_at" class="badge grey">На паузе</span>
          <span v-else class="badge green">Активен</span>
        </td>
        <td>
          <div class="actions">
            <button
              class="btn small"
              type="button"
              :disabled="busy === r.id || r.disabled_at != null"
              :title="r.disabled_at ? 'Сначала снимите паузу' : 'Открыть аккаунт в новой вкладке'"
              @click="enter(r)"
            >
              Войти как
            </button>
            <button
              class="btn small ghost"
              type="button"
              :disabled="busy === r.id"
              @click="togglePause(r)"
            >
              {{ r.disabled_at ? 'Снять паузу' : 'Пауза' }}
            </button>
            <!-- D-139 R-42: снос — только супер-админ; бэк вернёт 403 остальным, кнопку не рисуем -->
            <button
              v-if="auth.isSuperadmin"
              class="btn small danger drop"
              type="button"
              :disabled="busy === r.id || r.deals_live > 0"
              :title="
                r.deals_live > 0
                  ? `Нельзя удалить: ${r.deals_live} живых сделок с реальными людьми`
                  : 'Удалить аккаунт безвозвратно'
              "
              @click="remove(r)"
            >
              Удалить аккаунт
            </button>
          </div>
        </td>
      </tr>
    </tbody>
  </table>
  </div>
</template>

<style scoped>
.create {
  margin-bottom: 22px;
}
.create__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 0 16px;
}
.create__bio {
  grid-column: 1 / -1;
}
.create__actions {
  display: flex;
  gap: 10px;
}
/* Не юр-предупреждение, а снятие удивления: полей аватара и гео тут нет намеренно. Настоящие
   предупреждения стоят на экране сессии, вплотную к загрузке фото и выбору города. */
.forward {
  margin: 0 0 16px;
  font-size: 13px;
  color: var(--muted);
}

.name {
  font-weight: 600;
}
.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
/* Единственное число, по которому решают «на этот аккаунт грузить или на другой». */
.active-count {
  font-weight: 700;
  font-size: 16px;
}
.paused td {
  opacity: 0.55;
}

.actions {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: flex-end;
}
/* Кнопки в одну строку. «Войти как» ловится мышечной памятью, а прыгающая по высоте кнопка
   этого не даёт: по ней кликают десятки раз в неделю. */
.actions .btn,
.num {
  white-space: nowrap;
}
/* Удаление отодвинуто от пары «Войти как / Пауза»: обратимое и необратимое не должны стоять
   вплотную на экране, по которому кликают на автопилоте. */
.drop {
  margin-left: 18px;
}

.scroll {
  overflow-x: auto;
}
.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
}
.empty p {
  margin: 0;
}

@media (max-width: 720px) {
  .actions {
    flex-wrap: wrap;
    justify-content: flex-start;
  }
  .drop {
    margin-left: 0;
  }
}
</style>
