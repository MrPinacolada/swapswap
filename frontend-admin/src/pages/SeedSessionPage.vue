<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import { ApiError, setToken, setUnauthorizedHandler } from '../api/client'
import {
  deleteSeedAvatar,
  getSeedProfile,
  updateSeedProfile,
  uploadSeedAvatar,
} from '../api/seedSession'
import SeedDealsTab from '../components/SeedDealsTab.vue'
import SeedItemsTab from '../components/SeedItemsTab.vue'
import { toast } from '../stores/toast'
import type { SeedProfile } from '../types'

/**
 * D-86: работа ОТ ИМЕНИ посевного аккаунта.
 *
 * Живёт в отдельной вкладке и намеренно не похожа на остальную CRM. Причина не косметическая:
 * здесь владелец пишет реальным людям в чат и публикует вещи от чужого имени, и «забыл, в каком
 * я режиме» — это не неудобство, а поступок от лица, которого не существует. Поэтому не тонкий
 * баннер сверху (за час однообразных загрузок его перестают замечать), а другой фон целиком,
 * отсутствие бокового меню (некуда случайно уйти), имя в заголовке вкладки и тикающий таймер:
 * движение цепляет боковое зрение там, где статичный текст уже не читается.
 */

const CITIES = ['Москва', 'Санкт-Петербург', 'Казань'] as const
const TABS = [
  { key: 'items', label: 'Вещи' },
  { key: 'deals', label: 'Сделки и чаты' },
  { key: 'profile', label: 'Профиль' },
] as const

const route = useRoute()
const profile = ref<SeedProfile | null>(null)
const loading = ref(true)
const busy = ref(false)
const dead = ref<string | null>(null)
const left = ref(0)
const form = ref({ name: '', bio: '', district: '' })
const fileInput = ref<HTMLInputElement | null>(null)
// Вкладки, а не длинная простыня: три разных занятия — «завести профиль», «залить партию»,
// «ответить людям». Смешивать их в одном скролле значит каждый раз пролистывать чужое.
const tab = ref<'profile' | 'items' | 'deals'>('items')
let ticker: number | undefined

const mmss = computed(() => {
  const s = Math.max(0, left.value)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
})
const expiring = computed(() => left.value > 0 && left.value <= 300)
const dirty = computed(
  () =>
    profile.value != null &&
    (form.value.name !== (profile.value.name ?? '') ||
      form.value.bio !== (profile.value.bio ?? '') ||
      form.value.district !== (profile.value.district ?? '')),
)

function fill(p: SeedProfile): void {
  profile.value = p
  form.value = { name: p.name ?? '', bio: p.bio ?? '', district: p.district ?? '' }
  document.title = `SWAP · ${p.name ?? 'аккаунт'}`
}

onMounted(async () => {
  // Токен приходит во ФРАГМЕНТЕ: он не уходит на сервер и не оседает в логах прокси, в отличие
  // от query. Сразу вычищаем его из адресной строки, чтобы не утёк копипастом ссылки.
  const frag = new URLSearchParams(window.location.hash.slice(1))
  const token = frag.get('token')
  const ttl = Number(frag.get('ttl') ?? 0)
  history.replaceState(null, '', route.path)

  if (!token) {
    dead.value = 'Ссылка без доступа. Вернитесь в CRM и нажмите «Войти как» ещё раз.'
    loading.value = false
    return
  }

  // Перебиваем токен админки, который выставил `stores/auth` при загрузке модуля. Вкладка своя,
  // JS-рантайм свой — на CRM в соседней вкладке это не влияет.
  setToken(token)
  // И свой обработчик 401: дефолтный дёргает auth.logout(), а тот чистит localStorage —
  // то есть выкинул бы владельца из АДМИНКИ в соседней вкладке из-за протухшей сессии здесь.
  setUnauthorizedHandler(() => {
    dead.value =
      'Сессия закрыта. Так бывает, если вы открыли этот же аккаунт заново: живой доступ всегда один.'
  })

  left.value = ttl
  ticker = window.setInterval(() => {
    left.value -= 1
    if (left.value <= 0) {
      window.clearInterval(ticker)
      dead.value = 'Час вышел. Вернитесь в CRM и войдите в аккаунт заново.'
    }
  }, 1000)

  try {
    fill(await getSeedProfile())
  } catch (e) {
    if (!dead.value) toast.err(e)
  } finally {
    loading.value = false
  }
})

