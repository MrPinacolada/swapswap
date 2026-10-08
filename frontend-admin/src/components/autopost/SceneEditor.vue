<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import {
  resetPostLayout,
  setPostLayout,
  type AutopostLayoutItem,
  type AutopostLookMember,
  type AutopostPost,
  type AutopostScene,
} from '../../api/autopost'
import { ApiError } from '../../api/client'
import {
  LAYOUT_BOUNDS,
  ZERO_DELTA,
  clampDelta,
  deltaIsSet,
  isVersionConflict,
  packshotErrorText,
  placeWithDelta,
  sceneEditable,
  type SceneDelta,
} from '../../lib/autopost'
import { toast } from '../../stores/toast'

/**
 * Редактор раскладки холста (§14.3, «Разложить»). Полотно — холст шаблона в его пропорциях
 * поверх приглушённого креатива; вещи — те же PNG с альфой в тех же долях, что рисует сервер:
 * поза `auto` из API плюс дельты, формула в формулу как `scene.apply_deltas` (`placeWithDelta`).
 *
 * Жесты (pointer events, без библиотек): перетаскивание — сдвиг; угол или колесо — масштаб;
 * верхняя ручка — поворот; клик — на передний план. С клавиатуры: стрелки — сдвиг (Shift —
 * крупнее), «+»/«−» — масштаб, «[»/«]» — поворот, Enter — наверх. Ничего не уходит на сервер,
 * пока не нажали «Сохранить и перерисовать»: сервер перерисовывает креатив синхронно и отдаёт
 * пост с новым превью.
 *
 * Несохранённые правки наружу — `update:dirty`: карточка закрывает «Опубликовать» и всё, что
 * размонтировало бы редактор (пэкшот заново, другой креатив). Если пост всё же изменился под
 * редактором (другая вкладка, перезагрузка после 409), полотно замораживается на последней
 * пригодной базе и висит плашка — правки не выбрасываются молча.
 */
const props = defineProps<{ post: AutopostPost; busy: boolean }>()
const emit = defineEmits<{ update: [post: AutopostPost]; close: []; 'update:dirty': [dirty: boolean] }>()

// ── База полотна: холст, вещи с позой и подложка-креатив ──────────────────────────────────────

function membersOf(post: AutopostPost): AutopostLookMember[] {
  return (post.look?.members ?? []).filter((m) => m.auto && m.packshot_url)
}

// Карточка монтирует редактор только при `sceneEditable` — холст у поста есть.
const scene = ref<AutopostScene>(props.post.scene!)
const members = ref<AutopostLookMember[]>(membersOf(props.post))
/** §15: при своей картинке `image_url` не собранный креатив, а она; холст под ней не совпадает
 *  с шаблоном, поэтому подложки нет (пустая сцена). Достижимо только с незакрытыми правками. */
const backdropOf = (post: AutopostPost): string | null => (post.image_custom ? null : post.image_url)
const backdrop = ref<string | null>(backdropOf(props.post))
/** Пост «уехал» (пэкшот вещи заново, креатив без холста, снят с модерации): база заморожена,
 *  сохранить нельзя, пока пост снова не готов к раскладке. */
const stale = computed(() => !sceneEditable(props.post))

// ── Состояние раскладки: дельты по вещи, начало отсчёта — то, что сохранено на посте ───────────

function fromPost(post: AutopostPost): Map<number, SceneDelta> {
  const map = new Map<number, SceneDelta>()
  for (const it of post.layout?.items ?? []) {
    map.set(it.product_id, clampDelta({ dx: it.dx, dy: it.dy, scale: it.scale, deg: it.deg, z: it.z }))
  }
  return map
}

const deltas = ref<Map<number, SceneDelta>>(fromPost(props.post))
const saved = ref<string>(serialize(deltas.value))
const selected = ref<number | null>(null)
const saving = ref<'save' | 'reset' | null>(null)
const error = ref<string | null>(null)

