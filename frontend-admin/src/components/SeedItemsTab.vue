<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { createItem, deleteItem, detectVision, listCategories, listMyItems } from '../api/seedSession'
import SeedThumb from './SeedThumb.vue'
import { toast } from '../stores/toast'
import type {
  SeedCategory,
  SeedItem,
  SeedItemCondition,
  SeedItemStatus,
  SeedSizeOption,
} from '../types'

// D-86: публикация вещей от имени посевного аккаунта. Идёт РОВНО тем же `POST /items`, что и с
// телефона — та же суточная квота, тот же ресайз с EXIF-strip, та же нейромодерация. Никаких
// привилегий по флагу `is_seed`: иначе теряется весь смысл схемы, где поведение обязано
// совпадать с приложением (BA-гейт).
//
// Тексты и порядок полей — ЗЕРКАЛО мобильной формы (mobile/src/screens/upload/UploadItemScreen.tsx
// + mobile/src/lib/itemText.ts). Это не косметика: модератор весь день переключается между
// телефоном и админкой, и разные слова для одного и того же — прямой источник ошибок в поле,
// которое двигает баллы. При правке формулировок в мобилке правится и здесь, в одном PR.

// B-05: ровно ЧЕТЫРЕ состояния (ItemCondition), с теми же критериями, что видит человек в
// приложении. Раньше здесь было три, а FAIR подписан «Удовлетворительное» — слова, которого в
// продукте нет нигде, и LIKE_NEW модератор выставить физически не мог.
const CONDITIONS = [
  { value: 'NEW', title: 'Новое', hint: 'Не надевали, с бирками или без' },
  { value: 'LIKE_NEW', title: 'Почти новое', hint: 'Надевали пару раз, без следов носки' },
  { value: 'GOOD', title: 'Хорошее', hint: 'Носили аккуратно, дефектов нет' },
  { value: 'FAIR', title: 'С историей', hint: 'Есть лёгкие следы: катышки, потёртости, выцветание' },
] as const satisfies readonly { value: SeedItemCondition; title: string; hint: string }[]

// Короткие подписи для таблицы — те же, что на карточках в приложении (строчная буква).
const CONDITION_SHORT: Record<SeedItemCondition, string> = {
  NEW: 'новое',
  LIKE_NEW: 'почти новое',
  GOOD: 'хорошее',
  FAIR: 'с историей',
}

// Статус вещи — это ответ на «почему её ещё нет в ленте». PENDING называется «Проверяем», как в
// приложении: «На проверке» там занято статусом NEEDS_REVIEW, и раньше два разных состояния
// звались в CRM и в мобилке одним словом крест-накрест.
const STATUS: Record<SeedItemStatus, { label: string; cls: string }> = {
  PENDING: { label: 'Проверяем', cls: 'grey' },
  NEEDS_REVIEW: { label: 'Ручная очередь', cls: 'rose' },
  ACTIVE: { label: 'В ленте', cls: 'green' },
  PENDING_ACCEPTANCE: { label: 'Хотят забрать', cls: 'rose' },
  RESERVED: { label: 'Забронирована', cls: 'rose' },
  HANDED_OVER: { label: 'Передана', cls: 'grey' },
  REJECTED: { label: 'Отклонена', cls: 'danger' },
  WITHDRAWN: { label: 'Снята', cls: 'grey' },
}
// Бэк ездит независимо от админки; незнакомый статус не должен ронять всю таблицу.
function statusOf(s: SeedItemStatus): { label: string; cls: string } {
  return STATUS[s] ?? { label: s, cls: 'grey' }
}

const MAX_PHOTOS = 5
const MAX_BYTES = 8 * 1024 * 1024
// D-83: детский слой — это ОДНА группа каталога, дробление отклонено. Ключ нужен и здесь, и в
// подсказке нейромодуля, поэтому лежит константой, а не строкой в трёх местах.
const KIDS = 'KIDS'

