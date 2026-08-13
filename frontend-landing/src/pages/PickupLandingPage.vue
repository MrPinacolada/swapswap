<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import LegalModal from '../components/LegalModal.vue'
import PickupRequestForm from '../components/PickupRequestForm.vue'
import { MERCHANT } from '../lib/merchant'
import { useLegalModal } from '../lib/useLegalModal'
import { useReveal } from '../lib/useReveal'

/**
 * /zaberem — посадочная под платный трафик (Яндекс.Директ) на услугу «Заберём и выложим сами».
 *
 * ПОЧЕМУ ОТДЕЛЬНЫЙ МАРШРУТ, А НЕ ЯКОРЬ НА ГЛАВНОЙ. Человек из объявления «вывезем ненужные
 * вещи» приходит с другой задачей, чем человек, который ищет приложение. На главной его
 * встречает фикс-док «Скачать приложение» — второй призыв, который забирает самые дорогие
 * клики и уводит с оплаченного действия. Здесь на странице ровно одно целевое действие.
 *
 * ПОЧЕМУ НЕ ОТДЕЛЬНЫЙ ДОМЕН. Весь юридический контур услуги (Политика, оферта, правила)
 * раздаётся бэком и привязан к swapswap.ru. Второй домен = вторая копия юр-текстов, которая
 * разъедется на первой же правке.
 *
 * ФОРМА ТА ЖЕ. PickupRequestForm — общий компонент с модалкой на главной: один контракт,
 * один honeypot, один анти-бот-тайминг, одна цель аналитики `pickup_request` (на неё
 * оптимизируется кампания). Копия формы означала бы, что правка на бэке чинит только половину
 * входов.
 *
 * РЕШЕНИЯ ВЛАДЕЛЬЦА 2026-08-05:
 *  • мощность не ограничиваем («потянем всё, что есть») — счётчика открытых заявок и мягкого
 *    потолка на странице нет;
 *  • реквизиты исполнителя показываем, но тихо — подвал страницы, вторичная ступень;
 *  • про непринятые вещи пишем «в фонд» БЕЗ имени: имя фонда в рекламе требует его
 *    письменного согласия;
 *  • Instagram прячем на этой странице (SiteFooter) — ссылка на ресурс Meta на рекламируемой
 *    посадочной ломает модерацию РФ-площадок.
 *
 * Юр-документы владелец править запретил, поэтому страница не ссылается на разделы Политики
 * по номерам и не обещает того, чего в документах нет: формулировка про аккаунт SWAP взята
 * ДОСЛОВНО из уже согласованной секции главной (PickupSection).
 */
const { activeSlug } = useLegalModal()

useReveal()

// Оба списка — дословный текст владельца (2026-08-05). Не переписывать «для складности»:
// это перечень того, за чем реально едет машина, и каждая строка тут решает, будет выезд
// впустую или нет. Домашний текстиль стоит в «не подойдёт» намеренно и назван явно —
// умолчанием человек с двумя пакетами полотенец узнал бы об этом только у двери.
const ACCEPT = [
  'Одежду и обувь, которые пылятся без дела',
  'Верхнюю одежду: куртки, пальто, пуховики',
  'Сумки, ремни, шарфы, украшения',
  'Детскую одежду и игрушки',
]

const DECLINE = [
  'Рваное и грязное',
  'Бельё и носки, даже новые',
  'Постельное, полотенца, пледы',
  'Мебель, технику, посуду',
]

// Заголовки шагов — глаголами, а не «Заявка · Звонок · Приезд». Отглагольные существительные
// в такой тройке читаются как бланк в МФЦ, и заодно прячут главное: одно действие тут твоё,
// два наших. Лица в заголовках это показывают без единого слова пояснения.
const STEPS = [
  {
    t: 'Оставляешь заявку',
    d: 'Имя, телефон и сколько примерно вещей. Минута, и никакой регистрации.',
  },
  { t: 'Перезваниваем', d: 'Выберешь день, который тебе удобен.' },
  { t: 'Приезжаем', d: 'Забираем пакеты у двери. Дальше всё сделаем сами.' },
]

