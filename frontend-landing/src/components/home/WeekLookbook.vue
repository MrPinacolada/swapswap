<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import QrGetCode from '../QrGetCode.vue'
import { reachGoal, type Goal } from '../../lib/analytics'
import look1 from '../../assets/lookbook/look-1.webp'
import look2 from '../../assets/lookbook/look-2.webp'
import look3 from '../../assets/lookbook/look-3.webp'
import look4 from '../../assets/lookbook/look-4.webp'
import look5 from '../../assets/lookbook/look-5.webp'
import i10 from '../../assets/lookbook/item-1-0.webp'
import i11 from '../../assets/lookbook/item-1-1.webp'
import i12 from '../../assets/lookbook/item-1-2.webp'
import i13 from '../../assets/lookbook/item-1-3.webp'
import i20 from '../../assets/lookbook/item-2-0.webp'
import i21 from '../../assets/lookbook/item-2-1.webp'
import i22 from '../../assets/lookbook/item-2-2.webp'
import i23 from '../../assets/lookbook/item-2-3.webp'
import i30 from '../../assets/lookbook/item-3-0.webp'
import i31 from '../../assets/lookbook/item-3-1.webp'
import i32 from '../../assets/lookbook/item-3-2.webp'
import i33 from '../../assets/lookbook/item-3-3.webp'
import i40 from '../../assets/lookbook/item-4-0.webp'
import i41 from '../../assets/lookbook/item-4-1.webp'
import i42 from '../../assets/lookbook/item-4-2.webp'
import i43 from '../../assets/lookbook/item-4-3.webp'
import i50 from '../../assets/lookbook/item-5-0.webp'
import i51 from '../../assets/lookbook/item-5-1.webp'
import i52 from '../../assets/lookbook/item-5-2.webp'
import i53 from '../../assets/lookbook/item-5-3.webp'

/**
 * Первый экран главной: неделя образов очередью вглубь (бриф и гейты —
 * docs/research/landing-lookbook-2026-11-27/BRIEF.md). Повторяет композицию референса владельца:
 * яркая сцена, бумажная колонка карточек вещей слева, огромная температура дня внизу справа.
 *
 * Высокая секция (5 экранов) с прилипающей сценой и пятью точками прилипания: один свайп —
 * следующий день. Колесо и тач не перехватываем, активный день считаем по прокрутке.
 *
 * Картинки сгенерированы владельцем в ChatGPT по промптам из gpt/PROMPTS.md (вымышленные модели,
 * прозрачный фон). Вещи придуманы под погоду: ни магазинов, ни брендов, ни цен — иначе это реклама
 * чужого товара (ФЗ-38, гейт content-marketer 27.11).
 */

type Item = { img: string; name: string; desc: string }
type Look = { day: string; short: string; weather: string; temp: string; img: string; items: Item[]; sr: string }

