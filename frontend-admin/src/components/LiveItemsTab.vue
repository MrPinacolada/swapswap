<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'

import { liveItems, restoreItem, takedownItem } from '../api/moderation'
import { fmtDate } from '../lib/format'
import { toast } from '../stores/toast'
import type { LiveItemRow, TakedownReason } from '../types'

/**
 * D-103: снятие вещи, УЖЕ опубликованной в ленте.
 *
 * Рядами, а не карточками, как в очереди рядом. Там задача — РАЗГЛЯДЕТЬ фото и вынести первичный
 * вердикт, поэтому кадр главный. Здесь вещь обычно уже известна (пришла из жалобы), и работа
 * в том, чтобы её найти и оценить цену решения: нужен плотный список, а не сетка карточек.
 *
 * Форма раскрывается внутри ряда, а не модалкой. Модалок в кодбейсе нет вообще (подтверждения —
 * нативный confirm), но главное не это: дисклеймер обязан стоять ВПЛОТНУЮ к полю ввода.
 * Предупреждение, показанное один раз при открытии окна, на третьей вещи перестают читать;
 * предупреждение, лежащее вплотную к строке, где человек печатает, — нет.
 */

type Mode = 'live' | 'down'

const REASONS: { v: TakedownReason; l: string; hint: string }[] = [
  { v: 'prohibited_item', l: 'Запрещённая категория', hint: 'Правила §2' },
  { v: 'not_apparel', l: 'Не одежда и не аксессуар', hint: 'Правила §3' },
  { v: 'misleading', l: 'Описание не про эту вещь', hint: 'Правила §4.1' },
  { v: 'photo_third_party', l: 'Посторонний человек на фото', hint: 'Правила §4.2' },
  { v: 'points_fraud', l: 'Накрутка баллов', hint: 'Правила §4.4' },
  { v: 'spam_or_offplatform', l: 'Реклама или продажа вне SWAP', hint: 'Правила §4.5, §4.8' },
  { v: 'other', l: 'Другое', hint: 'обязательно объясни текстом' },
]

const TEXT_MIN = 10
const TEXT_MAX = 200

const mode = ref<Mode>('live')
const items = ref<LiveItemRow[]>([])
const loading = ref(true)
const query = ref('')
const busy = reactive<Record<number, boolean>>({})

// Открытая форма ровно одна: две снятые подряд вещи по недосмотру стоят дороже лишнего клика.
const openId = ref<number | null>(null)
const reason = ref<TakedownReason | ''>('')
const text = ref('')
// Вход в CRM общий (D-50), в базе все модераторы — один пользователь, поэтому подпись это
// единственный след автора. Живёт между вещами намеренно: за заход владелец разбирает пачку,
// и перенабирать её каждый раз он не станет — поле просто останется пустым.
const label = ref(localStorage.getItem('swap.moderatorLabel') ?? '')

const trimmed = computed(() => text.value.trim())
const tooShort = computed(() => trimmed.value.length > 0 && trimmed.value.length < TEXT_MIN)
const ready = computed(
  () => reason.value !== '' && trimmed.value.length >= TEXT_MIN && trimmed.value.length <= TEXT_MAX,
)

