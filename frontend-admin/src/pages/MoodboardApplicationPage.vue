<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'

import { ApiError } from '../api/client'
import {
  downloadMoodboardExport,
  downloadMoodboardPackage,
  getMoodboardApplication,
  type MoodboardAnimalPick,
  type MoodboardDetail,
  type MoodboardDirectionAnswer,
  type MoodboardPhoto,
  type MoodboardPlantAnswer,
} from '../api/moodboard'
import { EmptyState, PageHeader, Section } from '../components/ui'
import { fmtDate } from '../lib/format'
import {
  ANIMAL_FEATURES,
  ASPIRATION,
  ATMOSPHERES,
  DASH,
  DIRECTIONS,
  DRAPING,
  PHOTO_SLOTS,
  PLANTS,
  QUESTIONS,
  STEPS,
  STEP_COUNT,
  animalName,
  animalType,
  captchaWhere,
  directionName,
  fmtSeconds,
  markOf,
  screenLabel,
  sortLetters,
  spaceName,
  statusOf,
  varietyName,
} from '../lib/moodboard'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'

/**
 * Карточка анкеты «Твой мудборд» (mood-2026-10-10 README §6). Только чтение: фото и рост, ответы
 * в порядке ранбука (драпинг, направления, вопросы, животные, растения, среда), время по экранам,
 * «Скачать JSON» для `bridge.py`. Ответы печатаются в исходном порядке ранбука, а не в порядке
 * показа человеку. Модератору бэк не отдаёт контакты и ссылки на фото; супер-админу каждый ответ
 * с фото пишется в журнал CRM.
 */
const route = useRoute()
const id = computed(() => Number(route.params.id))

const data = ref<MoodboardDetail | null>(null)
const loading = ref(false)
const notFound = ref(false)
const loadFailed = ref(false)
/** Слоты, у которых картинка не загрузилась: presigned живёт 10 минут. */
const brokenPhoto = ref<Record<string, boolean>>({})

async function load(): Promise<void> {
  loading.value = true
  notFound.value = false
  loadFailed.value = false
  brokenPhoto.value = {}
  try {
    data.value = await getMoodboardApplication(id.value)
  } catch (e) {
    data.value = null
    if (e instanceof ApiError && e.status === 404) {
      notFound.value = true
    } else {
      loadFailed.value = true
      toast.err(e)
    }
  } finally {
    loading.value = false
  }
}
// Ссылка «дубль №N» ведёт на другую карточку того же маршрута: компонент переиспользуется,
// поэтому грузим по смене номера, а не один раз на монтировании. Уход с карточки на список тоже
// меняет параметр (на пустой) до размонтирования: такой «номер» не грузим.
watch(
  id,
  (n) => {
    if (Number.isInteger(n) && n > 0) void load()
  },
  { immediate: true },
)

/** «Назад» туда, откуда пришли, если это список с фильтром; иначе просто список. */
const backTo = computed(() => {
  const back = (window.history.state as { back?: unknown } | null)?.back
  return typeof back === 'string' && /^\/moodboard(\?|$)/.test(back) ? back : '/moodboard'
})

const exporting = ref(false)
async function exportJson(): Promise<void> {
  if (exporting.value) return
  exporting.value = true
  try {
    await downloadMoodboardExport(id.value)
  } catch (e) {
    toast.err(e)
  } finally {
    exporting.value = false
  }
}

const packaging = ref(false)
async function exportPackage(): Promise<void> {
  if (packaging.value) return
  packaging.value = true
  try {
    await downloadMoodboardPackage(id.value)
  } catch (e) {
    toast.err(e)
  } finally {
    packaging.value = false
  }
}

// ── Шапка ─────────────────────────────────────────────────────────────────────────────────────

const canSeeContacts = computed(() => auth.isSuperadmin)
const hasContacts = computed(() => !!(data.value?.name || data.value?.telegram || data.value?.email))
const contactsNote = computed(() => {
  if (data.value?.anonymized) return 'Контакты удалены: анкета обезличена.'
  if (!canSeeContacts.value) return 'Имя, ник и почту видит только супер-админ.'
  return 'Контактов нет.'
})

// ── Фото ──────────────────────────────────────────────────────────────────────────────────────

type SlotView = { kind: string; label: string; required: boolean; photo: MoodboardPhoto | null; note: string | null }