const items = ref<SeedItem[]>([])
const cats = ref<SeedCategory[]>([])
const groups = ref<{ key: string; name: string }[]>([])
const scales = ref<Record<string, SeedSizeOption[]>>({})
const loading = ref(true)
const busy = ref(false)
const shots = ref<{ file: File; url: string }[]>([])
const fileInput = ref<HTMLInputElement | null>(null)
const catQuery = ref('')

// D-83: РЕЖИМ формы, ровно как `useFeedMode` в приложении. Не фильтр и не галочка «это детское»:
// на телефоне мама «живёт» в детском слое, и переключатель меняет и каталог, и тексты. Здесь то
// же самое — иначе детские категории тонут среди полусотни взрослых, а памятка «что можно
// отдавать» врёт (в детском слое едут ещё игрушки и книги).
const kids = ref(false)

// D-67: подсказка нейромодуля по первому фото. Три состояния, потому что «идёт распознавание» и
// «не распозналось» человек должен различать: молчащий спиннер читается как зависшая форма.
const detecting = ref(false)
const hint = ref<string | null>(null)
// Нейромодуль увидел детскую вещь, а форма стоит во взрослом слое. САМИ НЕ ПЕРЕКЛЮЧАЕМ: это
// догадка по фото, а режим меняет и каталог, и памятку — молча увести человека в другой слой
// хуже, чем спросить. Предлагаем одним нажатием.
const suggestKids = ref(false)
// Название подставляем ТОЛЬКО в пустое поле, которого человек не касался (fill-only-if-empty,
// как в мобильной форме). Иначе поздний ответ затрёт то, что модератор уже вписал руками.
const titleTouched = ref(false)
// Номер попытки: ответ на позапрошлое фото не должен перебивать текущее состояние формы.
let detectSeq = 0
let detectTimer: number | undefined

const form = ref({
  category_id: 0,
  title: '',
  condition: null as SeedItemCondition | null,
  condition_note: '',
  size: null as string | null,
  description: '',
})

// У посевного аккаунта вещей копятся сотни, а нужны почти всегда последние. Полный список
// в один скролл — это пятнадцать тысяч пикселей и «где та, что я только что залил».
const PAGE = 30
const showAll = ref(false)
const shown = computed(() => (showAll.value ? items.value : items.value.slice(0, PAGE)))

const groupName = computed(() => Object.fromEntries(groups.value.map((g) => [g.key, g.name])))
const catName = computed(() => Object.fromEntries(cats.value.map((c) => [c.id, c.name])))

// Порядок ровно тот, что прислал сервер: группы в порядке `catalog.groups`, атомики внутри —
// по `sort_order`. Пересортировка по алфавиту (как было раньше) ставит списки CRM и приложения
// в разном порядке, и модератор ищет «Джинсы» не там, где привык.
// Детский режим ЗАПИРАЕТ каталог на группе KIDS — так же ведёт себя пикер приложения с
// `rootGroup='KIDS'`. Взрослый режим показывает ВСЁ, включая детское: на телефоне он тоже
// ничего не прячет, и «переключил обратно — половина каталога пропала» было бы сюрпризом.
const visibleCats = computed(() =>
  kids.value ? cats.value.filter((c) => c.group_key === KIDS) : cats.value,
)

const grouped = computed(() =>
  groups.value
    .map((g) => ({ ...g, list: visibleCats.value.filter((c) => c.group_key === g.key) }))
    .filter((g) => g.list.length > 0),
)
const norm = (s: string): string => s.trim().toLowerCase()
// Поиск шорткатит на плоский результат по всему каталогу — как в мобильном пикере. 45 позиций
// в выпадающем списке без поиска и есть та причина, по которой в приложении ушли от чипов.
const found = computed<SeedCategory[] | null>(() => {
  const q = norm(catQuery.value)
  if (!q) return null
  return visibleCats.value.filter(
    (c) => norm(c.name).includes(q) || norm(groupName.value[c.group_key] ?? '').includes(q),
  )
})

