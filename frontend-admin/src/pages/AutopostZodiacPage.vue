<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import {
  generateZodiacLook,
  getZodiacOverview,
  listPosts,
  type AutopostCoverageGroup,
  type AutopostPost,
  type AutopostZodiacLastPost,
  type AutopostZodiacOverview,
  type AutopostZodiacPostRef,
  type AutopostZodiacSign,
  type AutopostZodiacVerdict,
} from '../api/autopost'
import { ApiError } from '../api/client'
import { EmptyState, PageHeader, Section, SubNav } from '../components/ui'
import {
  AUTOPOST_SUBNAV,
  STATUS_BADGE,
  fmtDayRange,
  fmtDayShort,
  fmtDayShortWd,
  fmtForDate,
  fmtMsk,
  glyphText,
  signBadge,
  weekdaysText,
  zodiacQueueLink,
} from '../lib/autopost'
import { pct, plural } from '../lib/format'
import { toast } from '../stores/toast'

/**
 * §18.7 «Звёзды» (D-184): обзор рубрики «образы по знакам зодиака». Сверху сезон и расписание,
 * дальше 12 карточек знаков с покрытием каталога и кнопкой «Собрать образ», внизу последние посты
 * рубрики. Работа с постом (текст, пэкшоты, публикация) идёт только в общей очереди: один источник
 * правды, отсюда туда ведут ссылки. Слабое покрытие предупреждает, но не блокирует: стилист может
 * собрать образ и из тонкого пула, а сезонный знак не блокируется никогда.
 */
const POSTS_LIMIT = 8

const data = ref<AutopostZodiacOverview | null>(null)
const loading = ref(false)
const loadFailed = ref(false)

const posts = ref<AutopostPost[]>([])
const postsLoaded = ref(false)
const postsFailed = ref(false)

async function load(silent = false): Promise<void> {
  if (!silent) loading.value = true
  try {
    data.value = await getZodiacOverview()
    loadFailed.value = false
  } catch (e) {
    loadFailed.value = !data.value
    if (!silent) toast.err(e)
  } finally {
    if (!silent) loading.value = false
  }
}

/** Последние посты рубрики, любой статус: короткий список без действий. Ошибка здесь не роняет
 *  страницу: знаки важнее, список покажет «не загрузился» с повтором. */
async function loadPosts(): Promise<void> {
  try {
    const out = await listPosts({ kind: 'zodiac_look', limit: POSTS_LIMIT })
    posts.value = out.items
    postsFailed.value = false
  } catch {
    postsFailed.value = true
  } finally {
    postsLoaded.value = true
  }
}

function refresh(): void {
  void load()
  void loadPosts()
}
onMounted(refresh)

// ── Шапка: автоматика и строка состояния ────────────────────────────────────────────────────

const subtitle = computed(() => {
  const s = data.value?.schedule
  if (!s) return 'Рубрика в Telegram-канале вслед за образом дня: образ в духе знака, без прогнозов.'
  if (!s.enabled || !s.autopost_enabled) {
    const why = s.autopost_enabled ? '' : ' (весь автопостинг на паузе)'
    return `Автосборка выключена${why}: образы по знакам собираются только кнопкой в карточке знака.`
  }
  const days = weekdaysText(s.weekdays)
  return days
    ? `Автосборка включена: ${days} и в день смены знака.`
    : 'Автосборка включена: только в день смены знака.'
})

/** Сезонный знак из списка: там есть падежи («сезон Скорпиона»), в `season` только имя. */
const seasonSign = computed(() => data.value?.signs.find((s) => s.key === data.value?.season.key) ?? null)

const state = computed(() => {
  const d = data.value
  if (!d) return null
  return {
    seasonGen: seasonSign.value?.name_gen ?? d.season.name,
    range: fmtDayRange(d.season.starts, d.season.ends),
    nextName: d.next.name,
    nextFrom: fmtDayShort(d.next.starts),
    nextAuto: d.schedule.next_auto ? fmtDayShortWd(d.schedule.next_auto) : null,
  }
})

/** Сезонный знак первым, дальше по кругу зодиака: второй в сетке — тот, что «дальше». */
const ordered = computed<AutopostZodiacSign[]>(() => {
  const signs = data.value?.signs ?? []
  const i = signs.findIndex((s) => s.is_season)
  return i <= 0 ? signs : [...signs.slice(i), ...signs.slice(0, i)]
})