const slots = computed<SlotView[]>(() => {
  const d = data.value
  if (!d) return []
  const byKind = new Map(d.photos.map((p) => [String(p.kind), p]))
  const known = PHOTO_SLOTS.map((s) => ({ kind: s.kind as string, label: s.label, required: s.required }))
  const extra = d.photos
    .filter((p) => !PHOTO_SLOTS.some((s) => s.kind === p.kind))
    .map((p) => ({ kind: String(p.kind), label: String(p.kind), required: false }))
  return [...known, ...extra].map((s) => {
    const photo = byKind.get(s.kind) ?? null
    let note: string | null = null
    if (d.anonymized) note = 'удалено'
    else if (!photo) note = 'нет фото'
    else if (!photo.url) note = canSeeContacts.value ? 'ссылки нет' : 'видно только супер-админу'
    else if (brokenPhoto.value[s.kind]) note = 'ссылка истекла, обнови страницу'
    return { ...s, photo, note }
  })
})
function markBroken(kind: string): void {
  brokenPhoto.value = { ...brokenPhoto.value, [kind]: true }
}
const photoExplain = computed(() => {
  if (data.value?.anonymized) return 'Анкета обезличена через 30 дней после отправки: фото и контакты удалены, ответы остались.'
  if (!canSeeContacts.value) return 'Фото видит только супер-админ. Здесь видно, какие слоты заполнены.'
  return 'Ссылки на фото живут 10 минут: если картинка не открылась, обнови страницу. Каждое открытие карточки с фото записано в журнал CRM.'
})

// ── Ответы ────────────────────────────────────────────────────────────────────────────────────

const answers = computed(() => data.value?.answers ?? {})

function drapingAnswer(q: (typeof DRAPING)[number]): string | null {
  const v = answers.value.draping?.[q.key]
  return v ? (q.options[v] ?? v) : null
}

const directionRows = computed(() => {
  const list = answers.value.directions ?? []
  const byN = new Map<number, MoodboardDirectionAnswer>(list.map((x) => [x.n, x]))
  const rows = DIRECTIONS.map((d) => ({ n: d.n, name: d.name, desc: d.desc, ans: byN.get(d.n) ?? null }))
  const extra = list
    .filter((x) => !DIRECTIONS.some((d) => d.n === x.n))
    .map((x) => ({ n: x.n, name: directionName(x.n), desc: '', ans: x }))
  return [...rows, ...extra]
})
const directionsAnswered = computed(() => directionRows.value.filter((r) => r.ans).length)

const questionRows = computed(() => {
  const qs = answers.value.questions
  return QUESTIONS.map((q) => {
    const raw = qs?.[String(q.n)]
    return { ...q, answered: Array.isArray(raw), letters: sortLetters(raw ?? []) }
  })
})

const plantRows = computed(() => {
  const list = answers.value.plants ?? []
  const bySlug = new Map<string, MoodboardPlantAnswer>(list.map((x) => [x.slug, x]))
  const rows = Object.entries(PLANTS).map(([slug, name]) => ({ slug, name, ans: bySlug.get(slug) ?? null }))
  const extra = list.filter((x) => !(x.slug in PLANTS)).map((x) => ({ slug: x.slug, name: x.slug, ans: x }))
  return [...rows, ...extra]
})
const plantsAnswered = computed(() => plantRows.value.filter((r) => r.ans).length)
const PLANT_COUNT = Object.keys(PLANTS).length

/** «кошка · стройная и гладкая (абиссинский тип)», «лиса · «рыжая, зимняя»»: свой текст в кавычках. */
function pickDetail(p: MoodboardAnimalPick): string | null {
  const t = animalType(p.slug, p.type)
  if (!t) return null
  return t.own ? `«${t.text}»` : t.text
}

function featureLabel(f: string, other: string | null): string {
  const label = ANIMAL_FEATURES[f] ?? f
  return f === 'other' && other ? `${label}: ${other}` : label
}

// ── Воронка ───────────────────────────────────────────────────────────────────────────────────

const funnelMax = computed(() => Math.max(1, ...(data.value?.funnel ?? []).map((f) => f.seconds)))
function barWidth(sec: number): string {
  return `${Math.max(2, Math.round((Math.max(0, sec) / funnelMax.value) * 100))}%`
}
</script>