const LOOKS: Look[] = [
  {
    day: 'Понедельник', short: 'Пн', weather: 'снег', temp: '−4°', img: look1,
    sr: 'Карамельный пуховик, кремовый свитер, синие прямые джинсы, чёрные ботинки на шнуровке.',
    items: [
      { img: i10, name: 'Пуховик карамельный', desc: 'До середины икры, с капюшоном' },
      { img: i11, name: 'Свитер кремовый', desc: 'Крупная вязка, воротник-стойка' },
      { img: i12, name: 'Джинсы прямые', desc: 'Средний синий' },
      { img: i13, name: 'Ботинки на шнуровке', desc: 'Тракторная подошва' },
    ],
  },
  {
    day: 'Вторник', short: 'Вт', weather: 'мокрый снег', temp: '+1°', img: look2,
    sr: 'Бордовое стёганое пальто, чёрная водолазка, серые широкие брюки, чёрные челси.',
    items: [
      { img: i20, name: 'Пальто бордовое', desc: 'Стёганое, ниже колена' },
      { img: i21, name: 'Водолазка чёрная', desc: 'Тонкая вязка' },
      { img: i22, name: 'Брюки широкие', desc: 'Серая шерсть' },
      { img: i23, name: 'Челси чёрные', desc: 'Невысокий каблук' },
    ],
  },
  {
    day: 'Среда', short: 'Ср', weather: 'облачно', temp: '−2°', img: look3,
    sr: 'Терракотовое пальто, овсяный свитер, чёрная плиссированная юбка миди, высокие чёрные сапоги.',
    items: [
      { img: i30, name: 'Пальто терракотовое', desc: 'Шерсть, до колена' },
      { img: i31, name: 'Свитер овсяный', desc: 'Круглый вырез' },
      { img: i32, name: 'Юбка плиссе', desc: 'Чёрная, миди' },
      { img: i33, name: 'Сапоги высокие', desc: 'Чёрная кожа, без каблука' },
    ],
  },
  {
    day: 'Четверг', short: 'Чт', weather: 'дождь', temp: '+2°', img: look4,
    sr: 'Оливковый тренч, серое худи, тёмно-синие широкие джинсы, чёрные лоферы.',
    items: [
      { img: i40, name: 'Тренч оливковый', desc: 'Водоотталкивающий, ниже колена' },
      { img: i41, name: 'Худи серое', desc: 'Меланж' },
      { img: i42, name: 'Джинсы широкие', desc: 'Тёмно-синие' },
      { img: i43, name: 'Лоферы', desc: 'Толстая подошва' },
    ],
  },
  {
    day: 'Пятница', short: 'Пт', weather: 'ясно', temp: '−6°', img: look5,
    sr: 'Коричневая дублёнка, пыльно-розовый свитер, коричневые вельветовые брюки, рыжие замшевые ботинки.',
    items: [
      { img: i50, name: 'Дублёнка коричневая', desc: 'Замша, мех у ворота' },
      { img: i51, name: 'Свитер пыльно-розовый', desc: 'Тонкая вязка' },
      { img: i52, name: 'Брюки вельветовые', desc: 'Шоколадные, прямые' },
      { img: i53, name: 'Ботинки замшевые', desc: 'На шнуровке' },
    ],
  },
]
const N = LOOKS.length
const GET = { path: '/get', query: { from: 'home' } }

// Сердечко на карточке вещи отвечает, как в приложении (тот же приём, что ♥ на карточке ленты
// магазинов ниже): ничего не сохраняет, показывает, что будет в приложении.
const saved = ref(new Set<string>())
const toast = ref('')
let toastTimer = 0
function toggleSave(k: number, j: number) {
  const key = `${k}-${j}`
  const next = new Set(saved.value)
  if (next.has(key)) next.delete(key)
  else {
    next.add(key)
    toast.value = '♥ В приложении вещь сохранится в избранное'
    window.clearTimeout(toastTimer)
    toastTimer = window.setTimeout(() => (toast.value = ''), 1800)
  }
  saved.value = next
}

const props = defineProps<{ active: boolean }>()
const emit = defineEmits<{ skip: [] }>()

const root = ref<HTMLElement | null>(null)
const stage = ref<HTMLElement | null>(null)
const queue = ref<HTMLElement | null>(null)
const idx = ref(0)
const box = ref({ w: 0, h: 0 })
const wide = ref(false)
const reduce = ref(false)
const live = ref('')

// Очередь: передняя фигура в полный рост сцены, каждая следующая меньше, правее, чуть выше по
// полу, размытее и бледнее. Ушедшая уходит влево с размытием и гаснет.
function figStyle(k: number): Record<string, string | number> {
  const s = k - idx.value
  if (reduce.value) return { opacity: s === 0 ? 1 : 0, zIndex: 20 - Math.abs(s) }
  const { w, h } = box.value
  if (s < 0) return { transform: `translate(${-w * 0.32}px, 0) scale(1.05)`, filter: 'blur(10px)', opacity: 0, zIndex: 30 }
  const kk = wide.value ? { reach: 0.38, rise: 0.13, blur: 1.6 } : { reach: 0.7, rise: 0.07, blur: 1.2 }
  const step = 1 - Math.pow(0.6, s)
  return {
    transform: `translate(${w * kk.reach * step}px, ${-h * kk.rise * step}px) scale(${Math.pow(0.74, s)})`,
    filter: s ? `blur(${(kk.blur * s).toFixed(1)}px)` : 'none',
    opacity: Math.max(0, 1 - 0.13 * s),
    zIndex: 20 - s,
    transitionDelay: `${s * 40}ms`,
  }
}
const cx = computed(() => (wide.value ? '40%' : '45%'))

function measure() {
  if (queue.value) box.value = { w: queue.value.clientWidth, h: queue.value.clientHeight }
}

function current(): number {
  const el = root.value
  if (!el) return 0
  const vh = stage.value?.offsetHeight || window.innerHeight
  return Math.max(0, Math.min(N - 1, Math.round((window.scrollY - el.offsetTop) / vh)))
}