// ── Карточка знака ──────────────────────────────────────────────────────────────────────────

const GROUPS: { key: AutopostCoverageGroup; label: string }[] = [
  { key: 'TOPS', label: 'Верх' },
  { key: 'BOTTOMS', label: 'Низ' },
  { key: 'DRESSES', label: 'Платья' },
  { key: 'OUTERWEAR', label: 'Верхняя одежда' },
  { key: 'FOOTWEAR', label: 'Обувь' },
]

/** Вердикт словами: цвет точки дублирует слово, а не заменяет его. */
const VERDICT: Record<AutopostZodiacVerdict, { label: string; cls: string }> = {
  ok: { label: 'хватает', cls: 'cover--ok' },
  thin: { label: 'мало', cls: 'cover--thin' },
  none: { label: 'не из чего собрать', cls: 'cover--none' },
}

function verdictOf(s: AutopostZodiacSign): { label: string; cls: string } {
  return VERDICT[s.coverage.verdict] ?? VERDICT.none
}

/** «хватает · размечено 72%» / «мало: нет обуви · размечено 54%». */
function coverageText(s: AutopostZodiacSign): string {
  const c = s.coverage
  const notes = (c.notes ?? []).filter(Boolean).join(', ')
  const head = c.verdict === 'ok' || !notes ? verdictOf(s).label : `${verdictOf(s).label}: ${notes}`
  return `${head} · размечено ${pct((c.tagged_share ?? 0) * 100)}`
}

function groupCell(s: AutopostZodiacSign, key: AutopostCoverageGroup): { strong: number; total: number } {
  return s.coverage.groups?.[key] ?? { strong: 0, total: 0 }
}

function lowerFirst(text: string): string {
  return text ? text.charAt(0).toLowerCase() + text.slice(1) : text
}

/** «12 окт · в канале» / «12 окт · не вышел: нет погоды» / «постов не было». */
function lastPostText(lp: AutopostZodiacLastPost | null): string {
  if (!lp) return 'постов не было'
  const when = lp.for_date ? fmtDayShort(lp.for_date) : fmtMsk(lp.published_at)
  if (lp.status === 'failed') return `${when} · не вышел${lp.fail_reason ? `: ${lp.fail_reason}` : ''}`
  const label = STATUS_BADGE[lp.status]?.label ?? lp.status
  return `${when} · ${lowerFirst(label)}`
}

function liveLabel(lp: AutopostZodiacPostRef): string {
  return lp.status === 'draft' ? 'Черновик ждёт: открыть' : 'Пост в очереди: открыть'
}

const expanded = ref<Record<string, boolean>>({})
function toggle(key: string): void {
  expanded.value = { ...expanded.value, [key]: !expanded.value[key] }
}

// ── «Собрать образ» (§18.8): модератор, `occasion='manual'`, один живой пост на знак ────────

const generating = ref<string | null>(null)

async function generate(s: AutopostZodiacSign): Promise<void> {
  if (generating.value) return
  generating.value = s.key
  try {
    const p = await generateZodiacLook(s.key)
    if (p.status === 'failed') {
      toast.warn(`Образ для ${s.name_gen} не собрался: ${p.fail_reason ?? 'причина в очереди'}`)
    } else {
      toast.ok(`Образ для ${s.name_gen} собран, он во вкладке «Ждут». Дальше «Пэкшотить» или «Нарисовать GPT»`)
    }
  } catch (e) {
    if (e instanceof ApiError && e.code === 'autopost_sign_busy') {
      toast.warn('У этого знака уже есть живой пост: отклони его или дождись публикации')
    } else {
      toast.err(e)
    }
  } finally {
    generating.value = null
    // И после успеха, и после 409: обзор устарел (живой пост, дата последнего, счётчик).
    void load(true)
    void loadPosts()
  }
}

// ── Посты рубрики ───────────────────────────────────────────────────────────────────────────

function postWhen(p: AutopostPost): string {
  return fmtForDate(p.for_date) || fmtMsk(p.created_at)
}
function postBadge(p: AutopostPost): { label: string; cls: string } {
  return STATUS_BADGE[p.status] ?? { label: p.status, cls: 'grey' }
}
</script>