<template>
  <PageHeader :title="`Анкета №${id}`">
    <template #actions>
      <RouterLink class="btn small ghost link" :to="backTo">← К анкетам</RouterLink>
      <button
        v-if="data"
        class="btn small"
        type="button"
        :disabled="exporting"
        title="Файл для bridge.py: ответы, рост, порядок метафор, минуты"
        @click="exportJson"
      >
        {{ exporting ? 'Скачиваю…' : 'Скачать JSON' }}
      </button>
      <button
        v-if="data && canSeeContacts && data.status === 'SUBMITTED' && !data.anonymized"
        class="btn small"
        type="button"
        :disabled="packaging"
        title="Zip для ChatGPT: текст для чата, данные и картинки по порядку. Внутри анфас"
        @click="exportPackage"
      >
        {{ packaging ? 'Собираю…' : 'Скачать для генерации' }}
      </button>
    </template>
  </PageHeader>

  <div v-if="loading && !data" class="row"><div class="spinner" aria-label="Загружаю анкету" /></div>
  <EmptyState
    v-else-if="notFound"
    :text="`Анкеты №${id} нет.`"
    hint="Черновик без движения удаляется через 3 дня вместе с фото. Проверь номер или вернись к списку."
  >
    <RouterLink class="btn small ghost link" to="/moodboard">К анкетам</RouterLink>
  </EmptyState>
  <EmptyState v-else-if="loadFailed" text="Не удалось загрузить анкету." hint="Проверь соединение и попробуй ещё раз.">
    <button class="btn small ghost" type="button" @click="load">Повторить</button>
  </EmptyState>

  <div v-else-if="data" class="page-body" :class="{ dim: loading }">
    <!-- Кто и где остановилась -->
    <section class="card summary">
      <div class="summary__head">
        <div class="summary__who">
          <template v-if="hasContacts">
            <strong class="summary__name">{{ data.name ?? DASH }}</strong>
            <a
              v-if="data.telegram"
              :href="`https://t.me/${encodeURIComponent(data.telegram)}`"
              target="_blank"
              rel="noreferrer noopener"
            >
              @{{ data.telegram }}
            </a>
            <span v-else class="muted">ника нет</span>
            <a v-if="data.email" :href="`mailto:${data.email}`" class="summary__mail">{{ data.email }}</a>
            <span v-else class="muted">почты нет</span>
          </template>
          <span v-else class="muted">{{ contactsNote }}</span>
        </div>
        <div class="flags">
          <span class="badge" :class="statusOf(data.status).cls">{{ statusOf(data.status).label }}</span>
          <RouterLink
            v-if="data.duplicate_of != null"
            class="badge warn flag-link"
            :to="`/moodboard/${data.duplicate_of}`"
            title="Тот же ник или почта уже были в более ранней анкете"
          >
            дубль №{{ data.duplicate_of }}
          </RouterLink>
          <span
            v-if="data.captcha_unavailable || data.captcha_unavailable_submit"
            class="badge danger"
            :title="captchaWhere(data.captcha_unavailable, data.captcha_unavailable_submit) ?? undefined"
          >
            капча не грузилась
          </span>
          <span v-if="data.anonymized" class="badge grey">обезличена</span>
        </div>
      </div>
      <dl class="facts">
        <div>
          <dt>Шаг</dt>
          <dd>
            <span class="num">{{ data.step }} из {{ STEP_COUNT }}</span>
            <span v-if="STEPS[data.step]" class="muted"> · {{ STEPS[data.step] }}</span>
          </dd>
        </div>
        <div>
          <dt>На анкету</dt>
          <dd class="num">{{ data.active_minutes != null ? `${data.active_minutes} мин на экранах` : DASH }}<template v-if="data.minutes != null">, от первого до последнего ответа {{ data.minutes }} мин</template></dd>
        </div>
        <div>
          <dt>Создана</dt>
          <dd>{{ fmtDate(data.created_at) }}</dd>
        </div>
        <div>
          <dt>Отправлена</dt>
          <dd>{{ data.submitted_at ? fmtDate(data.submitted_at) : DASH }}</dd>
        </div>
        <div>
          <dt>Согласие</dt>
          <dd>
            <template v-if="data.consent_at">
              {{ fmtDate(data.consent_at) }}<span v-if="data.consent_version" class="muted">
                · версия {{ data.consent_version }}</span
              >
            </template>
            <template v-else>{{ DASH }}</template>
          </dd>
        </div>
      </dl>
    </section>

    <!-- Фото и рост -->
    <Section
      title="Фото и рост"
      :meta="data.height_cm != null ? `рост ${data.height_cm} см` : 'рост не указан'"
      :explain="photoExplain"
    >
      <ul class="photos">
        <li v-for="s in slots" :key="s.kind" class="photo">
          <a
            v-if="!s.note && s.photo?.url"
            :href="s.photo.url"
            class="photo__frame"
            target="_blank"
            rel="noreferrer noopener"
            :title="`${s.label}: открыть в полном размере`"
          >
            <img :src="s.photo.url" :alt="s.label" loading="lazy" @error="markBroken(s.kind)" />
          </a>
          <div v-else class="photo__frame photo__empty">{{ s.note }}</div>
          <div class="photo__cap">
            <span class="photo__label">{{ s.label }}</span>
            <span v-if="s.photo && s.photo.w && s.photo.h" class="muted num">{{ s.photo.w }}×{{ s.photo.h }}</span>
            <span v-else-if="s.required && !s.photo" class="muted">обязательное</span>
          </div>
        </li>
      </ul>
    </Section>

    <!-- 3. Драпинг -->
    <Section title="Драпинг">
      <p v-if="!answers.draping" class="muted">Раздел не заполнен.</p>
      <dl v-else class="qa">
        <div v-for="q in DRAPING" :key="q.key" class="qa__row">
          <dt>{{ q.text }}</dt>
          <dd v-if="drapingAnswer(q)" class="qa__ans">{{ drapingAnswer(q) }}</dd>
          <dd v-else class="muted">нет ответа</dd>
        </div>
      </dl>
    </Section>

    <!-- 4.1. Направления -->
    <Section title="Направления" :meta="`ответов ${directionsAnswered} из ${DIRECTIONS.length}`">
      <p v-if="!answers.directions" class="muted">Раздел не заполнен.</p>
      <ul v-else class="answers">
        <li v-for="r in directionRows" :key="r.n" class="ans">
          <div class="ans__head">
            <span class="ans__title" :title="r.desc || undefined">{{ r.n }}. {{ r.name }}</span>
            <span v-if="r.ans" class="badge" :class="markOf(r.ans.mark).cls">{{ markOf(r.ans.mark).label }}</span>
            <span v-else class="muted small">без ответа</span>
          </div>
          <div v-if="r.ans?.chips.length" class="chips">
            <span v-for="(c, i) in r.ans.chips" :key="i" class="chip">{{ c }}</span>
          </div>
          <p v-if="r.ans?.text" class="quote">{{ r.ans.text }}</p>
        </li>
      </ul>
    </Section>

    <!-- 4.2. Семь вопросов -->
    <Section title="Вопросы" explain="Варианты показаны в исходном порядке ранбука, человеку они шли перемешанными.">
      <p v-if="!answers.questions" class="muted">Раздел не заполнен.</p>
      <ul v-else class="answers">
        <li v-for="q in questionRows" :key="q.n" class="ans">
          <div class="ans__head">
            <span class="ans__title">{{ q.n }}. {{ q.text }}</span>
            <span class="muted small">{{ q.multi ? 'можно несколько' : 'один ответ' }}</span>
          </div>
          <ul v-if="q.letters.length" class="opts">
            <li v-for="l in q.letters" :key="l">
              <span class="opts__letter">{{ l }})</span> {{ q.options[l] ?? 'неизвестный вариант' }}
            </li>
          </ul>
          <p v-else class="muted small">{{ q.answered ? 'ничего не отмечено' : 'без ответа' }}</p>
        </li>
      </ul>
    </Section>

    <!-- 4.3. Животные -->
    <Section title="Животные">
      <p v-if="!answers.animals" class="muted">Раздел не заполнен.</p>
      <dl v-else class="kv">
        <div class="kv__row">
          <dt>Это я</dt>
          <dd>
            <ul v-if="answers.animals.me.length" class="picks">
              <li v-for="(p, i) in answers.animals.me" :key="i">
                <strong>{{ animalName(p.slug) }}</strong
                ><template v-if="pickDetail(p)"> · {{ pickDetail(p) }}</template>
              </li>
            </ul>
            <span v-else class="muted">не выбрано</span>
          </dd>
        </div>
        <div class="kv__row">
          <dt>Хочу такой образ</dt>
          <dd>
            <ul v-if="answers.animals.wish.length" class="picks">
              <li v-for="(p, i) in answers.animals.wish" :key="i">
                <strong>{{ animalName(p.slug) }}</strong
                ><template v-if="pickDetail(p)"> · {{ pickDetail(p) }}</template>
              </li>
            </ul>
            <span v-else class="muted">не выбрано</span>
          </dd>
        </div>
        <div v-if="answers.animals.own" class="kv__row">
          <dt>Своё животное</dt>
          <dd>«{{ answers.animals.own }}»</dd>
        </div>
        <div class="kv__row">
          <dt>Что узнаёт</dt>
          <dd>
            <div v-if="answers.animals.features.length" class="chips">
              <span v-for="f in answers.animals.features" :key="f" class="chip">
                {{ featureLabel(f, answers.animals.feature_other) }}
              </span>
            </div>
            <span v-else class="muted">признаки не отмечены</span>
          </dd>
        </div>
        <div class="kv__row">
          <dt>Что именно узнаю</dt>
          <dd>
            <p v-if="answers.animals.text" class="quote">{{ answers.animals.text }}</p>
            <span v-else class="muted">{{ DASH }}</span>
          </dd>
        </div>
      </dl>
    </Section>

    <!-- 4.3. Растения -->
    <Section title="Растения" :meta="`ответов ${plantsAnswered} из ${PLANT_COUNT}`">
      <p v-if="!answers.plants" class="muted">Раздел не заполнен.</p>
      <ul v-else class="answers">
        <li v-for="r in plantRows" :key="r.slug" class="ans">
          <div class="ans__head">
            <span class="ans__title">{{ r.name }}</span>
            <template v-if="r.ans">
              <span class="badge" :class="markOf(r.ans.mark).cls">{{ markOf(r.ans.mark).label }}</span>
              <span v-if="r.ans.mark === 'love' && r.ans.aspiration" class="badge grey">
                {{ ASPIRATION[r.ans.aspiration] ?? r.ans.aspiration }}
              </span>
            </template>
            <span v-else class="muted small">без ответа</span>
          </div>
          <div v-if="r.ans?.chips.length" class="chips">
            <span v-for="(c, i) in r.ans.chips" :key="i" class="chip">{{ c }}</span>
          </div>
          <p v-if="r.ans?.text" class="quote">{{ r.ans.text }}</p>
        </li>
      </ul>
    </Section>

    <!-- 4.4. Среда -->
    <Section title="Среда">
      <p v-if="!answers.env" class="muted">Раздел не заполнен.</p>
      <dl v-else class="kv">
        <div class="kv__row">
          <dt>Пространство</dt>
          <dd>
            <ul v-if="answers.env.spaces.length" class="picks">
              <li v-for="(s, i) in answers.env.spaces" :key="i">
                <strong>{{ spaceName(s.space) }}</strong>:
                <template v-if="s.variety === 'own'">своё<template v-if="s.own">, «{{ s.own }}»</template></template>
                <template v-else>{{ varietyName(s.space, s.variety) }}</template>
              </li>
            </ul>
            <span v-else class="muted">не выбрано</span>
          </dd>
        </div>
        <div class="kv__row">
          <dt>Атмосфера</dt>
          <dd>
            <template v-if="answers.env.atmosphere">
              {{ ATMOSPHERES[answers.env.atmosphere] ?? answers.env.atmosphere }}
            </template>
            <span v-else class="muted">не выбрана</span>
          </dd>
        </div>
      </dl>
    </Section>

    <!-- Время по экранам -->
    <Section
      title="Время по экранам"
      :meta="data.minutes != null ? `всего ${data.minutes} мин` : undefined"
      explain="Сколько времени человек провёл на каждом экране, по событиям лендинга."
    >
      <p v-if="!data.funnel.length" class="muted">Событий по экранам нет.</p>
      <table v-else class="table funnel">
        <thead>
          <tr>
            <th>Экран</th>
            <th>Время</th>
            <th class="funnel__bar-col"><span class="sr-only">Доля от самого долгого экрана</span></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(f, i) in data.funnel" :key="i">
            <td :title="f.screen">{{ screenLabel(f.screen) }}</td>
            <td class="num nowrap">{{ fmtSeconds(f.seconds) }}</td>
            <td class="funnel__bar-col" aria-hidden="true">
              <span class="funnel__bar" :style="{ width: barWidth(f.seconds) }" />
            </td>
          </tr>
        </tbody>
      </table>
    </Section>
  </div>