// Досмотр очереди: день был на экране не меньше секунды. Раз за визит на день (флаг модуля
// пережил бы пересоздание компонента; здесь страница одна, хватает Set в замыкании).
const seenSent = new Set<number>()
let seenTimer = 0
let liveTimer = 0
function onDay(i: number) {
  window.clearTimeout(seenTimer)
  seenTimer = window.setTimeout(() => {
    if (current() !== i || seenSent.has(i)) return
    seenSent.add(i)
    reachGoal(`look_seen_${i + 1}` as Goal)
  }, 1000)
  window.clearTimeout(liveTimer)
  liveTimer = window.setTimeout(() => {
    const l = LOOKS[i]
    live.value = `Образ ${i + 1} из ${N}: ${l.day.toLowerCase()}, ${l.temp}, ${l.weather}`
  }, 450)
}

function sync() {
  const i = current()
  if (i === idx.value) return
  idx.value = i
  onDay(i)
}

function go(i: number) {
  const el = root.value
  if (!el) return
  const vh = stage.value?.offsetHeight || window.innerHeight
  window.scrollTo({ top: el.offsetTop + Math.max(0, Math.min(N - 1, i)) * vh, behavior: reduce.value ? 'auto' : 'smooth' })
}
function tapDay(i: number) {
  reachGoal('look_day_tap')
  go(i)
}
function tapFig(k: number) {
  if (k <= idx.value) return
  reachGoal('look_day_tap')
  go(k)
}
function skip() {
  reachGoal('look_skip')
  emit('skip')
}

let raf = 0
function onScroll() {
  if (!raf) raf = requestAnimationFrame(() => { raf = 0; sync() })
}
let mqWide: MediaQueryList | null = null
let mqReduce: MediaQueryList | null = null
const onWide = () => { wide.value = !!mqWide?.matches; requestAnimationFrame(measure) }
const onReduce = () => { reduce.value = !!mqReduce?.matches }
let ro: ResizeObserver | null = null

onMounted(() => {
  mqWide = window.matchMedia('(min-width: 1100px)')
  mqReduce = window.matchMedia('(prefers-reduced-motion: reduce)')
  onWide()
  onReduce()
  mqWide.addEventListener('change', onWide)
  mqReduce.addEventListener('change', onReduce)
  measure()
  if (queue.value && 'ResizeObserver' in window) {
    ro = new ResizeObserver(measure)
    ro.observe(queue.value)
  }
  window.addEventListener('scroll', onScroll, { passive: true })
  // Ссылка на день: #d1 … #d5 открывает очередь сразу на этом дне.
  const deep = /^#d([1-5])$/.exec(location.hash)
  if (deep && root.value) window.scrollTo(0, root.value.offsetTop + (Number(deep[1]) - 1) * (stage.value?.offsetHeight || window.innerHeight))
  idx.value = current()
  onDay(idx.value)
})
onBeforeUnmount(() => {
  window.removeEventListener('scroll', onScroll)
  mqWide?.removeEventListener('change', onWide)
  mqReduce?.removeEventListener('change', onReduce)
  ro?.disconnect()
  window.clearTimeout(seenTimer)
  window.clearTimeout(liveTimer)
  window.clearTimeout(toastTimer)
  cancelAnimationFrame(raf)
})

defineExpose({ go })
</script>