<template>
  <PageHeader title="Образы по знакам зодиака" :subtitle="subtitle">
    <template #actions>
      <button class="btn small ghost" type="button" :disabled="loading" @click="refresh">Обновить</button>
    </template>
  </PageHeader>
  <SubNav :items="AUTOPOST_SUBNAV" aria-label="Разделы автопостинга" class="section-nav" />

  <ul v-if="loading && !data" class="signs" aria-busy="true" aria-label="Загружаю знаки">
    <li v-for="i in 12" :key="i" class="card sign sk">
      <span class="sk__glyph" />
      <span class="sk__line sk__line--w60" />
      <span class="sk__line sk__line--w40" />
      <span class="sk__line sk__line--w90" />
      <span class="sk__line sk__line--w70" />
    </li>
  </ul>
  <EmptyState v-else-if="loadFailed" text="Не удалось загрузить знаки." hint="Проверь соединение и попробуй ещё раз.">
    <button class="btn small ghost" type="button" @click="refresh">Повторить</button>
  </EmptyState>

  <template v-else-if="data && state">
    <p class="state" role="status">
      Сейчас сезон <strong>{{ state.seasonGen }}</strong> ({{ state.range }}). Дальше {{ state.nextName }} с
      {{ state.nextFrom }}.
      <template v-if="state.nextAuto"> Ближайший автопост: {{ state.nextAuto }}.</template>
      <template v-else> Автопост не назначен: рубрика собирается кнопкой.</template>
    </p>

    <ul class="signs" :class="{ dim: loading }">
      <li
        v-for="s in ordered"
        :key="s.key"
        class="card sign"
        :class="{ 'sign--season': s.is_season }"
        :aria-labelledby="`sign-${s.key}`"
      >
        <header class="sign__head">
          <span class="sign__glyph" aria-hidden="true">{{ glyphText(s.glyph) }}</span>
          <div class="sign__name">
            <h2 :id="`sign-${s.key}`">{{ s.name }}</h2>
            <p class="sign__dates">{{ s.dates_text }}</p>
          </div>
          <span v-if="s.is_season" class="badge rose" title="Идёт сезон этого знака">сезон</span>
        </header>

        <p class="sign__arch" :title="s.archetype">{{ s.archetype }}</p>

        <div class="palette">
          <ul class="swatches" :aria-label="`Палитра: ${s.words.colors}`">
            <li v-for="(hex, i) in s.palette.slice(0, 5)" :key="`${hex}-${i}`" :style="{ background: hex }" :title="hex">
              <span class="sr-only">{{ hex }}</span>
            </li>
          </ul>
          <p class="cap muted">{{ s.words.colors }}</p>
        </div>

        <p class="cover" :class="verdictOf(s).cls">
          <span class="cover__dot" aria-hidden="true" />
          <span><span class="muted">Покрытие:</span> {{ coverageText(s) }}</span>
        </p>
        <p v-if="s.coverage.verdict === 'none'" class="cover-note">
          Собрать всё равно можно: стилист попробует, но вещи, по которой узнаётся знак, может не найтись.
        </p>

        <p class="last"><span class="muted">Последний пост:</span> {{ lastPostText(s.last_post) }}</p>

        <div class="sign__actions">
          <RouterLink
            v-if="s.live_post"
            :to="zodiacQueueLink(s.live_post.status)"
            class="btn small ghost sign__go"
            :title="`Пост #${s.live_post.id}: у знака может быть только один живой пост`"
          >
            {{ liveLabel(s.live_post) }}
          </RouterLink>
          <button
            v-else
            class="btn small sign__go"
            :class="{ rose: s.is_season }"
            type="button"
            :disabled="generating !== null"
            title="Стилист соберёт образ в духе знака, дальше пэкшоты и публикация в очереди"
            @click="generate(s)"
          >
            {{ generating === s.key ? 'Собираю…' : s.is_season ? `Собрать образ для ${s.name_gen}` : 'Собрать образ' }}
          </button>
          <button
            class="btn small ghost"
            type="button"
            :aria-expanded="!!expanded[s.key]"
            :aria-controls="`more-${s.key}`"
            @click="toggle(s.key)"
          >
            {{ expanded[s.key] ? 'Свернуть' : 'Подробнее' }}
          </button>
        </div>

        <div v-if="expanded[s.key]" :id="`more-${s.key}`" class="more">
          <dl class="facts">
            <div><dt>Ткани</dt><dd>{{ s.words.materials }}</dd></div>
            <div><dt>Стиль</dt><dd>{{ s.words.style }}</dd></div>
            <div><dt>Избегаем в образе</dt><dd>{{ s.words.avoid }}</dd></div>
            <div><dt>По чему узнаётся знак</dt><dd>{{ s.hero_rule }}</dd></div>
          </dl>
          <div>
            <h3 class="cap muted">Сильные вещи по группам</h3>
            <ul class="groups">
              <li v-for="g in GROUPS" :key="g.key">
                <span>{{ g.label }}</span>
                <b class="num">{{ groupCell(s, g.key).strong }} / {{ groupCell(s, g.key).total }}</b>
              </li>
            </ul>
          </div>
          <p class="cap muted">
            Кандидатов в hero: {{ s.coverage.hero_candidates }} · магазинов среди сильных: {{ s.coverage.connectors }} ·
            {{ plural(s.posts_total, 'пост рубрики', 'поста рубрики', 'постов рубрики') }}
          </p>
          <ul v-if="s.coverage.notes?.length" class="notes">
            <li v-for="(n, i) in s.coverage.notes" :key="i">{{ n }}</li>
          </ul>
        </div>
      </li>
    </ul>

    <Section title="Посты рубрики" :meta="`последние ${POSTS_LIMIT}`">
      <template #actions>
        <RouterLink :to="zodiacQueueLink()" class="btn small ghost">Все посты рубрики</RouterLink>
      </template>
      <div v-if="!postsLoaded" class="row"><div class="spinner" /></div>
      <p v-else-if="postsFailed" class="row cap">
        <span class="muted">Список постов не загрузился.</span>
        <button class="btn small ghost" type="button" @click="loadPosts">Повторить</button>
      </p>
      <EmptyState
        v-else-if="!posts.length"
        text="Постов рубрики ещё не было."
        :hint="`Первый появится, когда ты соберёшь его кнопкой в карточке знака или придёт день смены знака: ${fmtDayShortWd(data.next.starts)}.`"
      />
      <ul v-else class="rposts">
        <li v-for="p in posts" :key="p.id" class="rpost">
          <span class="rpost__date">{{ postWhen(p) }}</span>
          <span v-if="signBadge(p)" class="badge rose">{{ signBadge(p) }}</span>
          <span class="badge" :class="postBadge(p).cls">{{ postBadge(p).label }}</span>
          <span class="cap muted">#{{ p.id }}</span>
          <RouterLink :to="zodiacQueueLink(p.status)" class="rpost__go">в очередь</RouterLink>
        </li>
      </ul>
      <template #explain>
        Работа с постом (текст, пэкшоты, картинка, публикация) только в очереди, как у образа дня. Здесь список,
        чтобы видеть ритм рубрики.
      </template>
    </Section>
  </template>