</template>

<style scoped>
.page-body {
  transition: opacity var(--dur-1) var(--ease-out);
}
.page-body.dim {
  opacity: 0.6;
}
.small {
  font-size: var(--t-cap);
}
.nowrap {
  white-space: nowrap;
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
}

/* Шапка анкеты */
.summary {
  display: grid;
  gap: var(--s-4);
}
.summary__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--s-3);
  flex-wrap: wrap;
}
.summary__who {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.summary__name {
  font-size: var(--t-h2);
}
.summary__mail {
  overflow-wrap: anywhere;
}
.flags {
  display: flex;
  gap: var(--s-1);
  flex-wrap: wrap;
}
.flag-link {
  text-decoration: none;
}
.flag-link:hover {
  text-decoration: underline;
}
.facts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--s-3) var(--s-5);
  padding-top: var(--s-3);
  border-top: 1px solid var(--line);
}
.facts dt {
  font-size: var(--t-cap);
  font-weight: 600;
  color: var(--muted);
}
.facts dd {
  margin: 0;
  font-size: var(--t-sm);
}

/* Фото */
.photos {
  list-style: none;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: var(--s-3);
}
.photo {
  display: grid;
  gap: var(--s-1);
  min-width: 0;
}
.photo__frame {
  display: grid;
  place-items: center;
  aspect-ratio: 3 / 4;
  border-radius: var(--r-md);
  background: var(--surface-sunk);
  overflow: hidden;
}
.photo__frame img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.photo__empty {
  padding: var(--s-3);
  border: 1px dashed var(--line);
  background: transparent;
  color: var(--muted);
  font-size: var(--t-cap);
  text-align: center;
  text-wrap: balance;
}
.photo__cap {
  display: flex;
  justify-content: space-between;
  gap: var(--s-2);
  font-size: var(--t-cap);
}
.photo__label {
  font-weight: 600;
}

