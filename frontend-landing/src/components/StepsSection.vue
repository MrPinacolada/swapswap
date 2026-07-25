<script setup lang="ts">
import MarkerText from "./MarkerText.vue";

type Tag = { t: string; c: "give" | "take" | "skip" };
// humanizer-ru 2026-07-17: «Алгоритм распознаёт…» убран (лид выше сознательно без агента —
// «цена уже стоит»). Типографика прямо в данных: неразрывный дефис U+2011 в «вот‑вот»,
// NBSP после однобуквенных предлогов/союзов — колонка узкая, висячие «В»/«с»/«и» ловились глазом.
// Owner 2026-07-19: порядок и тексты степов - его, из Telegram-драфта (тире нормализованы
// под конвенцию файла « - »). «30 баллов на старте» = D-01 (альфа-бонус 30, owner-locked
// 2026-07-25) — совпадает с кошельком PointsSection на этой же странице.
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
    text: "30 баллов дарим на старте - первую вещь берёшь сразу. Списываются при встрече, когда вещь уже у тебя",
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
          То, что висело два года - <MarkerText>найдет новую хозяйку</MarkerText>
        </h2>
        <!-- Owner 2026-07-17: без «нейронки»/«алгоритма» — вопрос «кто ставит цену?» закрывает
             ПРАВИЛО (категория+состояние, D-02 честно), а не агент. «Начислит баллы» убрано:
             начисление — после передачи, при загрузке ставится ЦЕНА (экономика §4 п.4). -->
        <!-- humanizer-ru 2026-07-17: «торг» звучал дважды (тройка + панч) — оставлен один панч;
             «цена единая по категории» = язык оферты → «уже стоит цена» (глагол, тот же факт D-02). -->
        <p class="lead how__lead">
          Никаких объявлений и&nbsp;«актуально?» в&nbsp;личке. <br> Баллы за каждую вещь приложение считает само —<br> по категории и состоянию, торговаться не о чем.<br> А&nbsp;кому уедет
          твоя одежда - решаешь ты.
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
/* Owner 2026-07-17: шапка по центру блока — заголовок-история + лид стопкой, без колонок
   (в двухколонной версии лид прижимался к правому краю и резался на средних ширинах). */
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