<template>
  <section id="week" ref="root" class="week" aria-labelledby="week-h">
    <div ref="stage" class="stage">
      <div class="tex" aria-hidden="true"><span v-for="n in 4" :key="n">SWAPSWAP</span></div>

      <div class="head">
        <RouterLink class="mark" to="/" aria-label="SWAPSWAP, к началу" @click.prevent="go(0)"><span>SWAP</span><span>SWAP</span></RouterLink>
        <button class="link skip skip--head" type="button" @click="skip">
          Что ещё в SWAP<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.5v10m0 0-4.2-4.2M8 12.5l4.2-4.2" /></svg>
        </button>
        <nav class="days" aria-label="Дни недели">
          <button v-for="(l, k) in LOOKS" :key="l.short" type="button" :aria-current="k === idx ? 'step' : undefined" @click="tapDay(k)">
            <span aria-hidden="true">{{ l.short }}</span><span class="sr-only">{{ l.day }}</span>
          </button>
        </nav>
      </div>

      <div class="title">
        <h1 id="week-h" class="mega">Что надеть сегодня. <em>Образ на&nbsp;тебе.</em></h1>
        <p class="lead">Образы на моделях. Примерка на твоём фото в приложении.</p>
      </div>

      <div class="col" aria-label="Вещи образа">
        <p class="col__cap"><b>{{ LOOKS[idx].day }}</b><span> · {{ LOOKS[idx].items.length }} вещи</span></p>
        <div class="sets">
          <div v-for="(l, k) in LOOKS" :key="l.short" class="set" :class="{ 'is-on': k === idx, 'is-before': k < idx }" :inert="k !== idx">
            <article v-for="(it, j) in l.items" :key="it.name" class="item" :style="{ '--i': j }">
              <!-- вещи грузим только для текущего и следующего дня: дальние дни не тянут трафик на первом экране -->
              <div class="item__pic"><img v-if="k <= idx + 1" :src="it.img" alt="" decoding="async" /></div>
              <button class="heart" type="button" :aria-pressed="saved.has(`${k}-${j}`)" :aria-label="`Сохранить: ${it.name}`" @click="toggleSave(k, j)">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20.3s-7-4.3-9-8.5C1.5 8.5 3.6 4.9 7 4.9c2 0 3.3 1.1 4 2.2.7-1.1 2-2.2 4-2.2 3.4 0 5.5 3.6 4 6.9-2 4.2-7 8.5-7 8.5Z" /></svg>
              </button>
              <div class="item__txt"><b>{{ it.name }}</b><small>{{ it.desc }}</small></div>
            </article>
          </div>
        </div>
        <p class="col__toast" :class="{ on: !!toast }" role="status" aria-live="polite">{{ toast }}</p>
      </div>

      <div class="scene" aria-hidden="true">
        <div ref="queue" class="queue" :style="{ '--cx': cx }">
          <div v-for="(l, k) in LOOKS" :key="l.short" class="fig" :class="{ 'is-queued': k > idx }" :style="figStyle(k)" @click="tapFig(k)">
            <img :src="l.img" alt="" draggable="false" :fetchpriority="k === 0 ? 'high' : 'auto'" decoding="async" />
          </div>
        </div>
        <div class="temp">
          <div class="temp__day">
            <span v-for="(l, k) in LOOKS" :key="l.short" :class="{ 'is-on': k === idx }"><i>{{ l.day }} · </i>{{ l.weather }}</span>
          </div>
          <div class="temp__num"><span :style="{ transform: `translateY(${-idx}em)` }"><span v-for="l in LOOKS" :key="l.short">{{ l.temp }}</span></span></div>
        </div>
        <QrGetCode placement="cta" class="week-qr">Наведи камеру телефона, откроется страница загрузки</QrGetCode>
      </div>
    </div>

    <div class="snaps" aria-hidden="true"><i v-for="n in N" :key="n" :style="{ top: `${(n - 1) * 100}svh` }" /></div>

    <ol class="sr-only" aria-label="Образы недели">
      <li v-for="l in LOOKS" :key="l.short"><h2>{{ l.day }}, {{ l.temp }}, {{ l.weather }}</h2><p>{{ l.sr }}</p></li>
    </ol>
    <p class="sr-only" aria-live="polite">{{ live }}</p>

    <div class="wbar" :class="{ 'is-on': props.active }">
      <button class="link" type="button" @click="skip">
        Что ещё в SWAP<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.5v10m0 0-4.2-4.2M8 12.5l4.2-4.2" /></svg>
      </button>
      <RouterLink class="wbtn" :to="GET">Скачать приложение</RouterLink>
    </div>
  </section>
</template>

<style scoped>
.week {
  --ground: #d9618a;
  /* колонка вещей: тот же фон сцены под матовым стеклом, а не бумага (владелец 28.11) */
  --paper: rgba(255, 248, 251, 0.1);
  --paper-line: rgba(255, 248, 251, 0.32);
  --ink: #160c13;
  --ink-soft: #2c0f1d;
  --muted-paper: #2c0f1d;
  --white: #fff8fb;
  --ease: cubic-bezier(0.16, 1, 0.3, 1);
  --g-l: max(16px, env(safe-area-inset-left, 0px));
  --g-r: max(16px, env(safe-area-inset-right, 0px));
  --head-h: calc(60px + env(safe-area-inset-top, 0px));
  --bar-h: calc(122px + env(safe-area-inset-bottom, 0px));
  --col-w: 116px;
  position: relative;
  height: calc(5 * 100svh);
  color: var(--ink);
  font: 400 16px/1.45 var(--font-body);
}
.sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }
.week button { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer; }
.week :focus-visible { outline: 3px solid var(--ink); outline-offset: 3px; border-radius: 8px; }
.mega { margin: 0; font-family: var(--font-display); font-weight: 800; text-transform: uppercase; letter-spacing: -0.04em; line-height: 0.92; text-wrap: balance; }