// Смена режима не должна оставить выбранной категорию, которой в новом каталоге нет: иначе в
// детском режиме тихо публикуются «Джинсы» из взрослого списка. Поиск тоже сбрасываем — он
// набран под прошлый слой.
watch(kids, () => {
  catQuery.value = ''
  suggestKids.value = false // предложение принято или отвергнуто — в обоих случаях оно отжило
  if (!visibleCats.value.some((c) => c.id === form.value.category_id)) form.value.category_id = 0
})

// D-52: размер опционален и живёт на КАТЕГОРИИ. Нет шкалы — шага размера просто нет на экране.
const sizeScale = computed(
  () => cats.value.find((c) => c.id === form.value.category_id)?.size_scale ?? null,
)
const sizeOptions = computed<SeedSizeOption[]>(() =>
  sizeScale.value ? (scales.value[sizeScale.value] ?? []) : [],
)
// Шкала меняется вместе с категорией: код чужой шкалы — это 422 на ровном месте.
watch(() => form.value.category_id, () => (form.value.size = null))

const canSubmit = computed(
  () =>
    shots.value.length > 0 &&
    form.value.category_id > 0 &&
    form.value.title.trim().length >= 1 &&
    form.value.condition != null,
)

/** Зеркало `sizeBadge` из mobile/src/lib/itemText.ts — код самоописателен, каталог не нужен. */
function sizeBadge(code: string): string {
  const num = code.split('_').pop() ?? code
  return code.startsWith('KIDS_H_') ? `${num} см` : `р. ${num}`
}