function serialize(map: Map<number, SceneDelta>): string {
  return JSON.stringify(
    [...map.entries()]
      .filter(([, d]) => deltaIsSet(d))
      .sort(([a], [b]) => a - b)
      .map(([id, d]) => [id, d.dx.toFixed(4), d.dy.toFixed(4), d.scale.toFixed(4), d.deg.toFixed(2), d.z]),
  )
}

const dirty = computed(() => serialize(deltas.value) !== saved.value)
const locked = computed(() => props.busy || saving.value !== null)
watch(dirty, (v) => emit('update:dirty', v), { immediate: true })

// Пришла новая версия поста (сохранили, сбросили, перезагрузили): база — из пригодной версии
// (непригодная замораживает прежнюю, см. `stale`); дельты — только если правок нет.
watch(
  () => props.post,
  (post) => {
    if (sceneEditable(post)) {
      scene.value = post.scene!
      members.value = membersOf(post)
      backdrop.value = backdropOf(post)
    }
    if (!dirty.value) {
      deltas.value = fromPost(post)
      saved.value = serialize(deltas.value)
    }
  },
)

function deltaOf(id: number): SceneDelta {
  return deltas.value.get(id) ?? ZERO_DELTA
}

function setDelta(id: number, patch: Partial<SceneDelta>): void {
  const next = new Map(deltas.value)
  next.set(id, clampDelta({ ...deltaOf(id), ...patch }))
  deltas.value = next
  error.value = null
}

/** Позы всех вещей (в пикселях холста) — для отрисовки и для порядка слоёв. */
const placed = computed(() =>
  members.value.map((m) => ({
    member: m,
    p: placeWithDelta(m.auto!, deltaOf(m.product_id), scene.value.w, scene.value.h),
  })),
)

function pct(v: number, of: number): string {
  return `${(v / of) * 100}%`
}

function itemStyle(p: { x: number; y: number; w: number; h: number; deg: number; z: number }): Record<string, string> {
  return {
    left: pct(p.x, scene.value.w),
    top: pct(p.y, scene.value.h),
    width: pct(p.w, scene.value.w),
    height: pct(p.h, scene.value.h),
    transform: `rotate(${p.deg}deg)`,
    zIndex: String(p.z + 1),
  }
}

const sceneStyle = computed(() => ({
  left: pct(scene.value.x, scene.value.canvas_w),
  top: pct(scene.value.y, scene.value.canvas_h),
  width: pct(scene.value.w, scene.value.canvas_w),
  height: pct(scene.value.h, scene.value.canvas_h),
}))

// ── Слой: клик выносит наверх; счётчик не растёт без границы ──────────────────────────────────

function raise(id: number): void {
  const zs = [...deltas.value.values()].map((d) => d.z).filter((z): z is number => z != null)
  let z = zs.length ? Math.max(...zs) + 1 : 0
  if (z > LAYOUT_BOUNDS.zMax) {
    // Перенумеровать по порядку: вынесенные вещи сохраняют взаимный порядок, счётчик сжимается.
    const order = [...deltas.value.entries()]
      .filter(([, d]) => d.z != null)
      .sort(([, a], [, b]) => (a.z ?? 0) - (b.z ?? 0))
    const next = new Map(deltas.value)
    order.forEach(([pid, d], i) => next.set(pid, { ...d, z: i }))
    deltas.value = next
    z = order.length
  }
  setDelta(id, { z })
}

// ── Жесты ────────────────────────────────────────────────────────────────────────────────────

type Mode = 'move' | 'scale' | 'rotate'
interface Gesture {
  id: number
  mode: Mode
  pointerId: number
  startX: number
  startY: number
  start: SceneDelta
  /** Центр вещи в координатах окна (поворот центр не двигает). */
  cx: number
  cy: number
  d0: number
  a0: number
  moved: boolean
}

const sceneEl = ref<HTMLElement | null>(null)
const gesture = ref<Gesture | null>(null)

function centerOf(target: EventTarget | null): { cx: number; cy: number } {
  const el = (target as HTMLElement | null)?.closest<HTMLElement>('.item')
  const r = el?.getBoundingClientRect()
  return r ? { cx: r.left + r.width / 2, cy: r.top + r.height / 2 } : { cx: 0, cy: 0 }
}