.snaps { position: absolute; inset: 0; pointer-events: none; }
.snaps i { position: absolute; left: 0; right: 0; height: 100svh; scroll-snap-align: start; scroll-snap-stop: always; }

.stage {
  position: sticky; top: 0; height: 100svh; min-height: 560px; box-sizing: border-box; overflow: hidden;
  background: var(--ground);
  display: grid; grid-template-columns: var(--col-w) 1fr; grid-template-rows: auto minmax(0, 1fr);
  grid-template-areas: "title title" "col scene";
  padding: var(--head-h) 0 var(--bar-h) 0;
}
.tex { position: absolute; inset: 0; overflow: hidden; pointer-events: none; display: flex; justify-content: space-around; align-items: center; }
.tex span { font: 800 34vh/0.8 var(--font-display); letter-spacing: -0.02em; color: rgba(255, 248, 251, 0.06); writing-mode: vertical-rl; transform: rotate(180deg); white-space: nowrap; }

/* шапка сцены: знак, дни */
.head {
  position: absolute; z-index: 40; top: 0; left: 0; right: 0; height: var(--head-h); box-sizing: border-box;
  display: grid; grid-template-columns: 1fr auto 1fr; align-items: center;
  padding: env(safe-area-inset-top, 0px) var(--g-r) 0 var(--g-l);
  border-bottom: 1px solid rgba(22, 12, 19, 0.14);
}
.mark { justify-self: start; font: 800 18px/0.84 var(--font-display); letter-spacing: -0.04em; text-transform: uppercase; text-decoration: none; color: var(--ink); }
.mark span { display: block; }
.mark span + span { color: var(--white); padding-left: 0.16em; }
.skip--head { display: none !important; }
.days { grid-column: 3; justify-self: end; display: flex; }
.days button { position: relative; min-width: 40px; min-height: 44px; display: grid; place-items: center; font: 600 13px/1 var(--font-body); letter-spacing: 0.06em; text-transform: uppercase; color: var(--ink-soft); }
.days button::after { content: ""; position: absolute; left: 10px; right: 10px; bottom: 8px; height: 2px; background: var(--ink); transform: scaleX(0); transition: transform 320ms var(--ease); }
.days button[aria-current="step"] { color: var(--ink); }
.days button[aria-current="step"]::after { transform: scaleX(1); }

.title { grid-area: title; position: relative; z-index: 3; display: grid; gap: 8px; padding: 14px var(--g-r) 12px var(--g-l); }
.title .mega { font-size: clamp(26px, 7.6vw, 34px); }
.title .mega em { font-style: normal; color: var(--white); }
.lead { margin: 0; max-width: 34ch; font-size: 12.5px; line-height: 1.4; color: var(--ink-soft); }