onBeforeUnmount(() => {
  window.clearInterval(ticker)
  setToken(null)
})

async function save(): Promise<void> {
  busy.value = true
  try {
    fill(
      await updateSeedProfile({
        name: form.value.name.trim(),
        bio: form.value.bio.trim(),
        district: form.value.district || undefined,
      }),
    )
    toast.ok('Профиль сохранён')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function onFile(e: Event): Promise<void> {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  busy.value = true
  try {
    fill(await uploadSeedAvatar(file))
    toast.ok('Аватар обновлён')
  } catch (err) {
    toast.err(err instanceof ApiError ? err : new Error('Не удалось загрузить фото'))
  } finally {
    busy.value = false
    if (fileInput.value) fileInput.value.value = ''
  }
}

async function dropAvatar(): Promise<void> {
  busy.value = true
  try {
    fill(await deleteSeedAvatar())
    toast.ok('Аватар убран')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

function leave(): void {
  setToken(null)
  window.close()
  // Если вкладку открыли не скриптом, close() молча ничего не сделает — тогда честно говорим,
  // что сессия уже сброшена, вместо мёртвой кнопки.
  dead.value = 'Вы вышли из аккаунта. Вкладку можно закрыть.'
}
</script>

<template>
  <div class="seed">
    <!-- Шапка полноширинная, а содержимое внутри неё живёт в той же колонке, что карточки:
         иначе «Вы работаете от имени…» стоит у левого края экрана, а карточки — по центру, и
         связь между ними читается как «контент уехал». -->
    <header class="bar">
      <div class="bar__inner">
        <div class="who">
          <span class="tag">Вы работаете от имени</span>
          <strong>{{ profile?.name ?? '…' }}</strong>
          <span v-if="profile?.city" class="city">{{ profile.city }}</span>
        </div>
        <div class="right">
          <span v-if="!dead" class="clock" :class="{ soon: expiring }" role="timer">
            {{ mmss }}
          </span>
          <button class="btn small ghost invert" type="button" @click="leave">Выйти</button>
        </div>
      </div>
    </header>

    <main class="body">
      <div v-if="dead" class="card note">
        <p>{{ dead }}</p>
      </div>
      <div v-else-if="loading" class="row"><div class="spinner" /></div>

      <template v-else-if="profile">
        <nav class="tabs" aria-label="Разделы аккаунта">
          <button
            v-for="t in TABS"
            :key="t.key"
            class="btn small"
            :class="tab === t.key ? '' : 'ghost'"
            type="button"
            @click="tab = t.key"
          >
            {{ t.label }}
          </button>
        </nav>

        <SeedItemsTab v-if="tab === 'items'" />
        <SeedDealsTab v-else-if="tab === 'deals'" :self-id="profile.id" />

        <template v-else>
        <section class="card">
          <h2>Аватар</h2>
          <div class="avatar-row">
            <img v-if="profile.avatar_url" class="avatar" :src="profile.avatar_url" alt="" />
            <div v-else class="avatar avatar--empty" aria-hidden="true">
              {{ (profile.name ?? '?').slice(0, 1) }}
            </div>
            <div class="avatar-actions">
              <input
                ref="fileInput"
                class="file"
                type="file"
                accept="image/*"
                aria-label="Загрузить аватар"
                :disabled="busy"
                @change="onFile"
              />
              <button
                v-if="profile.avatar_url"
                class="btn small ghost"
                type="button"
                :disabled="busy"
                @click="dropAvatar"
              >
                Убрать
              </button>
            </div>
          </div>
          <!-- Предупреждение стоит вплотную к самому действию, а не в документе и не в тосте:
               оно должно быть в поле зрения в момент выбора файла, иначе его пролистают. -->
          <p class="warn">
            Не фото реального человека. Чужое лицо, включая стоковое, — ст. 152.1 ГК и прямой
            запрет в лицензиях фотобанков.
          </p>
        </section>

        <section class="card">
          <h2>Профиль</h2>
          <div class="field">
            <label for="s-name">Имя</label>
            <input id="s-name" v-model="form.name" maxlength="120" />
          </div>
          <div class="field">
            <label for="s-bio">О себе</label>
            <input id="s-bio" v-model="form.bio" maxlength="120" />
          </div>
          <div class="field">
            <label for="s-city">Город</label>
            <select id="s-city" v-model="form.district">
              <option v-for="c in CITIES" :key="c" :value="c">{{ c }}</option>
            </select>
            <p class="warn">
              Город там, где вещи реально лежат. Разложить один мешок по «разным районам» — это
              человек, поехавший не туда.
            </p>
          </div>
          <button class="btn" type="button" :disabled="busy || !dirty" @click="save">
            Сохранить
          </button>
        </section>
        </template>


      </template>
    </main>
  </div>
</template>

<style scoped>
/* Тёмная обвязка — единственный способ не спутать эту вкладку с админкой. Не полоска сверху:
   полоску за час работы перестают видеть, а фон читается боковым зрением всегда. */
.seed {
  min-height: 100vh;
  background: var(--ink);
  color: var(--on-deep);
  /* Одна ширина на шапку и на колонку карточек — иначе они разъезжаются. 880, а не прежние
     720: в таблицу вещей добавились категория, состояние и размер. */
  --seed-col: 880px;
}
.bar {
  position: sticky;
  top: 0;
  z-index: var(--z-sticky);
  padding: 14px 0;
  background: var(--ink);
  border-bottom: 1px solid rgba(244, 239, 228, 0.18);
}
.bar__inner {
  /* Тот же бокс, что у `.body`: max-width со СВОИМ горизонтальным padding — иначе шапка встаёт
     на 24px левее карточек, ровно на ширину их внутреннего отступа. */
  max-width: var(--seed-col);
  margin: 0 auto;
  padding-inline: 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.who {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}
.tag {
  font-size: 12px;
  color: var(--on-deep-muted);
}
.who strong {
  font-size: 17px;
}
.city {
  font-size: 13px;
  color: var(--on-deep-muted);
}
.right {
  display: flex;
  align-items: center;
  gap: 12px;
}
.clock {
  font-variant-numeric: tabular-nums;
  font-size: 15px;
  color: var(--on-deep-muted);
}
/* Последние пять минут — цвет меняется, чтобы форма с выбранным фото не умерла молча. */
.clock.soon {
  color: var(--primary-soft);
  font-weight: 700;
}
.invert {
  color: var(--on-deep);
  border-color: rgba(244, 239, 228, 0.5);
}

.body {
  max-width: var(--seed-col);
  margin: 0 auto;
  padding: 26px 24px 60px;
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.tabs {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.body :deep(.card) {
  background: var(--surface);
  color: var(--ink);
}
h2 {
  margin: 0 0 14px;
  font-size: 16px;
}
.note p {
  margin: 0;
}

.avatar-row {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}
.avatar {
  width: 64px;
  height: 64px;
  border-radius: var(--r-pill);
  object-fit: cover;
  background: var(--surface-sunk);
}
.avatar--empty {
  display: grid;
  place-items: center;
  font-size: 24px;
  font-weight: 700;
  color: var(--muted);
}
.avatar-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.file {
  max-width: 260px;
}

.warn {
  margin: 10px 0 0;
  font-size: 12.5px;
  line-height: 1.45;
  color: var(--danger);
}
.soon-card p {
  margin: 0;
}

/* Телефон. Экран посевного — единственный, с которого работают «в поле»: заводят вещи и
   отвечают людям, стоя у стеллажа. До этого мобильных правил здесь не было ни одного, и 24px
   боковых отступов вместе с крупной шапкой съедали половину узкого экрана. */
@media (max-width: 720px) {
  .bar__inner,
  .body {
    padding-inline: 14px;
  }
  .body {
    padding-top: 18px;
    padding-bottom: 40px;
    gap: 14px;
  }
  /* Вкладки — одна прокручиваемая строка, а не перенос: три раздела в две строки выглядят как
     список, и перестают читаться как переключатель. */
  .tabs {
    flex-wrap: nowrap;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
  }
  .tabs > * {
    white-space: nowrap;
  }
  /* Таймер и «Выйти» уходят под имя, а не жмутся в одну строку с ним. */
  .bar__inner {
    gap: 8px;
  }
  .who strong {
    font-size: 16px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .clock {
    transition: none;
  }
}
</style>
