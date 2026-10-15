<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'

import { ApiError } from '../api/client'
import {
  downloadMoodboardExport,
  downloadMoodboardPackage,
  getMoodboardApplication,
  type MoodboardDetail,
  type MoodboardPhoto,
  type MoodboardReadableAnimal,
} from '../api/moodboard'
import { EmptyState, PageHeader, Section } from '../components/ui'
import { fmtDate } from '../lib/format'
import {
  DASH,
  PHOTO_SLOTS,
  STEPS,
  STEP_COUNT,
  captchaWhere,
  fmtSeconds,
  meaningOf,
  screenLabel,
  statusOf,
} from '../lib/moodboard'
import { auth } from '../stores/auth'
import { toast } from '../stores/toast'

/**
 * Карточка анкеты «Твой мудборд» (v2-4 README §4). Только чтение: фото, ответы v2.4 так, как их
 * прочитает ChatGPT (`readable` с бэка: подписи и статусы те же, что в пакете), время по экранам,
 * «Скачать JSON» с сырыми ответами и «Скачать для генерации» (zip для ChatGPT).
 *
 * Анкеты прошлых версий (до 15.10) печатаются сырым JSON: их вопросы и коды другие, рисовать их
 * по-новому значило бы держать здесь второй словарь ради нескольких тестовых строк. Модератору
 * бэк не отдаёт контакты и ссылки на фото; супер-админу каждый ответ с фото пишется в журнал CRM.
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

/** Пакет собирается только для отправленной анкеты v2.4, до обезличивания. */
const canPackage = computed(
  () =>
    !!data.value &&
    canSeeContacts.value &&
    data.value.status === 'SUBMITTED' &&
    !data.value.anonymized &&
    !!data.value.readable,
)

// ── Шапка ─────────────────────────────────────────────────────────────────────────────────────

const canSeeContacts = computed(() => auth.isSuperadmin)
const hasContacts = computed(() => !!(data.value?.name || data.value?.telegram || data.value?.email))
const contactsNote = computed(() => {
  if (data.value?.anonymized) return 'Контакты удалены: анкета обезличена.'
  if (!canSeeContacts.value) return 'Имя, ник и почту видит только супер-админ.'
  return 'Контактов нет.'
})

// ── Фото ──────────────────────────────────────────────────────────────────────────────────────

type SlotView = { kind: string; label: string; photo: MoodboardPhoto | null; note: string | null }