/* бумажная колонка вещей */
.col { grid-area: col; position: relative; z-index: 4; min-height: 0; background: var(--paper); -webkit-backdrop-filter: blur(16px) saturate(1.05); backdrop-filter: blur(16px) saturate(1.05); border-right: 1px solid var(--paper-line); border-top: 1px solid var(--paper-line); overflow: hidden; }
.col__cap { position: relative; z-index: 2; margin: 0; height: 32px; box-sizing: border-box; padding: 11px 10px 0; font: 700 10px/1.2 var(--font-body); letter-spacing: 0.08em; text-transform: uppercase; color: var(--ink); background: transparent; border-bottom: 1px solid var(--paper-line); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.col__cap span { display: none; }
.sets { position: absolute; inset: 32px 0 0 0; }
.set { position: absolute; inset: 0; display: grid; grid-template-rows: repeat(4, minmax(0, 1fr)); pointer-events: none; }
.set.is-on { pointer-events: auto; }
.item {
  position: relative; display: grid; grid-template-rows: minmax(0, 1fr) auto; gap: 4px; min-height: 0; padding: 6px 8px 8px;
  border-bottom: 1px solid var(--paper-line);
  opacity: 0; transform: translateY(46px); transition: opacity 320ms var(--ease), transform 600ms var(--ease);
}
.set.is-before .item { transform: translateY(-46px); }
.set.is-on .item { opacity: 1; transform: none; transition-delay: calc(var(--i) * 55ms); }
.item__pic { min-height: 0; display: grid; place-items: center; }
.item__pic img { width: 100%; height: 100%; min-height: 0; object-fit: contain; transition: transform 420ms var(--ease); }
.item__txt b { display: block; font: 700 9.5px/1.2 var(--font-body); letter-spacing: 0.06em; text-transform: uppercase; color: var(--ink); }
.item__txt small { display: none; }
.heart { position: absolute; top: 4px; right: 4px; width: 30px; height: 30px; display: grid; place-items: center; color: var(--ink); border-radius: 50%; }
.heart svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linejoin: round; transition: transform 240ms var(--ease), fill 200ms var(--ease), color 200ms var(--ease); }
.heart[aria-pressed="true"] { color: var(--ground); }
.heart[aria-pressed="true"] svg { fill: currentColor; transform: scale(1.12); }
.col__toast {
  position: absolute; z-index: 5; left: 8px; right: 8px; bottom: 8px; margin: 0; padding: 9px 10px; border-radius: 12px;
  background: var(--ink); color: var(--white); font: 600 11px/1.3 var(--font-body);
  opacity: 0; transform: translateY(8px); pointer-events: none; transition: opacity 260ms var(--ease), transform 320ms var(--ease);
}
.col__toast.on { opacity: 1; transform: none; }

/* сцена с очередью */
/* на телефоне сцена обрезана по колонке: иначе широкий пуховик размазывается под стеклом */
.scene { grid-area: scene; position: relative; min-height: 0; z-index: 2; overflow: clip; }
.queue { position: absolute; inset: 0; }
.fig {
  position: absolute; bottom: 4%; left: var(--cx, 34%); height: 92%;
  translate: -50% 0; transform-origin: 50% 100%; will-change: transform, filter, opacity;
  transition: transform 520ms var(--ease), filter 520ms var(--ease), opacity 420ms var(--ease);
  -webkit-user-select: none; user-select: none;
}
.fig img { height: 100%; width: auto; max-width: none; -webkit-user-drag: none; }
.fig::after { content: ""; position: absolute; z-index: -1; left: 16%; right: 16%; bottom: -2%; height: 4.5%; border-radius: 50%; background: radial-gradient(closest-side, rgba(84, 14, 44, 0.5), rgba(84, 14, 44, 0)); }
.fig.is-queued { cursor: pointer; }

/* огромная температура дня */
.temp { position: absolute; z-index: 26; right: var(--g-r); bottom: 6px; display: grid; justify-items: end; gap: 2px; pointer-events: none; }
.temp__day { position: relative; height: 14px; width: 220px; font: 700 11px/14px var(--font-body); letter-spacing: 0.08em; text-transform: uppercase; }
.temp__day span { position: absolute; right: 0; top: 0; white-space: nowrap; opacity: 0; transform: translateY(8px); transition: opacity 320ms var(--ease), transform 420ms var(--ease); }
.temp__day span.is-on { opacity: 1; transform: none; }
.temp__day i { display: none; font-style: normal; }
.temp__num { height: 1em; overflow: hidden; font: 800 64px/1 var(--font-display); letter-spacing: -0.05em; font-variant-numeric: tabular-nums; }
.temp__num > span { display: block; text-align: right; transition: transform 560ms var(--ease); }
.temp__num > span > span { display: block; height: 1em; }

.week-qr { display: none; }

