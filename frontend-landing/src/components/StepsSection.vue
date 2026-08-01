<script setup lang="ts">
import MarkerText from "./MarkerText.vue";

type Tag = { t: string; c: "give" | "take" | "skip" };
// humanizer-ru 2026-07-17: «Алгоритм распознаёт…» убран (лид выше сознательно без агента —
// «цена уже стоит»). Типографика прямо в данных: неразрывный дефис U+2011 в «вот‑вот»,
// NBSP после однобуквенных предлогов/союзов — колонка узкая, висячие «В»/«с»/«и» ловились глазом.
// Owner 2026-07-19: порядок и тексты степов - его, из Telegram-драфта (тире нормализованы
// под конвенцию файла « - »). «20 баллов на старте» = D-01 (альфа-бонус 20, owner-directed,
// коммит e782751) — обязано совпадать с `signup_bonus_points` в backend/app/core/config.py и с
// кошельком PointsSection на этой же странице. Уже расходилось: здесь и в кошельке стояло 30
// после того, как конфиг ушёл на 20 (owner заметил 2026-07-31).
const steps: { n: string; title: string; text: string; tags: Tag[] }[] = [
  {
    n: "01",
    title: "Выбери, что нравится",
    text: "Свайпай карточки, пока не найдёшь то, что понравится",
    tags: [
      { t: "← мимо", c: "skip" },
      { t: "→ беру", c: "take" },
    ],
  },
  {
    n: "02",
    title: "Договорись о встрече",
    text: "После подтверждения заявки - договариваетесь, где удобно встретиться",
    tags: [{ t: "✓ из рук в руки", c: "give" }],
  },
  {
    n: "03",
    title: "Обменяй за баллы",
    text: "20 баллов дарим на старте - первую вещь берёшь сразу. Списываются при встрече, когда вещь уже у тебя",
    tags: [{ t: "− баллы", c: "take" }],
  },
  {
    n: "04",
    title: "Выложи хорошее",
    text: "Топ, который не знаешь, с чем носить. Пара фото - и он в ленте. Баллы придут, когда вещь заберут",
    tags: [{ t: "↑ выложить", c: "give" }],
  },
];
</script>

<template>
  <section id="how" class="section how">
    <div class="container">
      <header class="how__head reveal">
        <!-- Итерации owner 2026-07-17 (носит соседка → нашла хозяйку → живёт заново → это):
             humanizer-ru — «живёт заново» = рекламная персонификация, живой человек говорит
             конкретикой времени. «Ушло» — так реально говорят о вещах («кофта ушла за вечер»). -->
        <h2 class="how__title">
          То, что висело два года - <MarkerText>найдёт новую хозяйку</MarkerText>
        </h2>
        <!-- Owner 2026-07-17: без «нейронки»/«алгоритма» — вопрос «кто ставит цену?» закрывает
             ПРАВИЛО (категория+состояние, D-02 честно), а не агент. «Начислит баллы» убрано:
             начисление — после передачи, при загрузке ставится ЦЕНА (экономика §4 п.4). -->
        <!-- humanizer-ru 2026-07-17: «торг» звучал дважды (тройка + панч) — оставлен один панч;
             «цена единая по категории» = язык оферты → «уже стоит цена» (глагол, тот же факт D-02). -->
        <!-- Ручные <br> убраны вместе с переездом в правую колонну: они были подогнаны под
             центрированную строку в 52ch и в узкой колонне рвали текст в лохмотья. -->
        <p class="lead how__lead">
          Никаких объявлений и&nbsp;«актуально?» в&nbsp;личке. Баллы за каждую вещь приложение
          считает само — по категории и&nbsp;состоянию, торговаться не&nbsp;о&nbsp;чем.
          А&nbsp;кому уедет твоя одежда - решаешь ты.
        </p>
      </header>
      <ol class="deck reveal">
        <li v-for="s in steps" :key="s.n" class="card">
          <span class="card__n display" aria-hidden="true">{{ s.n }}</span>
          <div class="card__tags">
            <span
              v-for="(tag, i) in s.tags"
              :key="i"
              class="tag"
              :class="`tag--${tag.c}`"
              >{{ tag.t }}</span
            >
          </div>
          <h3 class="card__title">{{ s.title }}</h3>
          <p class="card__text">{{ s.text }}</p>
        </li>
      </ol>
    </div>
  </section>
</template>

<style scoped>
/* Owner 2026-07-30: шапка снова в две колонны — заголовок влево, лид вправо. Прежняя причина
   отказа (2026-07-17: лид резался на средних ширинах) снята тем, что колонны включаются только
   с 920px — там же, где дека встаёт в 4 карточки; ниже это по-прежнему центрированная стопка. */