// Вопросы ровно те, на которых человек из объявления разворачивается. Про гигиену и встречи
// здесь не спрашивают — это вопросы к приложению, они живут на главной.
//
// `more` — необязательная ссылка ПОД ответом. Нужна там, где ответ упирается в приложение:
// человеку не из Казани мы помочь выездом не можем, и без ссылки он просто уходит. В сам
// текст ответа ссылку не вшить — тот же текст уезжает в FAQPage-разметку, где нужен plain text.
const FAQ: { q: string; a: string; more?: { hash: string; label: string } }[] = [
  {
    q: 'Это точно бесплатно?',
    a: 'Да. Ни за выезд, ни за вывоз денег не берём и потом не предложим доплатить. Вещи ты отдаёшь даром - мы их даром и передаём дальше.',
  },
  {
    q: 'Сколько нужно вещей?',
    a: 'От одного пакета - хоть того, что месяц стоит в коридоре. Если вещей много, отметь это в заявке: приедем на машине и заберём всё за раз.',
  },
  {
    q: 'Надо стирать и гладить?',
    a: 'Постирать - да, это единственная просьба: грязную вещь новый хозяин не заберёт. Гладить и складывать аккуратно не нужно.',
  },
  {
    q: 'Я не в Казани',
    a: 'Пока приезжаем только по Казани. В другом городе вещи можно выложить в приложении SWAPSWAP самостоятельно - пара фото, остальное оно сделает само.',
    more: { hash: '#download', label: 'Скачать приложение' },
  },
  {
    q: 'А если я передумаю?',
    a: 'Скажи на созвоне или напиши на support@swapswap.ru - отменим без вопросов и уточнений.',
  },
]

// FAQPage-разметка из ТОГО ЖЕ массива, что рендерится на странице: поисковики требуют
// зеркальности разметки и видимого текста, а единый источник исключает рассинхрон.
// Снимаем при уходе с маршрута — иначе на главной оказалось бы два FAQPage разом.
let ld: HTMLScriptElement | null = null
onMounted(() => {
  ld = document.createElement('script')
  ld.type = 'application/ld+json'
  ld.textContent = JSON.stringify({
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: FAQ.map((f) => ({
      '@type': 'Question',
      name: f.q,
      acceptedAnswer: { '@type': 'Answer', text: f.a },
    })),
  })
  document.head.appendChild(ld)
})
onUnmounted(() => ld?.remove())
</script>