function begin(e: PointerEvent, id: number, mode: Mode): void {
  if (locked.value || e.button !== 0) return
  e.preventDefault()
  e.stopPropagation()
  selected.value = id
  const { cx, cy } = centerOf(e.target)
  gesture.value = {
    id,
    mode,
    pointerId: e.pointerId,
    startX: e.clientX,
    startY: e.clientY,
    start: deltaOf(id),
    cx,
    cy,
    d0: Math.max(1, Math.hypot(e.clientX - cx, e.clientY - cy)),
    a0: (Math.atan2(e.clientY - cy, e.clientX - cx) * 180) / Math.PI,
    moved: false,
  }
  sceneEl.value?.setPointerCapture(e.pointerId)
}

function move(e: PointerEvent): void {
  const g = gesture.value
  if (!g || e.pointerId !== g.pointerId) return
  const rect = sceneEl.value?.getBoundingClientRect()
  if (!rect || rect.width === 0 || rect.height === 0) return
  const dxPx = e.clientX - g.startX
  const dyPx = e.clientY - g.startY
  if (!g.moved && Math.hypot(dxPx, dyPx) < 3) return
  g.moved = true
  if (g.mode === 'move') {
    setDelta(g.id, { dx: g.start.dx + dxPx / rect.width, dy: g.start.dy + dyPx / rect.height })
  } else if (g.mode === 'scale') {
    const d1 = Math.hypot(e.clientX - g.cx, e.clientY - g.cy)
    setDelta(g.id, { scale: g.start.scale * (d1 / g.d0) })
  } else {
    const a1 = (Math.atan2(e.clientY - g.cy, e.clientX - g.cx) * 180) / Math.PI
    let deg = g.start.deg + (a1 - g.a0)
    while (deg > 180) deg -= 360
    while (deg < -180) deg += 360
    setDelta(g.id, { deg })
  }
}

function end(e: PointerEvent): void {
  const g = gesture.value
  if (!g || e.pointerId !== g.pointerId) return
  gesture.value = null
  sceneEl.value?.releasePointerCapture(e.pointerId)
  if (!g.moved && g.mode === 'move') raise(g.id) // клик без движения — на передний план
}

function wheel(e: WheelEvent, id: number): void {
  if (locked.value) return
  e.preventDefault()
  selected.value = id
  const k = e.deltaY < 0 ? 1.05 : 1 / 1.05
  setDelta(id, { scale: deltaOf(id).scale * k })
}

function keys(e: KeyboardEvent, id: number): void {
  if (locked.value) return
  const step = e.shiftKey ? 0.05 : 0.01
  const d = deltaOf(id)
  const map: Record<string, () => void> = {
    ArrowLeft: () => setDelta(id, { dx: d.dx - step }),
    ArrowRight: () => setDelta(id, { dx: d.dx + step }),
    ArrowUp: () => setDelta(id, { dy: d.dy - step }),
    ArrowDown: () => setDelta(id, { dy: d.dy + step }),
    '+': () => setDelta(id, { scale: d.scale * 1.05 }),
    '=': () => setDelta(id, { scale: d.scale * 1.05 }),
    '-': () => setDelta(id, { scale: d.scale / 1.05 }),
    '[': () => setDelta(id, { deg: d.deg - 5 }),
    ']': () => setDelta(id, { deg: d.deg + 5 }),
    Enter: () => raise(id),
  }
  const fn = map[e.key]
  if (fn) {
    e.preventDefault()
    selected.value = id
    fn()
  }
}

// ── Сервер ───────────────────────────────────────────────────────────────────────────────────

function payload(): AutopostLayoutItem[] {
  const live = new Set(members.value.map((m) => m.product_id))
  return [...deltas.value.entries()]
    .filter(([id, d]) => live.has(id) && deltaIsSet(d))
    .map(([product_id, d]) => ({ product_id, ...clampDelta(d) }))
}