</template>

<style scoped>
.section-nav {
  margin-bottom: var(--s-5);
}
.state {
  max-width: 80ch;
  margin-bottom: var(--s-5);
  text-wrap: pretty;
}
.signs {
  list-style: none;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--s-4);
  margin-bottom: var(--s-6);
  transition: opacity var(--dur-1) var(--ease-out);
}
.signs.dim {
  opacity: 0.6;
}
.sign {
  display: grid;
  gap: var(--s-3);
  align-content: start;
  padding: var(--s-4);
  min-width: 0;
}
/* Сезонный знак: полная рамка в розе бренда и метка «сезон», не боковая полоса. */
.sign--season {
  border: 1.5px solid var(--accent-deep);
}
.sign__head {
  display: flex;
  align-items: center;
  gap: var(--s-3);
}
.sign__glyph {
  width: 44px;
  height: 44px;
  display: grid;
  place-items: center;
  border-radius: var(--r-md);
  background: var(--surface-sunk);
  color: var(--ink);
  font-family: 'Apple Symbols', 'Segoe UI Symbol', 'Noto Sans Symbols', var(--font-body);
  font-size: 26px;
  line-height: 1;
  flex: none;
}
.sign--season .sign__glyph {
  background: var(--accent-tint);
  color: var(--accent-deep);
}
.sign__name {
  display: grid;
  gap: 2px;
  min-width: 0;
  flex: 1;
}
.sign__name h2 {
  font-size: var(--t-h2);
}
.sign__dates {
  font-size: var(--t-cap);
  color: var(--muted);
}
.sign__arch {
  font-size: var(--t-sm);
  color: var(--ink);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  text-wrap: pretty;
}
.palette {
  display: grid;
  gap: 6px;
}
.swatches {
  list-style: none;
  padding: 0;
  display: flex;
  gap: 6px;
}
.swatches li {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  border: 1px solid rgba(39, 33, 40, 0.14);
  flex: none;
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
.cap {
  font-size: var(--t-cap);
}
.cover {
  display: flex;
  align-items: baseline;
  gap: var(--s-2);
  font-size: var(--t-sm);
  text-wrap: pretty;
}
.cover__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--muted);
  flex: none;
  transform: translateY(-1px);
}
.cover--ok .cover__dot {
  background: var(--ok);
}
.cover--thin .cover__dot {
  background: var(--warn);
}
.cover--none .cover__dot {
  background: var(--bad);
}
.cover-note {
  font-size: var(--t-cap);
  color: var(--warn);
  text-wrap: pretty;
}
.last {
  font-size: var(--t-cap);
  color: var(--ink);
  text-wrap: pretty;
}
.sign__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--s-2);
  align-items: center;
}
/* Главное действие тянется на ширину карточки: «Собрать образ для Скорпиона» в четыре колонки
   иначе ломается на два слова и прячет «Подробнее». */