<template>
  <div class="zb">
    <div class="container">
      <!-- Верхний экран. На десктопе оффер и форма стоят рядом: заявку видно без скролла.
           На мобиле между ними вклинивается «что подойдёт» — там форма всё равно уезжает под
           сгиб, и лучше человек дойдёт до неё, уже зная, повезём мы его вещи или нет. -->
      <div class="zb__top">
        <header class="zb__intro reveal">
          <h1 class="zb__h1">Заберём вещи, которые жалко выбросить</h1>
          <p class="zb__lead">
            Приедем к тебе домой, увезём одежду и сами найдём ей новых хозяев. Нужно только
            собрать пакет и открыть дверь.
          </p>
          <ul class="zb__facts">
            <li>Бесплатно</li>
            <li>Казань</li>
            <li>Время выбираешь ты</li>
          </ul>
        </header>

        <section class="zb__sort reveal" aria-labelledby="zb-sort">
          <h2 id="zb-sort" class="zb__h2">Что подойдёт, а что нет</h2>
          <div class="zb__cols">
            <div class="zb__col">
              <h3 class="zb__colH">Заберём</h3>
              <ul class="zb__list zb__list--yes">
                <li v-for="a in ACCEPT" :key="a">{{ a }}</li>
              </ul>
            </div>
            <div class="zb__col">
              <h3 class="zb__colH">Не подойдёт</h3>
              <ul class="zb__list zb__list--no">
                <li v-for="d in DECLINE" :key="d">{{ d }}</li>
              </ul>
            </div>
          </div>
          <p class="zb__hint">
            Сомневаешься? Оставляй заявку. Разберёмся на созвоне, вслепую мы ничего не увозим.
          </p>
        </section>

        <!-- Единственный «предмет» на странице: всё остальное набрано прямо по бумаге, поэтому
             поднятый лист однозначно читается как то, ради чего сюда пришли. -->
        <div id="zayavka" class="zb__formcol">
          <div class="zb__sheet reveal">
            <h2 class="zb__formH">Оставить заявку</h2>
            <!-- source="landing": шлёт `pickup_request_zaberem` в дополнение к общей цели —
                 на неё оптимизируется кампания в Директе. -->
            <PickupRequestForm source="landing" />
          </div>
        </div>
      </div>
    </div>

    <!-- Три шага — настоящая последовательность, и цифра тут единственный элемент, который
         действительно что-то сообщает. Рельс с точками, стоявший здесь до этого, был чистой
         декорацией: линия не показывала ни порядка, ни прогресса, а на широком экране ещё и
         уходила вправо за последний шаг, обещая четвёртый (owner 2026-08-05, дважды).
         Дека на главной набрана иначе — гигантские полупрозрачные 01-04 ПОДЛОЖКОЙ под
         наклонными карточками; здесь цифра стоит в потоке и работает нумерацией, а не фоном. -->
    <section class="zb__how" aria-labelledby="zb-how">
      <div class="container">
        <h2 id="zb-how" class="zb__h2 zb__h2--wide reveal">Как это устроено</h2>
        <ol class="zb__rail">
          <li v-for="(s, i) in STEPS" :key="s.t" class="zb__step reveal">
            <!-- aria-hidden: порядок уже несёт сам <ol>, иначе скринридер прочтёт «один один». -->
            <span class="zb__stepN display" aria-hidden="true">{{ i + 1 }}</span>
            <h3 class="zb__stepT">{{ s.t }}</h3>
            <p class="zb__stepD">{{ s.d }}</p>
          </li>
        </ol>
      </div>
    </section>

    <!-- Единственный цветной блок страницы: ответ на вопрос, ради которого человек и искал,
         «а куда это всё денется».
         Про баллы здесь НЕ пишем (owner 2026-08-05). На главной оговорка «баллов за эти вещи
         не будет» стоит перед кнопкой, и там она обязана быть: соседняя секция только что
         объяснила правило «баллы приходят, когда отдаёшь», и это исключение из него. Сюда
         человек приезжает из объявления «вывезем ненужные вещи», про приложение и его валюту
         он не знает вообще ничего — оговорка отвечала бы на вопрос, которого у него нет, и
         вводила бы единицу, которую тут же нужно объяснять. -->
    <section class="zb__band" aria-labelledby="zb-band">
      <div class="container zb__bandIn">
        <h2 id="zb-band" class="zb__bandH reveal">Вещи не поедут на свалку</h2>
        <p class="zb__bandT reveal">
          Разбираем, фотографируем и ставим в ленту SWAPSWAP: это
          <RouterLink :to="{ path: '/', hash: '#download' }" class="zb__bandLink"
            >приложение, где вещи отдают даром</RouterLink
          >. Дальше их забирают люди из твоего района, из той же Казани. Что для ленты не годится,
          увезём в фонд.
        </p>
      </div>
    </section>

    <section class="zb__faq" aria-labelledby="zb-faq">
      <div class="container zb__faqIn">
        <h2 id="zb-faq" class="zb__h2 zb__h2--wide reveal">Что обычно спрашивают</h2>
        <div class="zb__qas">
          <details v-for="(f, i) in FAQ" :key="i" class="qa reveal" :open="i === 0">
            <summary class="qa__q">
              <span>{{ f.q }}</span>
              <span class="qa__mark" aria-hidden="true"></span>
            </summary>
            <p class="qa__a">{{ f.a }}</p>
            <p v-if="f.more" class="qa__more">
              <RouterLink :to="{ path: '/', hash: f.more.hash }">{{ f.more.label }} →</RouterLink>
            </p>
          </details>
        </div>

        <!-- Возврат к форме после чтения: на мобиле она к этому моменту в четырёх экранах выше. -->
        <!-- Голый <a href="#...">, а НЕ RouterLink с хэшем. RouterLink здесь означал бы
             навигацию, а на каждой навигации afterEach досылает в Метрику просмотр страницы:
             человек, который просто прокрутился к форме, переставал бы считаться отказом. На
             посадочной, качество которой мы меряем по этим же цифрам, такая накрутка дороже
             любого удобства. Плавность даёт `scroll-behavior` в base.css, отступ под
             фикс-шапку — `scroll-margin-top` у .zb__formcol. -->
        <p class="zb__again reveal">
          <a href="#zayavka" class="btn btn--primary">Оставить заявку</a>
        </p>

        <footer class="zb__req reveal">
          <p>
            Услугу оказывает {{ MERCHANT.shortName }} · ОГРНИП {{ MERCHANT.ogrnip }} · ИНН
            {{ MERCHANT.inn }} ·
            <a :href="`mailto:${MERCHANT.email}`">{{ MERCHANT.email }}</a>
          </p>
          <p>
            <RouterLink to="/legal/privacy">Политика конфиденциальности</RouterLink> ·
            <RouterLink to="/legal/tos">Пользовательское соглашение</RouterLink> ·
            <RouterLink :to="{ path: '/', hash: '#download' }">Скачать приложение</RouterLink>
          </p>
        </footer>
      </div>
    </section>

    <LegalModal v-model:slug="activeSlug" />
  </div>