async function run(kind: 'save' | 'reset', fn: () => Promise<AutopostPost>, ok: string): Promise<void> {
  if (locked.value || stale.value) return
  saving.value = kind
  error.value = null
  try {
    const next = await fn()
    deltas.value = fromPost(next)
    saved.value = serialize(deltas.value)
    emit('update', next)
    toast.ok(ok)
  } catch (e) {
    const text = packshotErrorText(e)
    if (isVersionConflict(e)) error.value = 'Пост уже изменили. Загрузи свежую версию и повтори.'
    else if (text) error.value = text
    else if (e instanceof ApiError && e.message) error.value = e.message
    else toast.err(e)
  } finally {
    saving.value = null
  }
}

function save(): void {
  if (!dirty.value) return
  void run('save', () => setPostLayout(props.post.id, props.post.version, payload()), 'Креатив перерисован')
}

function reset(): void {
  if (!window.confirm('Вернуть автораскладку? Текущие сдвиги пропадут, креатив перерисуется.')) return
  void run('reset', () => resetPostLayout(props.post.id, props.post.version), 'Автораскладка, креатив перерисован')
}

function close(): void {
  if (dirty.value && !window.confirm('Раскладка не сохранена. Закрыть и потерять правки?')) return
  emit('close')
}

// Несохранённые правки при уходе со страницы — предупреждение, как у шаблонов.
function guard(e: BeforeUnloadEvent): void {
  if (dirty.value) e.preventDefault()
}
onMounted(() => window.addEventListener('beforeunload', guard))
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', guard)
  emit('update:dirty', false) // карточка не должна остаться запертой после размонтирования
})

const selectedTitle = computed(() => {
  const m = members.value.find((x) => x.product_id === selected.value)
  return m ? (m.title ?? `Товар #${m.product_id}`) : null
})
</script>

<template>
  <section class="editor" aria-label="Раскладка холста">
    <div class="editor__head">
      <div>
        <h3>Раскладка холста</h3>
        <p class="cap muted">
          Перетащи вещь. Угол или колесо — размер, верхняя ручка — поворот, клик — на передний план.
        </p>
      </div>
      <button class="btn small ghost" type="button" :disabled="saving !== null" @click="close">Закрыть</button>
    </div>

    <p v-if="stale" class="stale" role="alert">
      Пост изменился: пэкшоты переделываются или креатив сменили. Правки не сохранены и ждут здесь —
      сохранить получится, когда пост снова готов к раскладке. «Закрыть» — и они пропадут.
    </p>

    <div
      class="stage"
      :class="{ 'stage--locked': locked }"
      :style="{ aspectRatio: `${scene.canvas_w} / ${scene.canvas_h}` }"
    >
      <img v-if="backdrop" :src="backdrop" alt="" class="stage__creative" draggable="false" />
      <div
        ref="sceneEl"
        class="scene"
        :style="sceneStyle"
        @pointermove="move"
        @pointerup="end"
        @pointercancel="end"
        @pointerdown.self="selected = null"
      >
        <div
          v-for="{ member, p } in placed"
          :key="member.product_id"
          class="item"
          :class="{ 'item--selected': selected === member.product_id }"
          :style="itemStyle(p)"
          role="button"
          tabindex="0"
          :aria-label="`${member.title ?? `Товар #${member.product_id}`}: стрелки — сдвиг, плюс и минус — размер, скобки — поворот, Enter — наверх`"
          :aria-pressed="selected === member.product_id"
          @pointerdown="begin($event, member.product_id, 'move')"
          @wheel="wheel($event, member.product_id)"
          @keydown="keys($event, member.product_id)"
          @focus="selected = member.product_id"
        >
          <img :src="member.packshot_url ?? undefined" alt="" class="item__img" draggable="false" />
          <template v-if="selected === member.product_id">
            <span class="handle handle--stem" aria-hidden="true" />
            <span
              class="handle handle--rotate"
              title="Поворот"
              @pointerdown="begin($event, member.product_id, 'rotate')"
            />
            <span
              class="handle handle--scale"
              title="Размер"
              @pointerdown="begin($event, member.product_id, 'scale')"
            />
          </template>
        </div>
      </div>
    </div>

    <p class="cap muted status" aria-live="polite">
      <template v-if="selectedTitle">
        {{ selectedTitle }} ·
        <span class="num">
          ×{{ deltaOf(selected!).scale.toFixed(2) }}, {{ Math.round(placed.find((x) => x.member.product_id === selected)?.p.deg ?? 0) }}°
        </span>
      </template>
      <template v-else-if="post.layout?.auto === false">Раскладка модератора.</template>
      <template v-else>Автораскладка по слотам, как на сцене гардероба.</template>
    </p>
    <p v-if="error" class="issue" role="alert">{{ error }}</p>

    <div class="actions">
      <button class="btn small give" type="button" :disabled="locked || stale || !dirty" @click="save">
        {{ saving === 'save' ? 'Перерисовываю…' : 'Сохранить и перерисовать' }}
      </button>
      <button
        class="btn small ghost"
        type="button"
        :disabled="locked || stale || (post.layout?.auto !== false && !dirty)"
        @click="reset"
      >
        {{ saving === 'reset' ? 'Сбрасываю…' : 'Сбросить' }}
      </button>
      <span v-if="dirty" class="cap muted">Не сохранено</span>
    </div>
  </section>
