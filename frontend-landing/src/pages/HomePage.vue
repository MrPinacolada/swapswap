<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import QrGetCode from '../components/QrGetCode.vue'
import SocialLinks from '../components/SocialLinks.vue'
import { SOCIAL_FOOTNOTES } from '../data/socials'
import { FOOTER_DOC_LIST } from '../lib/legalDocs'
import { reachInstallView } from '../lib/analytics'
import look100 from '../assets/feed/look-100.webp'
import look104 from '../assets/feed/look-104.webp'
import dressFeed from '../assets/feed/dress-feed.webp'
import collage from '../assets/feed/collage-1.webp'
import itemJacket from '../assets/feed/item-jacket.webp'
import itemSweater from '../assets/feed/item-sweater.webp'
import itemTee from '../assets/feed/item-tee.webp'
import itemDress from '../assets/feed/item-dress.webp'
import itemJeans from '../assets/feed/item-jeans.webp'
import itemBag from '../assets/feed/item-bag.webp'
import itemLoafers from '../assets/feed/item-loafers.webp'
import itemBag2 from '../assets/feed/item-bag2.webp'

/**
 * Главная SWAP 2.0 (28.10, docs/research/new-accent-2026-10-13/31-landing-2.0-brief.md): страница
 * листается как само приложение. Карточки на весь экран с прилипанием, поверх кадра интерфейс
 * ленты (колонка действий справа, подпись снизу), сверху полоски прогресса. На десктопе слева
 * закреплённая панель с QR, в центре колонка ленты шириной телефона, справа оглавление.
 *
 * Установка одна на все телефоны: кнопка ведёт на /get, а он сам смотрит на устройство (owner
 * 28.10). На десктопе кнопки нет вовсе, только QR на тот же /get: кнопка там вернула бы человека
 * на эту же страницу.
 *
 * Цвет: ночь под кадрами, роза только действием, персик только словом-итогом. Колонка действий
 * есть только у карточек, которые изображают живую ленту («Сегодня» и магазины).
 */

const GET = { path: '/get', query: { from: 'home' } }

const sections = [
  { id: 'c1', label: 'Образ на сегодня' },
  { id: 'c5', label: 'ИИ-стилист Нить' },
  { id: 'c2', label: 'Лента магазинов' },
  { id: 'c3', label: 'Примерка' },
  { id: 'c4', label: 'Шкаф' },
  { id: 'c6', label: 'Коллаж стиля' },
  { id: 'c7', label: 'Фото, покупка, цена' },
  { id: 'download', label: 'Скачать' },
] as const

const shelf = [
  { src: itemJacket, style: 'left:4%;top:6%;width:30%;transform:rotate(-6deg)' },
  { src: itemSweater, style: 'left:36%;top:2%;width:29%;transform:rotate(4deg)' },
  { src: itemTee, style: 'left:68%;top:8%;width:28%;transform:rotate(8deg)' },
  { src: itemDress, style: 'left:22%;top:44%;width:11%;transform:rotate(-3deg)' },
  { src: itemJeans, style: 'left:38%;top:42%;width:12%;transform:rotate(2deg)' },
  { src: itemBag, style: 'left:58%;top:46%;width:26%;transform:rotate(-7deg)' },
  { src: itemLoafers, style: 'left:2%;top:74%;width:32%;transform:rotate(-4deg)' },
  { src: itemBag2, style: 'left:76%;top:72%;width:20%;transform:rotate(6deg)' },
]

const active = ref(0)
const onPaper = computed(() => sections[active.value].id === 'c4')
const atEnd = computed(() => sections[active.value].id === 'download')
const chatPlayed = ref(false)
const wipeVisible = ref(false)

// Карточка «Сегодня»: ♥ отвечает, как в приложении, ✕ показывает другой образ.
const liked = ref(false)
const altLook = ref(false)
const saved = ref(false)
const toast = ref<{ card: string; text: string } | null>(null)
let toastTimer = 0
function showToast(card: string, text: string) {
  toast.value = { card, text }
  window.clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => (toast.value = null), 1700)
}
function toggleLike() {
  liked.value = !liked.value
  if (liked.value) showToast('c1', '♥ В Шкафу · завтра подберу другой')
}
function nextLook() {
  altLook.value = !altLook.value
  liked.value = false
  showToast('c1', 'Не зашёл? Вот другой')
}
function toggleSave() {
  saved.value = !saved.value
  if (saved.value) showToast('c2', '♥ Сохранено, лента это учтёт')
}

function go(id: string) {
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  document.getElementById(id)?.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth' })
}

// Высота нижней панели: подписи карточек встают ровно над ней.
const root = ref<HTMLElement | null>(null)
const bar = ref<HTMLElement | null>(null)
function syncBar() {
  if (root.value && bar.value?.offsetHeight) root.value.style.setProperty('--bar-js', `${bar.value.offsetHeight}px`)
}