const slots = computed<SlotView[]>(() => {
  const d = data.value
  if (!d) return []
  const byKind = new Map(d.photos.map((p) => [String(p.kind), p]))
  const extra = d.photos
    .filter((p) => !PHOTO_SLOTS.some((s) => s.kind === p.kind))
    .map((p) => ({ kind: String(p.kind), label: String(p.kind) }))
  return [...PHOTO_SLOTS, ...extra].map((s) => {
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

/** Разрешение на портрет в мудборде (v2.4, шаг 6). */
const portraitUse = computed(() => {
  const photo = data.value?.answers.photo as { portrait_use?: unknown } | undefined
  return photo?.portrait_use === true
})
const photoMeta = computed(() => {
  if (!data.value?.readable) return undefined
  return portraitUse.value ? 'разрешила вставить в мудборд' : 'в мудборд не разрешила'
})
const photoExplain = computed(() => {
  if (data.value?.anonymized) return 'Анкета обезличена через 30 дней после отправки: фото и контакты удалены, ответы остались.'
  if (!canSeeContacts.value) return 'Фото видит только супер-админ. Здесь видно, какие слоты заполнены.'
  return 'Фото по желанию. В пакет для генерации портрет попадает, только если она разрешила. Ссылки живут 10 минут: если картинка не открылась, обнови страницу. Каждое открытие карточки с фото записано в журнал CRM.'
})

// ── Ответы ────────────────────────────────────────────────────────────────────────────────────

const r = computed(() => data.value?.readable ?? null)
const rawAnswers = computed(() => JSON.stringify(data.value?.answers ?? {}, null, 2))
const DIRECTION_COUNT = 14

function animalLine(a: MoodboardReadableAnimal): string {
  return a.type ? `${a.animal} · ${a.type}` : a.animal
}

/** Пустые разделы: черновик мог до них не дойти, а в v2.4 любой вопрос можно пропустить. */
const colorsEmpty = computed(() => {
  const c = r.value?.colors
  return !c || (!c.favorite.items.length && !c.avoid && !c.face_comparisons.length && !c.face_observations.length)
})
const animalsEmpty = computed(() => {
  const a = r.value?.animals
  return !a || (!a.me.length && !a.wish.length && !a.own && !a.none && !a.recognises.chosen.length && !a.recognises.text)
})
const plantsEmpty = computed(() => {
  const p = r.value?.plants
  return !p || (!p.items.length && !p.own && !p.none)
})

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
        title="Сырые ответы, порядок метафор и минуты"
        @click="exportJson"
      >
        {{ exporting ? 'Скачиваю…' : 'Скачать JSON' }}
      </button>
      <button
        v-if="canPackage"
        class="btn small"
        type="button"
        :disabled="packaging"
        title="Zip для ChatGPT: текст для чата, данные, паспорта и картинки по порядку. Портрет внутри, только если она разрешила"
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
          <span v-if="!data.readable" class="badge warn" title="Вопросы и коды прошлой версии: ответы показаны как есть, пакет не собирается">
            анкета v{{ data.version }}
          </span>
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
            <span v-if="data.readable && STEPS[data.step]" class="muted"> · {{ STEPS[data.step] }}</span>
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

    <!-- Фото -->
    <Section title="Фото" :meta="photoMeta" :explain="photoExplain">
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
          </div>
        </li>
      </ul>
    </Section>

    <!-- Прошлая версия: как есть -->
    <Section
      v-if="!r"
      :title="`Ответы (анкета v${data.version})`"
      explain="Анкета прошлой версии: вопросы и коды были другими, ответы показаны как пришли."
    >
      <pre class="raw">{{ rawAnswers }}</pre>
    </Section>

    <template v-else>
      <!-- Главное -->
      <Section title="Главное" explain="Её главная ассоциация: с неё ChatGPT начинает ядро мудборда.">
        <dl class="kv">
          <div class="kv__row">
            <dt>Одна главная ассоциация</dt>
            <dd>
              <p v-if="r.final.main_association" class="quote">{{ r.final.main_association.text }}</p>
              <span v-else class="muted">без ответа</span>
            </dd>
          </div>
          <div class="kv__row">
            <dt>Чего не было в вопросах</dt>
            <dd>
              <p v-if="r.final.missing" class="quote">{{ r.final.missing.text }}</p>
              <span v-else class="muted">без ответа</span>
            </dd>
          </div>
        </dl>
      </Section>

      <!-- Одежда -->
      <Section title="Одежда" :meta="`ответов ${r.styles.length} из ${DIRECTION_COUNT}`">
        <p v-if="!r.styles.length" class="muted">Ни на одно направление не ответила.</p>
        <ul v-else class="answers">
          <li v-for="st in r.styles" :key="st.id" class="ans">
            <div class="ans__head">
              <span class="ans__title">{{ st.passport }}. {{ st.direction }}</span>
              <span class="badge" :class="meaningOf(st.status).cls">{{ meaningOf(st.status).label }}</span>
            </div>
            <p v-if="st.reaction" class="small">{{ st.reaction }}<template v-if="st.wearing"> · {{ st.wearing.toLowerCase() }}</template></p>
            <div v-if="st.when.length" class="chips">
              <span v-for="(w, i) in st.when" :key="i" class="chip">{{ w }}</span>
            </div>
            <p v-if="st.liked" class="quote"><span class="quote__tag">Нравится</span>{{ st.liked }}</p>
            <p v-if="st.disliked" class="quote"><span class="quote__tag">Не нравится</span>{{ st.disliked }}</p>
          </li>
        </ul>
        <p v-if="r.styles_not_answered.length" class="muted small skipped">
          Без ответа: {{ r.styles_not_answered.join(', ') }}
        </p>
        <dl v-if="r.details.length" class="kv details">
          <div v-for="d in r.details" :key="d.id" class="kv__row">
            <dt>{{ d.question.replace('Какие детали приятнее видеть в образах? ', '') }}</dt>
            <dd class="qa__ans">{{ d.answer }}</dd>
          </div>
        </dl>
      </Section>

      <!-- Самоощущение -->
      <Section title="Самоощущение" :meta="`ответов ${r.self_answers.length} из 7`">
        <p v-if="!r.self_answers.length" class="muted">Ни на один вопрос не ответила.</p>
        <ul v-else class="answers">
          <li v-for="q in r.self_answers" :key="q.id" class="ans">
            <div class="ans__head">
              <span class="ans__title">{{ q.id }}. {{ q.question }}</span>
              <span class="badge" :class="meaningOf(q.status).cls">{{ meaningOf(q.status).label }}</span>
            </div>
            <div class="chips">
              <span v-for="(c, i) in q.chosen" :key="i" class="chip">{{ c }}</span>
              <span v-if="q.own" class="chip chip--own">«{{ q.own }}»</span>
            </div>
            <p v-if="q.where?.length" class="small">Где: {{ q.where.join(', ') }}</p>
            <p v-if="q.too_much" class="quote"><span class="quote__tag">Уже слишком</span>{{ q.too_much }}</p>
          </li>
        </ul>
      </Section>

      <!-- Места -->
      <Section title="Места">
        <p v-if="!r.places.length" class="muted">Места не выбрала.</p>
        <ul v-else class="answers">
          <li v-for="pl in r.places" :key="pl.id" class="ans">
            <div class="ans__head">
              <span class="ans__title">{{ pl.place }}<template v-if="pl.variety"> · {{ pl.variety }}</template></span>
              <span class="badge" :class="meaningOf(pl.status).cls">{{ pl.relevance ?? meaningOf(pl.status).label }}</span>
            </div>
            <p v-if="pl.atmosphere" class="small">Атмосфера: {{ pl.atmosphere }}</p>
            <div v-if="pl.what_matters.length" class="chips">
              <span v-for="(w, i) in pl.what_matters" :key="i" class="chip">{{ w }}</span>
            </div>
          </li>
        </ul>
      </Section>

      <!-- Цвет -->
      <Section title="Цвет" explain="Любимые цвета это её вкус. Сравнения у лица и наблюдения это самоотчёт, не цветотип.">
        <p v-if="colorsEmpty" class="muted">Раздел пропущен.</p>
        <dl v-else class="kv">
          <div class="kv__row">
            <dt>Любимые</dt>
            <dd>
              <ul v-if="r.colors.favorite.items.length" class="swatches">
                <li v-for="c in r.colors.favorite.items" :key="c.id">
                  <span v-if="c.hex" class="swatch" :style="{ background: c.hex }" aria-hidden="true" />
                  <span v-else class="swatch swatch--own" aria-hidden="true" />
                  {{ c.hex ? c.color : `«${c.color}»` }}
                </li>
              </ul>
              <span v-else class="muted">не выбрала</span>
            </dd>
          </div>
          <div class="kv__row">
            <dt>Не хочет</dt>
            <dd>
              <p v-if="r.colors.avoid" class="quote">{{ r.colors.avoid.text }}</p>
              <span v-else class="muted">{{ DASH }}</span>
            </dd>
          </div>
          <div v-for="c in r.colors.face_comparisons" :key="c.id" class="kv__row">
            <dt :title="`${c.left} или ${c.right}`">{{ c.id }}</dt>
            <dd>
              {{ c.answer ?? 'без ответа' }}<span v-if="c.confidence" class="muted"> · {{ c.confidence.toLowerCase() }}</span>
              <p v-if="c.noticed" class="quote">{{ c.noticed }}</p>
            </dd>
          </div>
          <div v-for="o in r.colors.face_observations" :key="o.id" class="kv__row">
            <dt>{{ o.question }}</dt>
            <dd>{{ o.answer }}</dd>
          </div>
        </dl>
      </Section>

      <!-- Животные -->
      <Section title="Животные">
        <p v-if="animalsEmpty" class="muted">Раздел пропущен.</p>
        <dl v-else class="kv">
          <div class="kv__row">
            <dt>Это я</dt>
            <dd>
              <ul v-if="r.animals.me.length" class="picks">
                <li v-for="a in r.animals.me" :key="a.id">{{ animalLine(a) }}</li>
              </ul>
              <span v-else class="muted">{{ r.animals.none ? 'никого' : 'не выбрано' }}</span>
            </dd>
          </div>
          <div class="kv__row">
            <dt>Хочу такой образ</dt>
            <dd>
              <ul v-if="r.animals.wish.length" class="picks">
                <li v-for="a in r.animals.wish" :key="a.id">{{ animalLine(a) }}</li>
              </ul>
              <span v-else class="muted">{{ r.animals.none ? 'никого' : 'не выбрано' }}</span>
            </dd>
          </div>
          <div v-if="r.animals.own" class="kv__row">
            <dt>Своё животное</dt>
            <dd>«{{ r.animals.own.text }}»</dd>
          </div>
          <div v-if="r.animals.recognises.chosen.length || r.animals.recognises.text" class="kv__row">
            <dt>Что узнаёт</dt>
            <dd>
              <div v-if="r.animals.recognises.chosen.length" class="chips">
                <span v-for="(f, i) in r.animals.recognises.chosen" :key="i" class="chip">
                  {{ f === 'Другое' && r.animals.recognises.other ? `Другое: ${r.animals.recognises.other}` : f }}
                </span>
              </div>
              <p v-if="r.animals.recognises.text" class="quote">{{ r.animals.recognises.text }}</p>
            </dd>
          </div>
        </dl>
      </Section>

      <!-- Растения -->
      <Section title="Растения" :meta="r.plants.items.length ? `выбрано ${r.plants.items.length}` : undefined">
        <p v-if="plantsEmpty" class="muted">Раздел пропущен.</p>
        <template v-else>
          <p v-if="r.plants.none" class="muted">Ни одно.</p>
          <ul v-if="r.plants.items.length" class="answers">
            <li v-for="p in r.plants.items" :key="p.id" class="ans">
              <div class="ans__head">
                <span class="ans__title" :title="p.card">{{ p.plant }}</span>
                <span class="badge" :class="meaningOf(p.status).cls">{{ p.relevance ?? 'выбрано без смысла' }}</span>
              </div>
              <div v-if="p.refine.length" class="chips">
                <span v-for="(c, i) in p.refine" :key="i" class="chip">{{ c }}</span>
              </div>
              <p v-if="p.text" class="quote">{{ p.text }}</p>
            </li>
          </ul>
          <p v-if="r.plants.own" class="small">Своё растение: «{{ r.plants.own.text }}»</p>
        </template>
      </Section>

      <!-- Что уйдёт в ChatGPT -->
      <Section
        title="Картинки для ChatGPT"
        :meta="`${r.attachments.length} шт.`"
        explain="Карточки из анкеты, которые пакет прикладывает к сообщению, по порядку. Портрет в чат не уходит: его вставляют в пустую ячейку вручную."
      >
        <ol v-if="r.attachments.length" class="attach">
          <li v-for="a in r.attachments" :key="a.n">{{ a.what }}</li>
        </ol>
        <p v-else class="muted">Картинок нет: животных и растений «это я» она не выбрала.</p>
        <p class="small">
          Ячейка под портрет:
          <strong>{{ r.photo.portrait_cell ? 'есть' : 'нет' }}</strong>
          <span class="muted">
            · {{ r.photo.portrait_cell ? 'фото разрешено и загружено' : 'нет разрешения или фото' }}</span
          >
        </p>
      </Section>
    </template>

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
.picks {
  list-style: none;
  padding: 0;
  display: grid;
  gap: 2px;
}

.chip--own {
  font-style: italic;
}
.quote__tag {
  display: block;
  margin-bottom: 2px;
  font-size: var(--t-cap);
  font-weight: 600;
  color: var(--muted);
}
.skipped {
  margin-top: var(--s-3);
}
.details {
  margin-top: var(--s-3);
  padding-top: var(--s-2);
  border-top: 1px solid var(--line);
}
.swatches {
  list-style: none;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: var(--s-2) var(--s-4);
}
.swatches li {
  display: inline-flex;
  align-items: center;
  gap: var(--s-1);
}
.swatch {
  width: 18px;
  height: 18px;
  border-radius: var(--r-pill);
  box-shadow: inset 0 0 0 1px var(--line);
}
.swatch--own {
  background: repeating-linear-gradient(45deg, var(--surface-sunk) 0 3px, var(--line) 3px 5px);
}
.attach {
  margin: 0 0 var(--s-2);
  padding-left: 1.4em;
  display: grid;
  gap: 2px;
  font-size: var(--t-sm);
}
.raw {
  max-height: 520px;
  overflow: auto;
  padding: var(--s-3);
  border-radius: var(--r-sm);
  background: var(--surface-sunk);
  font-size: var(--t-cap);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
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