.how__head {
  display: grid;
  justify-items: center;
  text-align: center;
  gap: clamp(0.9rem, 2.5vw, 1.6rem);
  margin-bottom: clamp(2.2rem, 5vw, 3.4rem);
}
.how__title {
  font-size: var(--step-3);
  max-width: 20ch;
  text-wrap: balance;
}
.how__lead {
  max-width: 52ch;
  text-wrap: pretty;
}
/* Кегли разведены только в двухколонном режиме (owner 2026-07-30: «слева крупнее, справа мельче»)
   — в мобильной стопке заголовок остаётся на общей для страницы ступени step-3, чтобы не спорить
   с остальными секциями. Низы колонок выровнены (align-items: end): у левой и правой разный кегль,
   и общая нижняя полка держит их вместе надёжнее, чем совпадение верхних краёв. */
@media (min-width: 920px) {
  .how__head {
    /* Левая колонна шире: кегль заголовка подобран так, чтобы он держался в ДВЕ строки и
       «- найдёт новую хозяйку» целиком лежало на второй — тогда маркер рисует одну полосу.
       В четыре строки (узкая колонна + крупный кегль) розовая заливка разъезжалась на два
       ряда и читалась как клякса. */
    grid-template-columns: 1.25fr 0.75fr;
    align-items: start;
    justify-items: stretch;
    text-align: left;
    gap: clamp(2rem, 5vw, 4rem);
  }
  .how__title {
    font-size: clamp(2.4rem, 1.44rem + 1.67vw, 2.9rem);
    max-width: none; /* границу ставит колонна — 18ch ломали бы вторую строку */
    letter-spacing: -0.025em;
  }
  /* Лид прижат к правому краю контейнера, но набор остаётся флаговым слева — правый флаг
     на пяти строках читается заметно хуже. padding-top сажает его первую строку ближе к
     базовой линии заголовка (у разных кеглей верхние края не совпадают оптически). */
  .how__lead {
    justify-self: end;
    max-width: 38ch;
    font-size: var(--step-0);
    line-height: 1.6;
    padding-top: 0.5rem;
  }
}

/* Four swipe cards on one row at desktop; 2×2 on tablet, stacked on phone. */
.deck {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: clamp(0.7rem, 1.5vw, 1.1rem);
  grid-template-columns: 1fr;
}
@media (min-width: 560px) {
  .deck {
    grid-template-columns: repeat(2, 1fr);
  }
}
@media (min-width: 920px) {
  .deck {
    grid-template-columns: repeat(4, 1fr);
  }
}

/* Each step is a swipe card: a touch of tilt for life, straightens + lifts on hover. */
.card {
  position: relative;
  isolation: isolate;
  overflow: clip;
  background: var(--surface);
  border-radius: var(--r-lg);
  padding: clamp(1.3rem, 3vw, 1.7rem);
  box-shadow: var(--shadow-card);
  transform: rotate(var(--rot, 0deg));
  transform-origin: center bottom;
  transition:
    transform var(--dur-2) var(--ease-out),
    box-shadow var(--dur-2) var(--ease-out);
}
.card:nth-child(1) {
  --rot: -1.5deg;
}
.card:nth-child(2) {
  --rot: 1.3deg;
}
.card:nth-child(3) {
  --rot: -1deg;
}
.card:nth-child(4) {
  --rot: 1.6deg;
}
.card:hover,
.card:focus-within {
  transform: rotate(0deg) translateY(-6px);
  box-shadow: var(--shadow-float);
}

.card__n {
  position: absolute;
  right: 0.7rem;
  bottom: 0.15rem;
  z-index: -1;
  font-size: clamp(2.6rem, 7vw, 3.8rem);
  line-height: 1;
  color: color-mix(in srgb, var(--primary-soft) 18%, transparent);
  pointer-events: none;
}
.card__tags {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin-bottom: 1rem;
}
.tag {
  font-size: var(--step--1);
  font-weight: 700;
  line-height: 1;
  padding: 0.36em 0.66em;
  border-radius: var(--r-pill);
  white-space: nowrap;
}
.tag--give {
  background: color-mix(in srgb, var(--give) 15%, transparent);
  color: var(--give-deep);
}
.tag--take {
  background: var(--accent);
  color: var(--surface);
}
.tag--skip {
  background: var(--surface-sunk);
  color: var(--muted);
}

/* pre-line: '\n' в строках steps = управляемый перенос. nowrap сюда не возвращать — он убивает \n. */
.card__title {
  margin-bottom: 0.4rem;
  white-space: pre-line;
}
.card__text {
  color: var(--muted);
  font-size: var(--step-0);
  max-width: 34ch;
  white-space: pre-line;
}

@media (prefers-reduced-motion: reduce) {
  .card {
    transform: none;
    transition: none;
  }
  .card:hover,
  .card:focus-within {
    transform: translateY(-3px);
  }
}
</style>