// Подсказка «лента листается»: если за 2,5 с на первой карточке ничего не произошло.
const nudge = ref(false)
let nudgeTimer = 0
function stopNudge() {
  window.clearTimeout(nudgeTimer)
  nudge.value = false
}

let io: IntersectionObserver | null = null
let ro: ResizeObserver | null = null
onMounted(() => {
  // Прилипание карточек живёт на корне документа, поэтому ставится и снимается вместе со страницей.
  document.documentElement.classList.add('feed-snap')
  syncBar()
  window.addEventListener('resize', syncBar)
  if (bar.value && 'ResizeObserver' in window) {
    ro = new ResizeObserver(syncBar)
    ro.observe(bar.value)
  }
  void document.fonts?.ready.then(syncBar)

  // Текущая карточка = та, что больше всех видна. От неё прогресс, оглавление, цвет хрома и
  // нижняя кнопка (прячется на финале, где своя).
  const cards = sections.map((s) => document.getElementById(s.id)).filter((c): c is HTMLElement => !!c)
  const seen = new Map<Element, number>()
  io = new IntersectionObserver(
    (entries) => {
      for (const e of entries) {
        seen.set(e.target, e.isIntersecting ? e.intersectionRatio : 0)
        if (e.target.id === 'c3') wipeVisible.value = e.isIntersecting
      }
      let best: Element | null = null
      let max = 0
      seen.forEach((r, c) => {
        if (r > max) {
          max = r
          best = c
        }
      })
      if (!best) return
      const i = cards.indexOf(best)
      if (i < 0 || i === active.value) return
      active.value = i
      if (sections[i].id === 'c5') chatPlayed.value = true
      // Микроконверсия «дошёл до установки» (lib/analytics.ts): финальная карточка и есть она.
      if (sections[i].id === 'download') reachInstallView()
    },
    { threshold: [0, 0.2, 0.4, 0.6, 0.8, 1] },
  )
  cards.forEach((c) => io?.observe(c))

  nudgeTimer = window.setTimeout(() => {
    if (window.scrollY < 10) nudge.value = true
  }, 2500)
  window.addEventListener('scroll', stopNudge, { passive: true, once: true })
})
onBeforeUnmount(() => {
  document.documentElement.classList.remove('feed-snap')
  window.removeEventListener('resize', syncBar)
  window.removeEventListener('scroll', stopNudge)
  window.clearTimeout(toastTimer)
  window.clearTimeout(nudgeTimer)
  io?.disconnect()
  ro?.disconnect()
})
</script>