async function load(): Promise<void> {
  loading.value = true
  try {
    const [catalog, i] = await Promise.all([listCategories(), listMyItems()])
    cats.value = catalog.categories
    groups.value = catalog.groups
    scales.value = catalog.size_scales
    items.value = i
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

function dropShots(): void {
  for (const s of shots.value) URL.revokeObjectURL(s.url)
  shots.value = []
}
onBeforeUnmount(() => {
  dropShots()
  // Таймер потолка переживает уход со страницы и дёрнет ref размонтированного компонента.
  window.clearTimeout(detectTimer)
})

/** D-67: одно распознавание по ПЕРВОМУ фото свежей формы — как в мобильной загрузке.
 *
 *  Best-effort целиком: любая ошибка глотается, и человек просто заполняет руками. Название
 *  подставляем только в пустое нетронутое поле, группу — в поиск категории, потому что открыть
 *  `<select>` на нужной группе из кода нельзя, а фильтр по имени группы здесь уже работает.
 *
 *  Потолок в 6 секунд обязателен: без него медленный ответ оставляет надпись «распознаём» на
 *  экране навсегда, и форма читается как зависшая. */
function runDetect(photo: File): void {
  const seq = ++detectSeq
  detecting.value = true
  hint.value = null
  suggestKids.value = false
  window.clearTimeout(detectTimer)
  detectTimer = window.setTimeout(() => {
    if (detectSeq === seq) detecting.value = false
  }, 6000)

  detectVision(photo)
    .then((res) => {
      if (detectSeq !== seq) return // ответ на прошлое фото — состояние формы уже другое
      if (res.title && !titleTouched.value && form.value.title.trim() === '') {
        form.value.title = res.title
      }
      if (res.group_key === KIDS && !kids.value) {
        // Противоречие «подсказка про детское при переключателе на взрослом» разрешаем кнопкой,
        // а не молчанием: каталог сузится, памятка станет верной, и всё это по одному нажатию.
        suggestKids.value = true
        hint.value = 'Похоже на детскую вещь.'
      } else if (res.group_key) {
        const name = groupName.value[res.group_key]
        // В детском режиме каталог и так заперт на KIDS — подсказка группой там лишний шум.
        if (name && !kids.value && form.value.category_id === 0) catQuery.value = name
        if (name) hint.value = `Похоже на «${name}» — проверь категорию`
      }
      if (!res.title && !res.group_key) hint.value = 'Не удалось распознать — заполни руками'
    })
    .catch(() => {
      hint.value = null // 429 на суточной квоте или сеть: молча, это лишь подсказка
    })
    .finally(() => {
      if (detectSeq === seq) detecting.value = false
    })
}

function onFiles(e: Event): void {
  const input = e.target as HTMLInputElement
  const picked = Array.from(input.files ?? [])
  const wasEmpty = shots.value.length === 0
  // Повторный выбор ДОПОЛНЯЕТ подборку, а не затирает её: партию с расхламления снимают
  // заходами, и «выбрал ещё два — потерял первые три» здесь стоило бы целой пересъёмки.
  const heavy = picked.filter((f) => f.size > MAX_BYTES).length
  const room = MAX_PHOTOS - shots.value.length
  const fit = picked.filter((f) => f.size <= MAX_BYTES).slice(0, room)
  const dropped = picked.length - heavy - fit.length

  shots.value = [...shots.value, ...fit.map((f) => ({ file: f, url: URL.createObjectURL(f) }))]
  // Сбрасываем инпут, иначе повторный выбор ТОГО ЖЕ файла не вызовет change.
  input.value = ''

  // Распознаём только на ПЕРВОМ фото пустой формы. Каждый вызов — платный запрос к vision и
  // единица суточной квоты; добор второго и третьего кадра к той же вещи ничего нового о ней
  // не скажет.
  if (wasEmpty && fit.length) runDetect(fit[0])

  if (heavy) toast.err(new Error('Каждое фото — до 8 МБ, крупные пропущены.'))
  else if (dropped) toast.err(new Error(`Можно прикрепить до ${MAX_PHOTOS} фото — лишние убраны.`))
}

function removeShot(i: number): void {
  const [gone] = shots.value.splice(i, 1)
  if (gone) URL.revokeObjectURL(gone.url)
}

async function submit(): Promise<void> {
  if (form.value.condition == null) return
  busy.value = true
  try {
    const created = await createItem({
      photos: shots.value.map((s) => s.file),
      category_id: form.value.category_id,
      title: form.value.title.trim(),
      declared_condition: form.value.condition,
      condition_note: form.value.condition_note.trim() || undefined,
      size: form.value.size ?? undefined,
      description: form.value.description.trim() || undefined,
    })
    items.value = [created, ...items.value]
    dropShots()
    // Форма снова свежая: следующее первое фото обязано снова уйти на распознавание, а подсказка
    // от прошлой вещи не должна висеть над новой.
    detectSeq += 1
    detecting.value = false
    hint.value = null
    suggestKids.value = false
    titleTouched.value = false
    // Категорию и состояние ОСТАВЛЯЕМ — партию заливают однотипную. Размер и заметка у каждой
    // вещи свои, их держать нельзя: уедут на следующую вещь молча.
    form.value = { ...form.value, title: '', condition_note: '', size: null, description: '' }
    toast.ok('Отправлено на проверку — появится в ленте после вердикта')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}

async function remove(it: SeedItem): Promise<void> {
  if (!confirm(`Снять «${it.title}» с публикации? Действие необратимо.`)) return
  busy.value = true
  try {
    await deleteItem(it.id)
    items.value = items.value.filter((x) => x.id !== it.id)
    toast.ok('Вещь снята')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="card">
    <div class="head">
      <h2>Загрузить вещь</h2>
      <!-- D-83: слой выбирается ДО съёмки, как режим ленты в приложении. Переключатель, а не
           галочка «детское» у категории: он меняет и каталог, и памятку. -->
      <div class="layer" role="group" aria-label="Слой каталога">
        <button type="button" class="chip" :class="{ on: !kids }" @click="kids = false">
          Взрослое
        </button>
        <button type="button" class="chip" :class="{ on: kids }" @click="kids = true">
          Детское
        </button>
      </div>
    </div>

    <!-- Памятка из мобильной формы. Она прямой драйвер отказов PHOTO_UNCLEAR: партия, снятая
         кучей на тёмном фоне, сжигает суточную квоту в 30 загрузок на пересдачах. -->
    <div class="memo">
      <!-- Текст РАЗНЫЙ по слоям (D-83): в детском едут ещё игрушки и книги, и «постиранные»
           про них не работает. Раньше здесь стоял детский вариант всегда — то есть во взрослом
           слое памятка звала нести игрушки. -->
      <p>
        <b>Что можно отдавать.</b>
        {{
          kids
            ? 'Чистую одежду, целые игрушки и книги в хорошем состоянии.'
            : 'Чистые, постиранные вещи в хорошем состоянии.'
        }}
      </p>
      <p>
        <b>Фото.</b> Только один предмет в кадре · вещь целиком · простой светлый фон · хороший
        свет
      </p>
    </div>

    <div class="field">
      <label for="it-photos">Фото</label>
      <input
        id="it-photos"
        ref="fileInput"
        type="file"
        accept="image/*"
        multiple
        :disabled="busy || shots.length >= MAX_PHOTOS"
        @change="onFiles"
      />
      <span class="hint">
        До {{ MAX_PHOTOS }} фото, каждое до 8 МБ. Первое станет обложкой. Проверку проходит каждая
        вещь — как с телефона.
      </span>
      <!-- D-67: состояние подсказки. Показываем и «не удалось» тоже: молчание неотличимо от
           зависшей формы, а модератор ждёт подстановки и не начинает печатать сам. -->
      <p v-if="detecting" class="detect detect--busy">
        Смотрим фото — подставим название и категорию…
      </p>
      <p v-else-if="hint" class="detect">
        {{ hint }}
        <button v-if="suggestKids" type="button" class="link" @click="kids = true">
          Переключить на детское
        </button>
      </p>
      <div v-if="shots.length" class="shots">
        <div v-for="(s, i) in shots" :key="s.url" class="shot">
          <img :src="s.url" alt="" />
          <button type="button" aria-label="Удалить фото" :disabled="busy" @click="removeShot(i)">
            ×
          </button>
          <span v-if="i === 0" class="shot__cover">обложка</span>
        </div>
      </div>
    </div>

    <div class="field">
      <label for="it-title">Название</label>
      <input
        id="it-title"
        v-model="form.title"
        maxlength="60"
        :placeholder="kids ? 'Например: комбинезон Reima, 92 см' : 'Например: джинсы Zara, тёмно-синие'"
        @input="titleTouched = true"
      />
    </div>

    <fieldset class="field conds">
      <legend>Состояние</legend>
      <label v-for="c in CONDITIONS" :key="c.value" class="cond" :class="{ on: form.condition === c.value }">
        <input v-model="form.condition" type="radio" :value="c.value" name="cond" />
        <span class="cond__text">
          <span class="cond__title">{{ c.title }}</span>
          <span class="cond__hint">{{ c.hint }}</span>
        </span>
      </label>
      <span class="hint">Заявленное. Нейромодерация проверит по фото и она же двигает баллы.</span>
    </fieldset>

    <div class="field">
      <label for="it-note">Заметка о состоянии</label>
      <input
        id="it-note"
        v-model="form.condition_note"
        maxlength="80"
        placeholder="Добавить заметку о состоянии"
      />
      <span class="hint">По желанию. Видна на карточке в ленте.</span>
    </div>

    <div class="field">
      <label for="it-cat">Категория</label>
      <input
        id="it-cat-q"
        v-model="catQuery"
        class="cat-search"
        type="search"
        placeholder="Найди: джинсы, платье…"
        aria-label="Поиск категории"
      />
      <select id="it-cat" v-model.number="form.category_id" size="1">
        <option :value="0" disabled>Выберите</option>
        <template v-if="found">
          <option v-for="c in found" :key="c.id" :value="c.id">
            {{ c.name }} · {{ groupName[c.group_key] ?? c.group_key }}
          </option>
          <option v-if="!found.length" :value="0" disabled>Ничего не нашлось</option>
        </template>
        <optgroup v-for="g in grouped" v-else :key="g.key" :label="g.name">
          <option v-for="c in g.list" :key="c.id" :value="c.id">{{ c.name }}</option>
        </optgroup>
      </select>
    </div>

    <!-- D-52: шаг появляется, только если у выбранной категории есть размерная ось. -->
    <div v-if="sizeScale" class="field">
      <span class="label">Размер</span>
      <div class="sizes">
        <button
          type="button"
          class="chip"
          :class="{ on: form.size == null }"
          @click="form.size = null"
        >
          Не важно
        </button>
        <button
          v-for="o in sizeOptions"
          :key="o.code"
          type="button"
          class="chip"
          :class="{ on: form.size === o.code }"
          @click="form.size = form.size === o.code ? null : o.code"
        >
          {{ o.label }}
        </button>
      </div>
      <span class="hint">
        Если знаешь размер вещи — так она быстрее найдёт своего человека.
      </span>
    </div>

    <div class="field">
      <label for="it-desc">Описание</label>
      <input id="it-desc" v-model="form.description" maxlength="300" placeholder="Не обязательно" />
      <!-- Честная подпись, а не украшение: в ленте и на карточке описание не рендерится нигде,
           но текстовую модерацию проходит наравне с названием и может утопить вещь в отказ. -->
      <span class="hint">В приложении не показывается — читает только модерация.</span>
    </div>

    <p class="lead">
      Категорию и баллы посчитает нейромодерация по фото — она же перепроверит состояние. Обычно
      меньше минуты.
    </p>
    <button class="btn" type="button" :disabled="busy || !canSubmit" @click="submit">
      Отправить на проверку
    </button>
  </section>

  <section class="card">
    <h2>Вещи аккаунта</h2>
    <div v-if="loading" class="row"><div class="spinner" /></div>
    <p v-else-if="!items.length" class="muted">Пока ничего не загружено.</p>
    <div v-else class="scroll">
      <table class="table">
        <thead>
          <tr>
            <th />
            <th>Вещь</th>
            <th>Статус</th>
            <th class="num">Баллы</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="it in shown" :key="it.id">
            <td>
              <SeedThumb :src="it.photos[0] ?? null" />
            </td>
            <td>
              <div class="name">{{ it.title }}</div>
              <!-- Что именно уехало на модерацию: без этих трёх полей модератор не может
                   проверить свою же отправку, а состояние и категория двигают баллы. -->
              <div class="muted small">
                {{ catName[it.category_id] ?? '—' }}
                <template v-if="it.condition"> · {{ CONDITION_SHORT[it.condition] }}</template>
                <template v-if="it.size"> · {{ sizeBadge(it.size) }}</template>
              </div>
              <div v-if="it.rejected_reason" class="muted small">{{ it.rejected_reason }}</div>
            </td>
            <td>
              <span class="badge" :class="statusOf(it.status).cls">
                {{ statusOf(it.status).label }}
              </span>
            </td>
            <td class="num">{{ it.price_points ?? '—' }}</td>
            <td>
              <button class="btn small ghost" type="button" :disabled="busy" @click="remove(it)">
                Снять
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <button
      v-if="!showAll && items.length > PAGE"
      class="btn small ghost more"
      type="button"
      @click="showAll = true"
    >
      Показать все ({{ items.length }})
    </button>
  </section>
</template>

<style scoped>
h2 {
  margin: 0 0 14px;
  font-size: 16px;
}
.name {
  font-weight: 600;
}
.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.more {
  margin-top: 12px;
}
.lead {
  margin: 0 0 14px;
  font-size: 13px;
  color: var(--muted);
}

.memo {
  background: var(--surface-sunk);
  border-radius: var(--r-md);
  padding: 12px 14px;
  margin-bottom: 18px;
  font-size: 13px;
  line-height: 1.5;
}
.memo p {
  margin: 0;
}
.memo p + p {
  margin-top: 6px;
}

/* — Фото — */
.shots {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 12px;
}
.shot {
  position: relative;
  width: 88px;
  height: 88px;
  border-radius: var(--r-md);
  overflow: hidden;
  background: var(--surface-sunk);
}
.shot img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.shot button {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 22px;
  height: 22px;
  border: none;
  border-radius: var(--r-pill);
  background: rgba(39, 33, 40, 0.72);
  color: #fff;
  font-size: 15px;
  line-height: 1;
}
.shot__cover {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 2px 6px;
  background: rgba(39, 33, 40, 0.66);
  color: #fff;
  font-size: 10px;
  text-align: center;
}

/* — Состояние: строки-радио, критерий всегда на виду (как в приложении) — */
.conds {
  border: none;
  padding: 0;
  margin-bottom: 18px;
}
.conds legend {
  padding: 0;
  margin-bottom: 8px;
  font-weight: 600;
  font-size: 13px;
}
.cond {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 9px 12px;
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  cursor: pointer;
}
.cond.on {
  border-color: var(--primary);
  background: var(--surface-sunk);
}
/* Глобальное `input { width: 100% }` в base.css достаётся и радиокнопке: без сброса кружок
   растягивался на всю строку и выталкивал текст к правому краю. */
.cond input[type='radio'] {
  width: auto;
  flex: none;
  margin-top: 3px;
  padding: 0;
  border: none;
  background: none;
  accent-color: var(--primary);
}
.cond__text {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.cond__title {
  font-weight: 600;
  font-size: 14px;
}
.cond__hint {
  /* Вес сбрасываем явно: `.field > label` в base.css задаёт 600, и критерий наследовал его,
     споря с заголовком строки за внимание. */
  font-weight: 400;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.4;
}

/* — Категория и размер — */
.cat-search {
  margin-bottom: 8px;
}
.label {
  display: block;
  margin-bottom: 6px;
  font-weight: 600;
  font-size: 13px;
}
.sizes {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
/* Заголовок и переключатель слоя в одну строку: слой выбирают ОДИН раз на партию, и место
   рядом с заголовком читается как «режим экрана», а не как ещё одно поле формы. */
.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.head h2 {
  margin: 0;
}
.layer {
  display: flex;
  gap: 6px;
}

/* Подсказка нейромодуля. Живёт под полем фото, а не под названием: она объясняет, почему поля
   вот-вот заполнятся сами, и должна попасться на глаза ДО того, как модератор начнёт печатать. */
.detect {
  margin: 8px 0 0;
  font-size: 13px;
  line-height: 1.4;
  color: var(--muted);
}
.detect--busy {
  color: var(--primary);
}
/* Действие внутри подсказки: кнопка, а не ссылка — никуда не ведёт, меняет состояние формы.
   Подчёркивание оставляем, иначе в строке текста она читается как обычные слова. */
.detect .link {
  border: 0;
  padding: 0;
  background: none;
  font: inherit;
  color: var(--primary);
  text-decoration: underline;
  cursor: pointer;
}
.detect .link:hover {
  color: var(--primary-deep, var(--primary));
}

.chip {
  padding: 6px 12px;
  border: 1px solid var(--line);
  border-radius: var(--r-pill);
  background: var(--surface);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
}
.chip.on {
  border-color: var(--primary);
  background: var(--primary);
  color: #fff;
}

/* Таблица шире карточки — скроллится она, а не страница.
   Собственные рамка и скругление у `.table` совпадают с карточкой один в один, и вложенная
   таблица давала двойной контур: две линии в 1px друг от друга и дуга в дуге по углам.
   Заодно пускаем таблицу в полный вынос, чтобы первая колонка встала на одну вертикаль с h2. */
.scroll {
  overflow-x: auto;
  margin-inline: -20px;
}
.scroll .table {
  border: none;
  border-radius: 0;
  background: transparent;
}
.scroll .table th:first-child,
.scroll .table td:first-child {
  padding-left: 20px;
}
.scroll .table th:last-child,
.scroll .table td:last-child {
  padding-right: 20px;
}
</style>