async function load(): Promise<void> {
  loading.value = true
  try {
    items.value = await liveItems({ q: query.value.trim(), takenDown: mode.value === 'down' })
  } catch (e) {
    toast.err(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

let searchTimer: ReturnType<typeof setTimeout> | undefined
watch(query, () => {
  // Дебаунс: без него список тянется на каждый набранный символ, а название печатают целиком.
  clearTimeout(searchTimer)
  searchTimer = setTimeout(load, 300)
})

function switchMode(next: Mode): void {
  if (mode.value === next) return
  mode.value = next
  close()
  void load()
}

function open(it: LiveItemRow): void {
  openId.value = it.id
  reason.value = ''
  text.value = ''
}

function close(): void {
  openId.value = null
  reason.value = ''
  text.value = ''
}

async function submit(it: LiveItemRow): Promise<void> {
  if (!ready.value || reason.value === '') return
  busy[it.id] = true
  try {
    const res = await takedownItem(it.id, {
      reason: reason.value,
      reason_text: trimmed.value,
      moderator_label: label.value.trim() || undefined,
    })
    localStorage.setItem('swap.moderatorLabel', label.value.trim())
    // Числа в подтверждении не украшение: это единственный способ заметить, что снял не ту вещь
    // («вернулось 7 баллов» по вещи, у которой сделок быть не должно).
    toast.ok(
      res.cancelled_deals > 0
        ? `Снято. Отменено сделок: ${res.cancelled_deals}, вернулось баллов: ${res.released_points}.`
        : 'Снято с ленты.',
    )
    close()
    items.value = items.value.filter((x) => x.id !== it.id)
  } catch (e) {
    toast.err(e)
  } finally {
    busy[it.id] = false
  }
}

async function restore(it: LiveItemRow): Promise<void> {
  if (!confirm(`Вернуть «${it.title}» в ленту? Сделки при этом не воскреснут.`)) return
  busy[it.id] = true
  try {
    await restoreItem(it.id)
    toast.ok('Вещь вернулась в ленту.')
    items.value = items.value.filter((x) => x.id !== it.id)
  } catch (e) {
    toast.err(e)
  } finally {
    busy[it.id] = false
  }
}
</script>

<template>
  <div class="bar">
    <div class="tabs">
      <button
        class="btn small"
        :class="mode === 'live' ? '' : 'ghost'"
        type="button"
        @click="switchMode('live')"
      >
        В ленте
      </button>
      <button
        class="btn small"
        :class="mode === 'down' ? '' : 'ghost'"
        type="button"
        @click="switchMode('down')"
      >
        Снятые
      </button>
    </div>
    <input
      v-model="query"
      class="search"
      type="search"
      placeholder="Номер вещи или слово из названия"
      aria-label="Поиск вещи"
    />
  </div>

  <div v-if="loading" class="row"><div class="spinner" /></div>
  <div v-else-if="!items.length" class="empty">
    {{
      query
        ? 'Ничего не нашлось — проверь номер или попробуй другое слово.'
        : mode === 'down'
          ? 'Снятых вещей нет.'
          : 'В ленте пусто.'
    }}
  </div>

  <ul v-else class="list">
    <li v-for="it in items" :key="it.id" class="card item">
      <div class="head">
        <img v-if="it.photos[0]" :src="it.photos[0]" class="thumb" alt="" />
        <div v-else class="thumb" />
        <div class="who">
          <strong class="title">{{ it.title }}</strong>
          <div class="meta muted">
            №{{ it.id }} · {{ it.category_name }} · {{ it.price_points ?? '—' }} баллов · в ленте с
            {{ it.activated_at ? fmtDate(it.activated_at) : '—' }}
          </div>
          <div class="marks">
            <!-- Последствия закодированы формой, а не только числом: пачку читают по цвету,
                 не вчитываясь в каждую строку. -->
            <span v-if="it.disputed" class="badge danger">Идёт спор — снять нельзя</span>
            <span v-else-if="it.giver_confirmed" class="badge danger">
              Хозяйка отметила передачу
            </span>
            <span v-else-if="it.live_deals" class="badge rose">
              Живых сделок: {{ it.live_deals }}
            </span>
            <span v-if="it.favorites" class="badge grey">В избранном: {{ it.favorites }}</span>
          </div>
        </div>
        <button
          v-if="mode === 'down'"
          class="btn small give"
          type="button"
          :disabled="busy[it.id]"
          @click="restore(it)"
        >
          Вернуть в ленту
        </button>
        <button
          v-else-if="openId !== it.id"
          class="btn small danger"
          type="button"
          :disabled="it.disputed || busy[it.id]"
          @click="open(it)"
        >
          Снять с ленты
        </button>
        <button v-else class="btn small ghost" type="button" @click="close">Отмена</button>
      </div>

      <form v-if="openId === it.id" class="form" @submit.prevent="submit(it)">
        <!-- Цена решения — первым делом и только когда она есть: баннер, висящий над каждой
             вещью, перестают замечать ровно тогда, когда он важен. -->
        <p v-if="it.giver_confirmed" class="cost">
          Хозяйка уже нажала «Я отдала» — возможно, вещь физически передана. Баллы за неё
          начислены не будут, а получательнице вернётся холд{{
            it.price_points ? ` ${it.price_points} баллов` : ''
          }}.
        </p>
        <p v-else-if="it.live_deals" class="cost">
          Оборвётся живых сделок: {{ it.live_deals }}. Баллы вернутся получательницам, рейтинг не
          пострадает ни у кого.
        </p>

        <div class="field">
          <label :for="`reason-${it.id}`">Категория нарушения</label>
          <select :id="`reason-${it.id}`" v-model="reason" required>
            <option value="" disabled>Выбери причину</option>
            <option v-for="r in REASONS" :key="r.v" :value="r.v">{{ r.l }} — {{ r.hint }}</option>
          </select>
        </div>

        <!-- Дисклеймер несворачиваемый и стоит вплотную к полю — требование legal-гейта.
             Спрятать его под «подробнее» значит сделать вид, что предупреждение есть. -->
        <div class="warn">
          <p><strong>Этот текст хозяйка прочитает дословно, и он останется в системе.</strong></p>
          <ul>
            <li>Не называй и не описывай других людей на фото — ни имён, ни примет.</li>
            <li>
              Не пиши как факт, что человек нарушил закон («украдено», «подделка») — сошлись на
              пункт правил.
            </li>
            <li>Пиши про вещь и про причину, не про человека.</li>
          </ul>
        </div>

        <div class="field">
          <label :for="`text-${it.id}`">Причина для хозяйки</label>
          <textarea
            :id="`text-${it.id}`"
            v-model="text"
            :maxlength="TEXT_MAX"
            required
            placeholder="Например: на фото косметика, а её по правилам площадки отдавать нельзя."
          />
          <span class="hint" :class="tooShort ? 'bad' : ''">
            {{ trimmed.length }} / {{ TEXT_MAX }}
            <template v-if="tooShort">
              — коротко. Нужно хотя бы {{ TEXT_MIN }} символов: односложный ответ читается как
              отписка.
            </template>
          </span>
        </div>

        <div class="field">
          <label :for="`label-${it.id}`">Кто снимает (необязательно)</label>
          <input
            :id="`label-${it.id}`"
            v-model="label"
            maxlength="40"
            placeholder="Например: Вася"
          />
          <span class="hint">Вход в CRM общий, поэтому подпись — единственный след автора.</span>
        </div>

        <div class="actions">
          <button class="btn danger" type="submit" :disabled="!ready || busy[it.id]">
            Снять с ленты
          </button>
          <button class="btn ghost" type="button" @click="close">Отмена</button>
        </div>
      </form>
    </li>
  </ul>
</template>

<style scoped>
.bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 18px;
  flex-wrap: wrap;
}
.tabs {
  display: flex;
  gap: 8px;
}
.search {
  flex: 1;
  min-width: 220px;
  max-width: 360px;
}
.list {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.item {
  padding: 14px 16px;
}
.head {
  display: flex;
  align-items: flex-start;
  gap: 14px;
}
.thumb {
  width: 56px;
  height: 56px;
  border-radius: var(--r-sm);
  object-fit: cover;
  background: var(--surface-sunk);
  flex: 0 0 auto;
}
.who {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.title {
  font-size: 15px;
}
.meta {
  font-size: 12px;
}
.marks {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.form {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
  max-width: 60ch;
}
.cost {
  background: var(--danger-tint);
  color: var(--ink);
  border-radius: var(--r-sm);
  padding: 10px 12px;
  margin-bottom: 16px;
  font-size: 13px;
  line-height: 1.5;
}
.warn {
  background: var(--surface-sunk);
  border-radius: var(--r-sm);
  padding: 12px 14px;
  margin-bottom: 16px;
  font-size: 13px;
  line-height: 1.5;
}
.warn p {
  margin-bottom: 6px;
}
.warn ul {
  margin: 0;
  padding-left: 18px;
  color: var(--muted);
}
.hint.bad {
  color: var(--danger);
}
.actions {
  display: flex;
  gap: 10px;
}
</style>