.sign__go {
  flex: 1 1 auto;
  text-align: center;
}
.more {
  display: grid;
  gap: var(--s-3);
  padding-top: var(--s-3);
  border-top: 1px solid var(--line);
  animation: more-in var(--dur-1) var(--ease-out);
}
@keyframes more-in {
  from {
    opacity: 0;
  }
}
.facts {
  display: grid;
  gap: var(--s-2);
}
.facts div {
  display: grid;
  gap: 1px;
}
.facts dt {
  font-size: var(--t-cap);
  color: var(--muted);
}
.facts dd {
  margin: 0;
  font-size: var(--t-sm);
  text-wrap: pretty;
}
h3.cap {
  font-weight: 600;
  margin-bottom: var(--s-2);
}
.groups {
  list-style: none;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(88px, 1fr));
  gap: var(--s-2) var(--s-3);
}
.groups li {
  display: grid;
  gap: 1px;
  font-size: var(--t-cap);
  color: var(--muted);
}
.groups b {
  font-size: var(--t-sm);
  color: var(--ink);
}
.notes {
  margin: 0;
  padding-left: 1.1em;
  font-size: var(--t-cap);
  color: var(--muted);
}
/* Посты рубрики: плоский список, без карточек внутри карточки. */
.rposts {
  list-style: none;
  padding: 0;
  display: grid;
}
.rpost {
  display: flex;
  align-items: center;
  gap: var(--s-3);
  flex-wrap: wrap;
  padding: var(--s-2) 0;
  border-bottom: 1px solid var(--line);
  font-size: var(--t-sm);
}
.rpost:last-child {
  border-bottom: 0;
}
.rpost__date {
  font-weight: 600;
  min-width: 13ch;
}
.rpost__go {
  margin-left: auto;
}
/* Скелетон: 12 карточек той же высоты, чтобы сетка не прыгала после загрузки. */
.sk {
  gap: var(--s-3);
  min-height: 240px;
}
.sk__glyph {
  width: 44px;
  height: 44px;
  border-radius: var(--r-md);
  background: var(--surface-sunk);
}
.sk__line {
  height: 12px;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
}
.sk__line--w60 {
  width: 60%;
}
.sk__line--w40 {
  width: 40%;
}
.sk__line--w90 {
  width: 90%;
}
.sk__line--w70 {
  width: 70%;
}
.sk__glyph,
.sk__line {
  animation: pulse 1.4s var(--ease-out) infinite alternate;
}
@keyframes pulse {
  to {
    opacity: 0.55;
  }
}
@media (max-width: 1024px) {
  .signs {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 720px) {
  .signs {
    grid-template-columns: minmax(0, 1fr);
  }
  .rpost__date {
    min-width: 0;
  }
}
@media (prefers-reduced-motion: reduce) {
  .signs {
    transition: none;
  }
  .more,
  .sk__glyph,
  .sk__line {
    animation: none;
  }
}
</style>