</template>

<style scoped>
.zb {
  /* Шапка фиксированная (68px) — без компенсации заголовок уезжает под неё. */
  padding-top: calc(68px + clamp(1.4rem, 4vw, 2.6rem));
}

/* ── верхний экран ─────────────────────────────────────────────────────────────────────── */

.zb__top {
  display: grid;
  gap: clamp(2rem, 5vw, 2.6rem);
}

.zb__h1 {
  /* Ниже общего --step-4: там потолок 5rem рассчитан на hero главной, где заголовок один на
     весь экран. Здесь рядом стоит форма, и Unbounded 800 крупнее 3rem начинает спорить с ней
     за роль главного объекта — при 37 знаках заголовка это ещё и четвёртая строка. */
  font-size: clamp(2rem, 1.3rem + 2.5vw, 3rem);
  max-width: 16ch;
}
.zb__lead {
  margin-top: clamp(0.9rem, 2.5vw, 1.2rem);
  font-size: var(--step-1);
  color: var(--muted);
  max-width: 40ch;
}
.zb__facts {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-top: clamp(1.1rem, 3vw, 1.4rem);
  padding: 0;
  list-style: none;
}
.zb__facts li {
  padding: 0.4em 0.85em;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  color: var(--ink);
  font-size: var(--step--1);
  font-weight: 600;
  line-height: 1.2;
}

.zb__h2 {
  font-size: var(--step-2);
}
/* На ступень ниже h1 страницы. На --step-3 секционные заголовки почти сравнивались с ним по
   кеглю, и иерархии не читалось вовсе (owner 2026-08-05: «степер кривой»). */
.zb__h2--wide {
  font-size: var(--step-2);
  margin-bottom: clamp(1.6rem, 4vw, 2.4rem);
}