<template>
  <div ref="root" class="lp" :class="{ 'on-paper': onPaper, 'on-end': atEnd }">
    <aside class="side" aria-label="Установка">
      <RouterLink class="mark" to="/" aria-label="SWAPSWAP" @click.prevent="go('c1')"><span>SWAP</span><span>SWAP</span></RouterLink>
      <div>
        <h1 class="mega">Что надеть сегодня. <em>Образ на&nbsp;тебе.</em></h1>
        <p class="side__lead">
          Спроси, с чем носить вещь, или открой утром готовый образ под погоду твоего города: из твоих вещей и
          из магазинов. Что внутри, видно в карточках.
        </p>
        <QrGetCode placement="cta" class="side__qr">Наведи камеру телефона, откроется страница загрузки</QrGetCode>
      </div>
      <nav class="legal" aria-label="Документы">
        <RouterLink v-for="d in FOOTER_DOC_LIST" :key="d.slug" :to="`/legal/${d.slug}`">{{ d.label }}</RouterLink>
        <RouterLink to="/pricing">Цены</RouterLink>
        <RouterLink to="/delete-account">Удалить аккаунт</RouterLink>
        <span>18+</span>
      </nav>
    </aside>

    <!-- Нижняя кнопка стоит в разметке до ленты: с клавиатуры до неё доходят сразу, а не после восьми карточек. -->
    <div ref="bar" class="bar" :class="{ off: atEnd }">
      <RouterLink class="btn btn--main" :to="GET">Скачать приложение</RouterLink>
    </div>

    <div class="feed">
      <div class="progress" aria-hidden="true"><i v-for="(s, k) in sections" :key="s.id" :class="{ done: k <= active }" /></div>
      <div class="brandbar">
        <RouterLink class="mark" to="/" aria-label="SWAPSWAP, к началу ленты" @click.prevent="go('c1')"><span>SWAP</span><span>SWAP</span></RouterLink>
      </div>

      <!-- 1. Образ на тебе -->
      <section id="c1" class="card card--photo swap" :class="{ nudge }" aria-label="Образ на сегодня">
        <div class="card__media">
          <img
            :src="look100"
            width="768"
            height="1376"
            alt="Образ на сегодня: пуховик, свитер и джинсы, примерка на фигуре"
            fetchpriority="high"
            :aria-hidden="altLook ? 'true' : undefined"
          />
          <img
            class="card__alt"
            :src="look104"
            width="768"
            height="1376"
            alt="Другой образ: платье миди, примерка на фигуре"
            :aria-hidden="altLook ? undefined : 'true'"
          />
        </div>
        <span class="toast" :class="{ on: toast?.card === 'c1' }" role="status" aria-live="polite">{{ toast?.card === 'c1' ? toast.text : '' }}</span>
        <div class="card__body">
          <span class="tag">Сегодня · +10°, облачно</span>
          <h2 class="mega c1-title">Что надеть сегодня. <em>Образ на&nbsp;тебе.</em></h2>
          <p class="card__line c1-line">Спроси, с чем носить вещь, или открой утром готовый образ под погоду: из твоих вещей и из магазинов.</p>
        </div>
        <div class="rail">
          <button type="button" class="heart" :aria-pressed="liked" aria-label="Нравится" @click="toggleLike">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s-7.5-4.6-9.6-9.1C.8 8.4 3 4.5 6.7 4.5c2.2 0 3.6 1.2 4.3 2.4.7-1.2 2.1-2.4 4.3-2.4 3.7 0 5.9 3.9 4.3 7.4C19.5 16.4 12 21 12 21Z" /></svg>Нравится
          </button>
          <button type="button" aria-label="Не очень, показать другой образ" @click="nextLook">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" d="M6 6l12 12M18 6 6 18" /></svg>Не очень
          </button>
        </div>
      </section>

      <!-- Нить — вторая карточка (SPEC-0-1, 4.2: главный вопрос спроса «с чем носить»); id прежний.
           Нить: чат и подпись одной стопкой, на низком экране старые сообщения уходят вверх под край -->
      <section id="c5" class="card card--chat" :class="{ play: chatPlayed }" aria-label="ИИ-стилист Нить">
        <div class="stack">
          <div class="chat">
            <p class="bubble bubble--me">Что надеть на свидание в пятницу? Обещают +8</p>
            <div class="who"><b aria-hidden="true">Н</b>Нить</div>
            <p class="bubble bubble--nit">
              Спокойный образ из твоих вещей: белые брюки, свитер и пуховик, на кроссовках. Если хочется аккуратнее, возьми
              лоферы и сумку.
            </p>
            <div class="chips" aria-hidden="true"><span>Наряднее</span><span>Теплее</span><span>Только из моего</span></div>
          </div>
          <div class="card__body">
            <h2 class="mega">С чем это носить? <em>Спроси Нить.</em></h2>
            <p class="card__line">Пришли фото вещи или выбери её в шкафу. ИИ-стилист соберёт с ней образы из твоих вещей и из магазинов.</p>
          </div>
        </div>
      </section>

      <!-- 2. Лента магазинов -->
      <section id="c2" class="card card--photo" aria-label="Лента магазинов">
        <div class="card__media"><img :src="dressFeed" width="420" height="896" alt="Платье миди из магазина" loading="lazy" /></div>
        <span class="toast" :class="{ on: toast?.card === 'c2' }" role="status" aria-live="polite">{{ toast?.card === 'c2' ? toast.text : '' }}</span>
        <div class="card__body">
          <h2 class="mega">Листай вещи <em>магазинов</em></h2>
          <p class="card__line">Как короткие видео, только одежда. Лента учится на твоём вкусе, покупка на сайте магазина по его цене.</p>
        </div>
        <div class="rail">
          <button type="button" class="heart" :aria-pressed="saved" aria-label="Сохранить" @click="toggleSave">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s-7.5-4.6-9.6-9.1C.8 8.4 3 4.5 6.7 4.5c2.2 0 3.6 1.2 4.3 2.4.7-1.2 2.1-2.4 4.3-2.4 3.7 0 5.9 3.9 4.3 7.4C19.5 16.4 12 21 12 21Z" /></svg>Сохранить
          </button>
          <a href="#c3" @click.prevent="go('c3')">
            <svg viewBox="0 0 24 24" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="4.5" r="2" /><path d="M5 9h14M12 9v6m0 0-3 6m3-6 3 6" /></g></svg>Примерить
          </a>
        </div>
      </section>

      <!-- 3. Примерка: шторка с видимым швом проезжает по кадру, ярлык текущего кадра розовый -->
      <section id="c3" class="card card--photo wipe" :class="{ vis: wipeVisible }" aria-label="Примерка до покупки">
        <div class="card__media">
          <img :src="dressFeed" width="420" height="896" alt="Платье в ленте магазина" loading="lazy" />
          <img class="card__alt" :src="look104" width="768" height="1376" alt="То же платье, примерка на фигуре" loading="lazy" />
        </div>
        <div class="wipe__seam" aria-hidden="true" />
        <div class="wipe__labels" aria-hidden="true"><span>В ленте</span><span>На тебе</span></div>
        <div class="card__body">
          <h2 class="mega">Примерь <em>до&nbsp;покупки</em></h2>
          <p class="card__line">Одно фото в полный рост, и вещь из ленты на тебе. Число примерок зависит от тарифа.</p>
        </div>
      </section>

      <!-- 4. Шкаф -->
      <section id="c4" class="card card--paper" aria-label="Шкаф">
        <div class="shelf" role="img" aria-label="Вещи из Шкафа без фона: куртка, свитер, платье, футболка, сумки, джинсы, лоферы">
          <img v-for="it in shelf" :key="it.src" :src="it.src" alt="" :style="it.style" loading="lazy" />
        </div>
        <div class="card__body">
          <h2 class="mega">Шкаф <em>в&nbsp;телефоне</em></h2>
          <p class="card__line">Сфотографируй вещь, фон уберём сами. Из вещей собираются образы, а чего не хватает, SWAP подскажет из магазинов.</p>
        </div>
      </section>

      <!-- 6. Стиль -->
      <section id="c6" class="card card--photo" aria-label="Коллаж стиля">
        <div class="card__media"><img :src="collage" width="640" height="960" alt="Коллаж стиля: светлое пальто, кремовые ткани, вечерний город" loading="lazy" /></div>
        <div class="card__body">
          <h2 class="mega">Коллаж <em>твоего стиля</em></h2>
          <p class="card__line">Пара вопросов про цвет и настроение, и готов коллаж. Образы подбираются под твой стиль, есть образ в духе знака.</p>
        </div>
      </section>

      <!-- 7. Без сюрпризов -->
      <section id="c7" class="card card--trust" aria-labelledby="trust-h">
        <div class="trust">
          <h2 id="trust-h" class="mega">Без <em>сюрпризов</em></h2>
          <dl>
            <div>
              <dt>Фото</dt>
              <dd>Фото в полный рост нужно для примерки: оно передаётся сервису примерки и не показывается другим людям. Без фото SWAP соберёт образ из вещей.</dd>
            </div>
            <div>
              <dt>Покупка</dt>
              <dd>«В магазин» открывает сайт магазина. Покупаешь там по цене магазина.</dd>
            </div>
            <div>
              <dt>Цена</dt>
              <dd>
                Приложение бесплатное, есть платные функции: доступ на 30 дней и пакеты примерок. Без них у части функций есть
                лимиты. Автопродления нет, цены видны до оплаты. <RouterLink to="/pricing">Цены SWAP</RouterLink>
              </dd>
            </div>
          </dl>
        </div>
      </section>

      <!-- 8. Скачать. id="download" — адрес финального экрана для /get и старых ссылок. -->
      <section id="download" class="card card--end" aria-labelledby="end-h">
        <div class="end">
          <h2 id="end-h" class="mega">Надеть нечего? <em>Открой SWAP утром.</em></h2>
          <div>
            <RouterLink class="btn btn--main end__cta" :to="GET">Скачать приложение</RouterLink>
            <p class="note">Работает в 31 городе России</p>
          </div>
          <footer class="end__foot">
            <nav class="legal" aria-label="Документы">
              <RouterLink v-for="d in FOOTER_DOC_LIST" :key="d.slug" :to="`/legal/${d.slug}`">{{ d.label }}</RouterLink>
              <RouterLink to="/pricing">Цены</RouterLink>
              <RouterLink to="/delete-account">Удалить аккаунт</RouterLink>
              <span>18+</span>
            </nav>
            <SocialLinks variant="icons" class="end__soc" />
            <p v-for="n in SOCIAL_FOOTNOTES" :key="n" class="end__fn">{{ n }}</p>
            <p class="end__fn">© 2026 SWAPSWAP · Данные хранятся в России, 152-ФЗ</p>
          </footer>
        </div>
      </section>
    </div>

    <nav class="toc" aria-label="Разделы">
      <ol>
        <li v-for="(s, k) in sections" :key="s.id">
          <a :href="`#${s.id}`" :aria-current="k === active ? 'true' : undefined" @click.prevent="go(s.id)">{{ s.label }}</a>
        </li>
      </ol>
    </nav>
  </div>