</template>

<style scoped>
.editor {
  display: grid;
  gap: var(--s-3);
  padding: var(--s-4);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  background: var(--surface);
}
.editor__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--s-3);
}
.editor__head h3 {
  font-size: var(--t-body);
  font-weight: 600;
}
.cap {
  font-size: var(--t-cap);
}
.status {
  min-height: 1.2em;
}
.issue {
  font-size: var(--t-sm);
  color: var(--bad);
}
.stale {
  font-size: var(--t-sm);
  padding: var(--s-2) var(--s-3);
  border-radius: var(--r-sm);
  background: var(--warn-tint);
}
/* Полотно — подложка креатива в её пропорциях; сам креатив приглушён, чтобы белый холст и вещи
   читались первыми, а шапка и подпись оставались ориентиром «где это на посте». */
.stage {
  position: relative;
  width: 100%;
  max-width: 560px;
  overflow: hidden;
  border-radius: var(--r-sm);
  background: var(--surface-sunk);
  user-select: none;
  touch-action: none;
}
.stage__creative {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0.35;
  filter: saturate(0.4);
  pointer-events: none;
}
.scene {
  position: absolute;
  background: #fff;
  border-radius: 2.6%; /* 28 / 1080 холста: тот же радиус, что у карточки в шаблоне */
  box-shadow: 0 0 0 1px var(--line);
  overflow: visible;
}
.stage--locked .scene {
  opacity: 0.7;
  cursor: progress;
}
.item {
  position: absolute;
  cursor: grab;
  transform-origin: center;
  outline: none;
}
.item:active {
  cursor: grabbing;
}
.item__img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: fill;
  pointer-events: none;
}
.item--selected {
  box-shadow: 0 0 0 1.5px var(--accent-deep);
}
.item:focus-visible {
  box-shadow:
    0 0 0 1.5px var(--accent-deep),
    0 0 0 4px var(--accent-tint);
}
.handle {
  position: absolute;
  width: 14px;
  height: 14px;
  background: var(--surface);
  border: 1.5px solid var(--accent-deep);
  border-radius: 50%;
  touch-action: none;
}
.handle--rotate {
  top: -30px;
  left: calc(50% - 7px);
  cursor: grab;
}
.handle--stem {
  top: -16px;
  left: calc(50% - 0.5px);
  width: 1px;
  height: 16px;
  border: 0;
  border-radius: 0;
  background: var(--accent-deep);
}
.handle--scale {
  right: -7px;
  bottom: -7px;
  border-radius: 3px;
  cursor: nwse-resize;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--s-2);
}
@media (prefers-reduced-motion: no-preference) {
  .item--selected {
    transition: box-shadow var(--dur-1) var(--ease-out);
  }
}
</style>
