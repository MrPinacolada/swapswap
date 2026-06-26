<script setup lang="ts">
import MarkerText from './MarkerText.vue'

type Tag = { t: string; c: 'give' | 'take' | 'skip' }
const steps: { n: string; title: string; text: string; tags: Tag[] }[] = [
  {
    n: '01',
    title: 'Сфоткала — закинула',
    text: 'Та кофта, которую ты три года «вот-вот надену». Алгоритм сам распознаёт вещь и считает баллы.',
    tags: [{ t: '↑ выложить', c: 'give' }],
  },
  {
    n: '02',
    title: 'Свайпнула чужое',
    text: 'Налево — мимо, направо — забираю. В ленте только твой район, рядом с домом.',
    tags: [
      { t: '← мимо', c: 'skip' },
      { t: '→ беру', c: 'take' },
    ],
  },
  {
    n: '03',
    title: 'Договорились — отдали',
    text: 'Несколько желающих? Видишь рейтинг и расстояние — выбираешь сама. Дальше из рук в руки.',
    tags: [{ t: '✓ по рукам', c: 'give' }],
  },
  {
    n: '04',
    title: 'Нажала «отдала»',
    text: 'Баллы падают на счёт. Подкопила — забираешь больше. Вот и вся арифметика.',
    tags: [{ t: '+ баллы', c: 'take' }],
  },
]
</script>

<template>
  <section id="how" class="section how">
    <div class="container">
      <header class="how__head reveal">
        <h2 class="how__title">От «висит в шкафу» до <MarkerText>«носит соседка»</MarkerText> — четыре свайпа</h2>
        <p class="lead how__lead">Нет объявлений, нет торга. Алгоритм прикинет состояние и начислит баллы, а кому отдать — решаешь сама.</p>
      </header>
      <ol class="deck reveal">
        <li v-for="s in steps" :key="s.n" class="card">
          <span class="card__n display" aria-hidden="true">{{ s.n }}</span>
          <div class="card__tags">
            <span v-for="(tag, i) in s.tags" :key="i" class="tag" :class="`tag--${tag.c}`">{{ tag.t }}</span>
          </div>
          <h3 class="card__title">{{ s.title }}</h3>
          <p class="card__text">{{ s.text }}</p>
        </li>
      </ol>
    </div>
  </section>
</template>

<style scoped>
/* Heading and lead share the full-width band — no lonely left column. */
.how__head {
  display: grid;
  gap: clamp(0.9rem, 3vw, 2.4rem);
  margin-bottom: clamp(2.2rem, 5vw, 3.4rem);
}
.how__title { font-size: var(--step-3); max-width: 20ch; }
.how__lead { max-width: 44ch; }
@media (min-width: 760px) {
  .how__head { grid-template-columns: 1.15fr 0.85fr; align-items: end; }
  .how__lead { padding-bottom: 0.3rem; }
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
  .deck { grid-template-columns: repeat(2, 1fr); }
}
@media (min-width: 920px) {
  .deck { grid-template-columns: repeat(4, 1fr); }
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
  transition: transform var(--dur-2) var(--ease-out), box-shadow var(--dur-2) var(--ease-out);
}
.card:nth-child(1) { --rot: -1.5deg; }
.card:nth-child(2) { --rot: 1.3deg; }
.card:nth-child(3) { --rot: -1deg; }
.card:nth-child(4) { --rot: 1.6deg; }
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
.card__tags { display: flex; flex-wrap: wrap; gap: 0.4rem; margin-bottom: 1rem; }
.tag {
  font-size: var(--step--1);
  font-weight: 700;
  line-height: 1;
  padding: 0.36em 0.66em;
  border-radius: var(--r-pill);
  white-space: nowrap;
}
.tag--give { background: color-mix(in srgb, var(--give) 15%, transparent); color: var(--give-deep); }
.tag--take { background: var(--accent); color: var(--on-accent); }
.tag--skip { background: var(--surface-sunk); color: var(--muted); }

.card__title { margin-bottom: 0.4rem; }
.card__text { color: var(--muted); font-size: var(--step-0); max-width: 34ch; }

@media (prefers-reduced-motion: reduce) {
  .card { transform: none; transition: none; }
  .card:hover,
  .card:focus-within { transform: translateY(-3px); }
}
</style>