/* Ответы */
.qa,
.kv {
  display: grid;
  margin: 0;
}
.qa__row,
.kv__row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: var(--s-1) var(--s-4);
  padding: var(--s-2) 0;
  border-bottom: 1px solid var(--line);
  font-size: var(--t-sm);
}
.kv__row {
  grid-template-columns: 180px minmax(0, 1fr);
}
.qa__row:last-child,
.kv__row:last-child {
  border-bottom: none;
}
.qa dd,
.kv dd {
  margin: 0;
  min-width: 0;
}
.kv dt {
  color: var(--muted);
  font-weight: 600;
}
.qa__ans {
  font-weight: 600;
}
.answers {
  list-style: none;
  padding: 0;
  display: grid;
}
.ans {
  display: grid;
  gap: var(--s-2);
  padding: var(--s-3) 0;
  border-bottom: 1px solid var(--line);
  font-size: var(--t-sm);
}
.ans:first-child {
  padding-top: 0;
}
.ans:last-child {
  border-bottom: none;
  padding-bottom: 0;
}
.ans__head {
  display: flex;
  align-items: center;
  gap: var(--s-2);
  flex-wrap: wrap;
}
.ans__title {
  font-weight: 600;
  margin-right: auto;
}
.chips {
  display: flex;
  gap: var(--s-1);
  flex-wrap: wrap;
}
.chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 10px;
  border-radius: var(--r-pill);
  border: 1px solid var(--line);
  background: var(--surface-sunk);
  color: var(--ink);
  font-size: var(--t-cap);
}
.quote {
  max-width: 72ch;
  padding: var(--s-2) var(--s-3);
  border-radius: var(--r-sm);
  background: var(--surface-sunk);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  text-wrap: pretty;
}
.opts {
  list-style: none;
  padding: 0;
  display: grid;
  gap: 2px;
}
.opts__letter {
  font-weight: 700;
}
.picks {
  list-style: none;
  padding: 0;
  display: grid;
  gap: 2px;
}

/* Время по экранам */
.funnel {
  font-size: var(--t-sm);
}
.funnel__bar-col {
  width: 40%;
}
.funnel__bar {
  display: block;
  height: 8px;
  border-radius: var(--r-pill);
  background: var(--primary-soft);
}

@media (max-width: 720px) {
  .qa__row,
  .kv__row {
    grid-template-columns: 1fr;
  }
  .funnel__bar-col {
    width: 30%;
    min-width: 80px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .page-body {
    transition: none;
  }
}
</style>