/* нижняя панель недели (телефон): пропуск и чёрная кнопка */
.wbar {
  position: fixed; z-index: 45; left: 0; right: 0; bottom: 0; display: grid; gap: 6px;
  padding: 8px var(--g-r) calc(12px + env(safe-area-inset-bottom, 0px)) var(--g-l);
  background: var(--ground); border-top: 1px solid rgba(22, 12, 19, 0.14);
  transform: translateY(110%); opacity: 0; visibility: hidden;
  transition: transform 320ms var(--ease), opacity 320ms var(--ease), visibility 0s linear 320ms;
}
.wbar.is-on { transform: none; opacity: 1; visibility: visible; transition: transform 320ms var(--ease), opacity 320ms var(--ease), visibility 0s; }
.link { display: inline-flex; align-items: center; gap: 6px; min-height: 44px; justify-self: start; font: 600 14px/1 var(--font-body); color: var(--ink); text-decoration: underline; text-underline-offset: 5px; text-decoration-thickness: 1px; }
.link svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.wbtn { display: flex; align-items: center; justify-content: center; min-height: 54px; border-radius: 999px; background: var(--ink); color: var(--white); font: 600 16px/1 var(--font-body); text-decoration: none; transition: background-color 180ms var(--ease), transform 180ms var(--ease); }
.wbtn:hover { background: #2a1823; }
.wbtn:active { transform: translateY(1px); }

@media (min-width: 400px) {
  .week { --col-w: 124px; }
}
@media (max-height: 700px) {
  .lead { display: none; }
  .temp__num { font-size: 52px; }
}

/* ---------- компьютер: шапка во всю ширину, колонка вещей на всю высоту, QR ---------- */
@media (min-width: 1100px) {
  .week { --head-h: 64px; --bar-h: 0px; --col-w: clamp(400px, 31vw, 480px); }
  .head { padding: 0 40px; }
  .days { grid-column: 1; grid-row: 1; justify-self: start; }
  .days button { min-width: 52px; }
  .mark { grid-column: 2; grid-row: 1; justify-self: center; font-size: 22px; }
  .skip--head { display: inline-flex !important; grid-column: 3; grid-row: 1; justify-self: end; }
  .stage { grid-template-areas: "col title" "col scene"; padding: var(--head-h) 0 0 0; }
  .tex span { font-size: 40vh; }
  .title { justify-items: end; text-align: right; padding: 36px 48px 0 0; }
  .title .mega { font-size: clamp(40px, 3.6vw, 60px); }
  .title .mega em { display: block; }
  .lead { font-size: 14px; max-width: 30ch; }
  .col { border-top: 0; grid-row: 1 / -1; }
  .col__cap { height: 56px; display: flex; align-items: center; column-gap: 4px; padding: 0 24px; font-size: 12px; }
  .col__cap span { display: inline; color: var(--muted-paper); }
  .sets { inset: 56px 0 0 0; }
  .set { grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-rows: repeat(2, minmax(0, 1fr)); }
  .item { grid-template-rows: minmax(0, 1fr) auto; gap: 10px; padding: 22px 22px 20px; }
  .item:nth-child(odd) { border-right: 1px solid var(--paper-line); }
  .item:nth-child(n + 3) { border-bottom: 0; }
  .item__pic { padding: 6px 10px 0; }
  .item:hover .item__pic img { transform: scale(1.05); }
  .item__txt { display: grid; gap: 4px; }
  .item__txt b { font-size: 12px; letter-spacing: 0.07em; }
  .item__txt small { display: block; font-size: 13px; line-height: 1.35; color: var(--muted-paper); }
  .heart { top: 14px; right: 14px; width: 40px; height: 40px; }
  .heart svg { width: 20px; height: 20px; }
  .heart:hover { background: rgba(22, 12, 19, 0.06); }
  .col__toast { left: 24px; right: 24px; bottom: 24px; padding: 12px 16px; font-size: 13px; }
  .scene { overflow: visible; }
  .fig { bottom: 3%; }
  .temp { right: 48px; bottom: 36px; gap: 6px; }
  .temp__day { font-size: 13px; height: 16px; line-height: 16px; width: 360px; }
  .temp__day i { display: inline; }
  .temp__num { font-size: clamp(84px, 8vw, 128px); }
  .week-qr { position: absolute; z-index: 26; left: 32px; bottom: 32px; display: flex; flex-direction: row; align-items: center; gap: 16px; text-align: left; }
  .week-qr :deep(.qr__plate) { width: 104px; background: var(--white); border: 0; border-radius: 14px; color: var(--ink); box-shadow: 0 10px 24px -12px rgba(84, 14, 44, 0.45); }
  .week-qr :deep(.qr__caption) { max-width: 17ch; font: 600 13px/1.35 var(--font-body); color: var(--ink); }
  .wbar { display: none; }
}

@media (prefers-reduced-motion: reduce) {
  .snaps i { scroll-snap-stop: normal; }
  .fig { transition: opacity 180ms linear; }
  .item, .temp__day span, .col__toast { transition: opacity 180ms linear; transform: none !important; transition-delay: 0s !important; }
  .temp__num > span, .days button::after, .wbar, .wbtn { transition-duration: 0s; }
}
</style>