.zb__cols {
  display: grid;
  gap: clamp(1.2rem, 3vw, 2rem);
  margin-top: clamp(1rem, 2.5vw, 1.4rem);
}
@media (min-width: 520px) {
  .zb__cols {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
/* Волосяная линия сверху — полная ширина колонки. Цветной борт сбоку сюда не вернуть:
   это декоративная полоса, которая притворяется смыслом. */
.zb__col {
  border-top: 1px solid var(--line);
  padding-top: 0.9rem;
}
.zb__colH {
  font-size: var(--step-0);
  font-weight: 700;
  margin-bottom: 0.6rem;
}
.zb__list {
  display: grid;
  gap: 0.45rem;
  padding: 0;
  list-style: none;
  color: var(--muted);
  font-size: var(--step--1);
}
.zb__list li {
  position: relative;
  padding-left: 1.5rem;
}
.zb__list li::before {
  position: absolute;
  left: 0;
  font-weight: 700;
}
/* Зелёный — семантика «отдаю» по DESIGN.md, и вся страница ровно про это. */
.zb__list--yes li::before {
  content: '✓';
  color: var(--give-deep);
}
.zb__list--no li::before {
  content: '—';
  color: var(--muted);
}
.zb__hint {
  margin-top: clamp(1rem, 2.5vw, 1.3rem);
  color: var(--ink);
  font-size: var(--step--1);
  max-width: 52ch;
}

/* Отступ под фиксированную шапку для ВСЕХ якорей страницы, а не только для формы.
   Правило `section[id]` из base.css сюда не достаёт: у нас id висят на заголовках, а секции
   ссылаются на них через aria-labelledby. Без этого быстрая ссылка объявления из Директа
   («Как это устроено») прокручивала бы заголовок ровно под шапку — на экране его нет. */
.zb [id] {
  scroll-margin-top: 84px;
}
.zb__sheet {
  padding: clamp(1.3rem, 4vw, 1.9rem);
  background: var(--surface);
  border-radius: var(--r-xl);
  box-shadow: var(--shadow-float);
}
/* Заголовок листа держится на ступень ниже секционных: это подпись к форме, а не третий
   заголовок, спорящий с h1 страницы за внимание (owner 2026-08-05). */
.zb__formH {
  margin-bottom: 0.9rem;
  font-size: var(--step-1);
}

/* Десктоп: оффер и «что подойдёт» слева, форма — правой колонкой во всю высоту блока.
   На мобиле раскладка одноколоночная и порядок берётся из DOM (оффер → сортировка → форма). */
@media (min-width: 940px) {
  .zb__top {
    grid-template-columns: minmax(0, 1.08fr) minmax(370px, 0.92fr);
    align-items: start;
    column-gap: clamp(2.4rem, 5vw, 4.5rem);
    row-gap: clamp(2.2rem, 5vw, 3rem);
  }
  .zb__intro,
  .zb__sort {
    grid-column: 1;
  }
  .zb__formcol {
    grid-column: 2;
    grid-row: 1 / span 2;
  }
}

/* ── шаги ──────────────────────────────────────────────────────────────────────────────── */

.zb__how {
  padding-block: clamp(3rem, 8vw, 5.5rem);
}
.zb__rail {
  display: grid;
  gap: clamp(1.6rem, 4vw, 2.2rem);
  padding: 0;
  margin: 0;
  list-style: none;
}
/* Цифра крупная и в display-шрифте: DESIGN.md держит Unbounded «только под вордмарк и
   мега-слова», и крупное число — ровно тот случай. Она же единственный маркер порядка,
   поэтому набрана контрастным брендовым тоном (~5:1 на бумаге), а не полупрозрачной
   подложкой: подложку глаз пропускает, и секция снова становится тремя абзацами. */
.zb__stepN {
  display: block;
  font-size: clamp(1.9rem, 1.2rem + 2.2vw, 2.6rem);
  line-height: 1;
  color: var(--primary);
  margin-bottom: 0.55rem;
}
.zb__stepT {
  font-size: var(--step-1);
  margin-bottom: 0.35rem;
}
.zb__stepD {
  color: var(--muted);
  max-width: 40ch;
}
@media (min-width: 720px) {
  .zb__rail {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    column-gap: clamp(1.8rem, 4vw, 3rem);
  }
}

/* ── цветной блок ──────────────────────────────────────────────────────────────────────── */

.zb__band {
  background: var(--primary-deep);
  color: var(--on-deep);
  padding-block: clamp(3rem, 8vw, 5rem);
}
.zb__bandIn {
  display: grid;
  gap: clamp(0.9rem, 2.5vw, 1.2rem);
}
.zb__bandH {
  color: var(--on-deep);
  font-size: var(--step-2);
  max-width: 16ch;
}
.zb__bandT {
  color: var(--on-deep-muted);
  font-size: var(--step-1);
  max-width: 46ch;
}
/* Ссылка на глубокой розе: базовый --primary-deep из base.css здесь слился бы с фоном.
   Берём основной светлый тон полосы — он и контрастнее окружающего текста, что для ссылки
   как раз и нужно. */
.zb__bandLink {
  color: var(--on-deep);
  text-decoration-color: color-mix(in srgb, var(--on-deep) 55%, transparent);
}
.zb__bandLink:hover {
  text-decoration-color: var(--on-deep);
}
/* Заголовок слева, текст справа — тот же приём, что у шапки «Как это работает» на главной.
   Одной колонкой на широком экране правая половина полосы оставалась пустой, и цветной блок
   читался как недоделанный (owner 2026-08-05). */
@media (min-width: 900px) {
  .zb__bandIn {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    align-items: start;
    column-gap: clamp(2.4rem, 5vw, 4rem);
  }
  .zb__bandT {
    justify-self: end;
  }
}

/* ── вопросы + подвал страницы ─────────────────────────────────────────────────────────── */

.zb__faq {
  padding-block: clamp(3rem, 8vw, 5.5rem);
}
.zb__faqIn {
  max-width: 820px;
}
.zb__qas {
  display: grid;
  gap: 0.7rem;
}
.qa {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  padding: 0.3rem 1.4rem;
}
.qa[open] {
  box-shadow: var(--shadow-card);
}
.qa__q {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  padding: 1.05rem 0;
  font-family: var(--font-display);
  font-weight: 700;
  font-size: clamp(1.05rem, 0.95rem + 0.5vw, 1.35rem);
  letter-spacing: -0.01em;
  cursor: pointer;
  list-style: none;
}
.qa__q::-webkit-details-marker {
  display: none;
}
.qa__mark {
  flex: none;
  position: relative;
  width: 18px;
  height: 18px;
}
.qa__mark::before,
.qa__mark::after {
  content: '';
  position: absolute;
  background: var(--accent-deep);
  border-radius: 2px;
  inset: 0;
  margin: auto;
}
.qa__mark::before {
  width: 100%;
  height: 2px;
}
.qa__mark::after {
  width: 2px;
  height: 100%;
  transition: transform var(--dur-2) var(--ease-out);
}
.qa[open] .qa__mark::after {
  transform: scaleY(0);
}
.qa__a {
  padding: 0 0 0.4rem;
  color: var(--muted);
  max-width: 60ch;
}
/* Ссылка «выхода» из ответа — отдельной строкой и с полноценной высотой касания: это
   единственный путь дальше для человека, которому мы выездом помочь не можем. */
.qa__more {
  display: flex;
  align-items: center;
  min-height: 44px;
  padding-bottom: 0.5rem;
  font-size: var(--step--1);
  font-weight: 600;
}

.zb__again {
  margin-top: clamp(1.8rem, 4vw, 2.4rem);
}
.zb__again .btn {
  text-decoration: none;
}

/* Реквизиты видны, но не спорят с формой: вторичная ступень, приглушённый тон (owner). */
.zb__req {
  margin-top: clamp(2.4rem, 6vw, 3.4rem);
  padding-top: clamp(1.1rem, 3vw, 1.4rem);
  border-top: 1px solid var(--line);
  display: grid;
  gap: 0.4rem;
  color: var(--muted);
  font-size: var(--step--1);
  line-height: 1.6;
}

@media (prefers-reduced-motion: reduce) {
  .qa__mark::after {
    transition: none;
  }
}
</style>