</template>

<style>
/* Прилипание карточек — на корне документа (класс ставит и снимает HomePage). */
html.feed-snap { scroll-snap-type: y mandatory; scroll-behavior: auto; background: #0f0b0f; }
html.feed-snap body { background: #0f0b0f; }
@media (prefers-reduced-motion: reduce) {
  html.feed-snap { scroll-snap-type: y proximity; }
}
</style>

<style scoped>
.lp {
  --night: #0f0b0f;
  --night-2: #1b141b;
  --line-n: #33272f;
  --ink-n: #f4efe4;
  --muted-n: #c2b3ba;
  --rose: #d2718e;
  --rose-hover: #dd849d;
  --rose-deep: #9b3a57;
  --peach: #f5c6a6;
  --on-rose: #120d12;
  --on-deep: #f0dbe3;
  --glass: rgba(15, 11, 15, 0.5);
  --paper: #f4ebef;
  --paper-ink: #272128;
  --t-card: clamp(30px, 8.8vw, 44px);
  --s1: 8px; --s2: 12px; --s3: 16px; --s4: 24px; --s5: 32px;
  --gutter-l: max(16px, env(safe-area-inset-left, 0px));
  --gutter-r: max(16px, env(safe-area-inset-right, 0px));
  --chrome-h: calc(72px + env(safe-area-inset-top, 0px));
  --bar-h: var(--bar-js, 80px);
  --radius-btn: 13px;
  --ease: cubic-bezier(0.16, 1, 0.3, 1);
  --shade: 0 1px 3px rgba(0, 0, 0, 0.6), 0 1px 12px rgba(0, 0, 0, 0.45);
  background: var(--night);
  color: var(--ink-n);
  font: 400 17px/1.5 var(--font-body);
  color-scheme: dark;
}
.lp a { color: inherit; }
.lp button { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer; }
.lp :focus-visible { outline: 3px solid var(--ink-n); outline-offset: 3px; border-radius: 8px; }
.card--paper :focus-visible { outline-color: var(--paper-ink); }
.lp img { display: block; max-width: 100%; }

.mega { margin: 0; color: inherit; font-family: var(--font-display); font-weight: 800; text-transform: uppercase; letter-spacing: -0.04em; line-height: 0.92; text-wrap: balance; }
.mega em { display: block; font-style: normal; color: var(--peach); }

.btn { display: inline-flex; align-items: center; justify-content: center; min-height: 56px; padding: 0 var(--s4); border-radius: var(--radius-btn); font: 600 17px/1 var(--font-body); text-decoration: none; transition: background-color 180ms var(--ease), transform 180ms var(--ease); }
.lp .btn--main { background: var(--rose); color: var(--on-rose); }
.lp .btn--main:hover { background: var(--rose-hover); }
.btn:active { transform: translateY(1px); }

/* ---------- раскладка ---------- */
.side, .toc { display: none; }
.feed { position: relative; }

/* полоски прогресса, как в сторис */
.progress { position: fixed; top: 0; left: 0; right: 0; z-index: var(--z-sticky); display: flex; gap: 4px; padding: calc(10px + env(safe-area-inset-top, 0px)) var(--gutter-r) 0 var(--gutter-l); pointer-events: none; }
.progress i { flex: 1; height: 3px; border-radius: 2px; background: rgba(244, 239, 228, 0.28); overflow: hidden; }
.progress i::after { content: ""; display: block; height: 100%; background: var(--ink-n); transform: scaleX(0); transform-origin: left; transition: transform 420ms var(--ease); }
.progress i.done::after { transform: scaleX(1); }
.brandbar { position: fixed; top: 0; left: 0; right: 0; z-index: var(--z-sticky); display: flex; align-items: center; padding: calc(22px + env(safe-area-inset-top, 0px)) var(--gutter-r) 0 var(--gutter-l); pointer-events: none; }
.mark { display: inline-block; font: 800 20px/0.84 var(--font-display); letter-spacing: -0.04em; text-decoration: none; text-transform: uppercase; pointer-events: auto; text-shadow: 0 1px 10px rgba(0, 0, 0, 0.35); }
.mark span { display: block; }
.mark span + span { color: var(--rose); padding-left: 0.16em; }
/* хром ленты подстраивается под карточку: на бумаге тёмный, на финале вторая строка персиком */
.on-paper .progress i { background: rgba(39, 33, 40, 0.18); }
.on-paper .progress i::after { background: var(--paper-ink); }
.on-paper .brandbar .mark { color: var(--paper-ink); text-shadow: none; }
.on-paper .brandbar .mark span + span { color: var(--rose-deep); }
.on-end .brandbar .mark span + span { color: var(--peach); }

/* карточка ленты */
/* scroll-margin-top: 0 перебивает общий `section[id]` из base.css (отступ под шапку подстраниц):
   с ним каждая карточка прилипала бы на 84 px ниже верха экрана */
.card { position: relative; height: 100vh; height: 100svh; min-height: 560px; scroll-snap-align: start; scroll-snap-stop: always; scroll-margin-top: 0; overflow: hidden; isolation: isolate; background: var(--night-2); }
.card__media { position: absolute; inset: 0; z-index: -2; }
.card__media img { width: 100%; height: 100%; object-fit: cover; object-position: 50% 12%; }
.card__media .card__alt { position: absolute; inset: 0; }
/* затемнение снизу считается от низа экрана в пикселях: на низком экране подпись не выходит из него */
.card--photo::after {
  content: ""; position: absolute; inset: 0; z-index: -1;
  background:
    linear-gradient(180deg, rgba(15, 11, 15, 0.45) 0, rgba(15, 11, 15, 0) 120px),
    linear-gradient(0deg, rgba(15, 11, 15, 0.92) 0, rgba(15, 11, 15, 0.84) calc(var(--bar-h) + 220px), rgba(15, 11, 15, 0) calc(var(--bar-h) + 420px));
}
.card__body { position: absolute; left: var(--gutter-l); right: 84px; bottom: calc(var(--bar-h) + var(--s4)); display: grid; gap: var(--s2); }
.card:not(:has(.rail)) .card__body { right: var(--gutter-r); }
.tag { justify-self: start; font: 600 13px/1 var(--font-body); padding: 8px 12px; border-radius: 999px; background: var(--glass); box-shadow: inset 0 0 0 1px rgba(244, 239, 228, 0.25); }
.card .mega { font-size: var(--t-card); }
.card__line { margin: 0; max-width: 30ch; font-size: 17px; line-height: 1.45; color: inherit; text-shadow: 0 1px 10px rgba(0, 0, 0, 0.45); }

/* колонка действий справа, как в ленте приложения */
.rail { position: absolute; right: calc(var(--gutter-r) - 4px); bottom: calc(var(--bar-h) + var(--s4)); display: grid; gap: var(--s4); justify-items: center; }
.rail button, .rail a { display: grid; justify-items: center; gap: 4px; min-width: 48px; min-height: 48px; font: 600 13px/1 var(--font-body); text-decoration: none; text-shadow: var(--shade); }
.rail svg { width: 34px; height: 34px; filter: drop-shadow(0 1px 6px rgba(0, 0, 0, 0.5)); transition: transform 240ms var(--ease), color 240ms var(--ease); }
.rail button[aria-pressed="true"] svg { color: var(--rose); transform: scale(1.12); }
.rail .heart path { fill: currentColor; }

.toast { position: absolute; left: 50%; top: 34%; z-index: 3; transform: translate(-50%, 8px); opacity: 0; padding: var(--s2) var(--s4); border-radius: 999px; background: var(--ink-n); color: var(--night); font-weight: 600; font-size: 15px; white-space: nowrap; pointer-events: none; transition: opacity 320ms var(--ease), transform 320ms var(--ease); }
.toast.on { opacity: 1; transform: translate(-50%, 0); }
.swap img { transition: opacity 520ms var(--ease), transform 600ms var(--ease); }
.swap img[aria-hidden="true"] { opacity: 0; transform: scale(1.05); }
/* подсказка на первой карточке: если человек не листает, подпись дважды подаётся вверх */
.card.nudge .card__body, .card.nudge .rail { animation: nudge 1.4s var(--ease) 2; }
@keyframes nudge { 0%, 100% { transform: none; } 35% { transform: translateY(-16px); } }

/* примерка: шторка с видимым швом */
.wipe .card__alt { clip-path: inset(0 0 0 100%); animation: wipe 6s var(--ease) infinite; }
@keyframes wipe { 0%, 22% { clip-path: inset(0 0 0 100%); } 46%, 78% { clip-path: inset(0 0 0 0); } 100% { clip-path: inset(0 0 0 100%); } }
.wipe__seam { position: absolute; inset: 0; z-index: -1; pointer-events: none; transform: translateX(100%); animation: seam 6s var(--ease) infinite; }
.wipe__seam::before { content: ""; position: absolute; top: 0; bottom: 0; left: -1px; width: 2px; background: var(--ink-n); box-shadow: 0 0 12px rgba(0, 0, 0, 0.5); }
@keyframes seam { 0%, 22% { transform: translateX(100%); } 46%, 78% { transform: translateX(0); } 100% { transform: translateX(100%); } }
.wipe__labels { position: absolute; top: var(--chrome-h); left: var(--gutter-l); right: var(--gutter-r); display: flex; justify-content: space-between; z-index: 1; }
.wipe__labels span { font: 700 14px/1 var(--font-body); padding: 9px 12px; border-radius: 999px; background: var(--glass); color: var(--ink-n); animation: lbl-a 6s var(--ease) infinite; }
.wipe__labels span:last-child { animation-name: lbl-b; }
@keyframes lbl-a { 0%, 26%, 96%, 100% { background: var(--rose); color: var(--on-rose); } 34%, 88% { background: var(--glass); color: var(--ink-n); } }
@keyframes lbl-b { 0%, 30%, 86%, 100% { background: var(--glass); color: var(--ink-n); } 42%, 78% { background: var(--rose); color: var(--on-rose); } }
/* за экраном шторка стоит: незачем гонять анимацию, которую никто не видит */
.wipe:not(.vis) .card__alt, .wipe:not(.vis) .wipe__seam, .wipe:not(.vis) .wipe__labels span { animation-play-state: paused; }

/* Шкаф на бумаге */
.card--paper { background: var(--paper); color: var(--paper-ink); }
.card--paper .mega em { color: var(--rose-deep); }
.card--paper .card__line { text-shadow: none; }
.shelf { position: absolute; inset: var(--chrome-h) 0 46% 0; }
.shelf img { position: absolute; height: auto; filter: drop-shadow(0 10px 14px rgba(39, 33, 40, 0.18)); }

/* Нить */
.card--chat { background: var(--night-2); }
.stack { position: absolute; top: var(--chrome-h); left: var(--gutter-l); right: var(--gutter-r); bottom: calc(var(--bar-h) + var(--s4)); display: flex; flex-direction: column; justify-content: flex-end; gap: var(--s5); }
.stack .card__body { position: static; }
.chat { min-height: 0; overflow: hidden; display: flex; flex-direction: column; justify-content: flex-end; gap: var(--s2); }
.bubble { margin: 0; flex: none; max-width: 86%; padding: var(--s3) var(--s4); border-radius: 22px; font-size: 18px; line-height: 1.4; }
.bubble--me { align-self: flex-end; background: var(--rose); color: var(--on-rose); border-bottom-right-radius: 6px; }
.bubble--nit { align-self: flex-start; background: var(--night); box-shadow: inset 0 0 0 1px var(--line-n); border-bottom-left-radius: 6px; }
.who { flex: none; display: flex; align-items: center; gap: var(--s1); font-weight: 600; font-size: 15px; color: var(--muted-n); }
.who b { width: 28px; height: 28px; border-radius: 50%; background: var(--rose-deep); color: var(--ink-n); display: grid; place-items: center; font: 700 14px/1 var(--font-body); }
.chips { flex: none; display: flex; flex-wrap: wrap; gap: var(--s1); }
.chips span { padding: 9px 14px; border-radius: 999px; background: rgba(244, 239, 228, 0.08); color: var(--muted-n); font-size: 15px; }
.card--chat.play .bubble, .card--chat.play .who, .card--chat.play .chips { animation: rise 520ms var(--ease) both; }
.card--chat.play .who { animation-delay: 500ms; }
.card--chat.play .bubble--nit { animation-delay: 900ms; }
.card--chat.play .chips { animation-delay: 1300ms; }
@keyframes rise { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: none; } }

/* Без сюрпризов */
.card--trust { background: var(--night); }
.trust { position: absolute; left: var(--gutter-l); right: var(--gutter-r); top: var(--chrome-h); bottom: calc(var(--bar-h) + var(--s3)); display: grid; align-content: center; gap: var(--s4); }
.trust dl { margin: 0; display: grid; gap: var(--s3); }
.trust dt { font: 700 16px/1.2 var(--font-body); }
.trust dd { margin: 4px 0 0; font-size: 15px; line-height: 1.5; color: var(--muted-n); }
.trust a { color: var(--ink-n); text-underline-offset: 3px; }

/* финал: высота по содержимому, но не меньше экрана — подвал с документами и соцсетями живёт здесь */
.card--end { height: auto; min-height: 100vh; min-height: 100svh; overflow: visible; background: var(--rose-deep); }
.end { min-height: inherit; display: grid; grid-template-rows: auto 1fr auto; align-content: space-between; gap: var(--s4); padding: var(--chrome-h) var(--gutter-r) calc(var(--s4) + env(safe-area-inset-bottom, 0px)) var(--gutter-l); }
.end .mega { font-size: clamp(38px, 11vw, 56px); }
.end > div { align-self: end; }
.lp .end__cta { width: 100%; background: var(--ink-n); color: var(--night); }
.lp .end__cta:hover { background: #fff; }
.note { margin: var(--s2) 0 0; font-size: 14px; color: var(--on-deep); }
.end__foot { display: grid; gap: var(--s2); padding-top: var(--s4); }
.end__soc { --ink: var(--ink-n); --line: rgba(244, 239, 228, 0.3); --primary-deep: var(--peach); }
.end__fn { margin: 0; font-size: 12px; line-height: 1.45; color: var(--on-deep); }
.legal { display: flex; flex-wrap: wrap; column-gap: 16px; font-size: 13px; color: var(--on-deep); }
.legal a, .legal span { padding: 8px 0; }
.legal a { text-underline-offset: 3px; }

/* нижняя кнопка, как таб-бар */
.bar { position: fixed; left: 0; right: 0; bottom: 0; z-index: var(--z-sticky); padding: var(--s2) var(--gutter-r) calc(var(--s2) + env(safe-area-inset-bottom, 0px)) var(--gutter-l); background: linear-gradient(180deg, rgba(15, 11, 15, 0) 0%, rgba(15, 11, 15, 0.9) 40%); transition: transform 320ms var(--ease), opacity 320ms var(--ease); }
.bar .btn { width: 100%; }
.bar.off { transform: translateY(110%); opacity: 0; visibility: hidden; }
.on-paper .bar { background: linear-gradient(180deg, rgba(244, 235, 239, 0) 0%, rgba(244, 235, 239, 0.92) 40%); }

@media (max-width: 1099px) and (max-height: 700px) {
  .lp { --t-card: clamp(28px, 8vw, 36px); }
  .card__line { font-size: 16px; }
  .shelf { bottom: 50%; }
  .bubble { font-size: 16px; padding: var(--s2) var(--s3); }
  .chips { display: none; }
  .stack { gap: var(--s4); }
  .chat { -webkit-mask-image: linear-gradient(transparent, #000 20px); mask-image: linear-gradient(transparent, #000 20px); }
}
@media (min-width: 1100px) {
  .lp { --t-card: 40px; --bar-h: 0px; display: grid; grid-template-columns: minmax(400px, 1fr) 460px minmax(220px, 0.6fr); }
  .side { display: flex; flex-direction: column; justify-content: space-between; gap: var(--s4); position: sticky; top: 0; height: 100vh; padding: 40px 48px 32px max(40px, env(safe-area-inset-left, 0px)); }
  .side .mark { align-self: flex-start; font-size: 28px; text-shadow: none; }
  .side .mega { font-size: clamp(36px, 3.3vw, 72px); max-width: 9ch; }
  .side__lead { margin: var(--s4) 0; max-width: 30ch; font-size: 20px; line-height: 1.45; color: var(--muted-n); }
  .side__qr { flex-direction: row; gap: var(--s4); text-align: left; color: var(--muted-n); font-size: 15px; max-width: 26rem; }
  .side__qr :deep(.qr__plate) { width: 8.5rem; }
  .side__qr :deep(.qr__caption) { max-width: 18ch; }
  .side .legal { color: var(--muted-n); }
  .feed { grid-column: 2; }
  .card { height: 100vh; border-inline: 1px solid var(--line-n); }
  .progress, .brandbar { position: sticky; }
  .brandbar .mark { visibility: hidden; }
  .bar { display: none; }
  .card__body, .rail { bottom: var(--s5); }
  .stack { bottom: var(--s5); }
  .c1-title, .c1-line { display: none; }
  /* на десктопе установка — QR в панели слева, финальная карточка без кнопки и подвала */
  .end > div > .end__cta, .end__foot { display: none; }
  .toc { grid-column: 3; grid-row: 1; display: flex; flex-direction: column; justify-content: center; position: sticky; top: 0; height: 100vh; padding: 40px 32px 40px 40px; }
  .toc ol { margin: 0; padding: 0; list-style: none; display: grid; gap: 2px; }
  .toc a { display: flex; align-items: center; gap: var(--s2); min-height: 40px; font-size: 15px; font-weight: 500; color: var(--muted-n); text-decoration: none; transition: color 200ms var(--ease); }
  .toc a::before { content: ""; width: 8px; height: 8px; border-radius: 50%; background: var(--line-n); transition: background-color 200ms var(--ease), transform 200ms var(--ease); }
  .toc a:hover { color: var(--ink-n); }
  .toc a[aria-current="true"] { color: var(--ink-n); font-weight: 600; }
  .toc a[aria-current="true"]::before { background: var(--rose); transform: scale(1.25); }
}
/* на десктопе QR — единственный путь установки: на низком экране он меньше, но не пропадает */
@media (min-width: 1100px) and (max-height: 800px) {
  .side { padding-block: 28px 20px; }
  .side__qr :deep(.qr__plate) { width: 7rem; }
  .side__lead { margin: var(--s3) 0; font-size: 18px; }
}
@media (prefers-reduced-motion: reduce) {
  .wipe .card__alt { animation: none; clip-path: inset(0 0 0 50%); }
  .wipe__seam { animation: none; transform: translateX(50%); }
  .wipe__labels span { animation: none; }
  .card--chat.play .bubble, .card--chat.play .who, .card--chat.play .chips, .card.nudge .card__body, .card.nudge .rail { animation: none; }
  .swap img, .toast, .bar, .progress i::after, .rail svg, .btn { transition: none; }
}
</style>
