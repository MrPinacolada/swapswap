<script setup lang="ts">
import ArtImage from './ArtImage.vue'
import PhoneFeed from './PhoneFeed.vue'
// How (концепт 2026-09-26): три комикс-панели с наклоном и жёсткой тенью. Номера 1–3 здесь по
// делу — это порядок жизни вещи: выбрала, примерила, отпустила.
</script>

<template>
  <section id="how" class="how">
    <div class="how__edge" aria-hidden="true"></div>
    <div class="how__inner">
      <h2 class="how__title">Как устроен SWAP</h2>
      <div class="how__grid">
        <article class="panel panel--1">
          <div class="panel__art">
            <ArtImage name="panel-phone" alt="Рука с телефоном" class="panel__img" />
            <PhoneFeed />
          </div>
          <div class="panel__body">
            <p class="panel__num">1</p>
            <h3 class="panel__title">Выбираешь сердцем, а не фильтрами</h3>
            <p class="panel__text">Одна вещь на экране. Вправо в сохранённые, влево мимо. Лента запоминает, что тебе нравится.</p>
          </div>
        </article>

        <article class="panel panel--2">
          <div class="panel__art">
            <ArtImage name="panel-mirror" alt="Героиня SWAP примеряет свитер у зеркала" class="panel__img" />
            <span class="panel__chip panel__chip--left">+ В гардероб</span>
          </div>
          <div class="panel__body">
            <p class="panel__num">2</p>
            <h3 class="panel__title">Примеряешь до покупки</h3>
            <p class="panel__text">Положи вещь из магазина в свой гардероб и собери с ней образ. Не сложилось, значит, покупать не нужно.</p>
          </div>
        </article>

        <article class="panel panel--3">
          <div class="panel__art">
            <ArtImage name="panel-hands" alt="Руки передают свитер за столиком кафе" class="panel__img" />
            <span class="panel__chip panel__chip--give">Отдаю</span>
          </div>
          <div class="panel__body">
            <p class="panel__num">3</p>
            <h3 class="panel__title">Отпускаешь то, что не носишь</h3>
            <p class="panel__text">Вещь уходит бесплатно той, кто будет её носить. Тебе за это баллы. Это не деньги: чем их больше, тем раньше ты в очереди на вещи даром.</p>
          </div>
        </article>
      </div>
    </div>
  </section>
</template>

<style scoped>
.how {
  scroll-margin-top: 92px;
  position: relative;
  background: var(--ink);
  color: var(--on-deep);
  padding: clamp(80px, 10vw, 136px) var(--gutter);
}
/* Рваный верх: полоса бумаги предыдущей секции зубцами заходит на тёмное. */
.how__edge {
  position: absolute;
  top: -1px;
  left: 0;
  right: 0;
  height: 26px;
  background: var(--bg);
  clip-path: polygon(
    0 0, 100% 0, 100% 40%, 96% 70%, 91% 35%, 86% 75%, 81% 40%, 76% 80%, 71% 35%, 66% 70%, 61% 30%,
    56% 75%, 51% 40%, 46% 85%, 41% 35%, 36% 70%, 31% 40%, 26% 80%, 21% 30%, 16% 70%, 11% 45%,
    6% 80%, 0 40%
  );
}
.how__inner { max-width: 1200px; margin: 0 auto; }
.how__title {
  color: var(--on-deep);
  font-size: clamp(32px, 4vw, 54px);
  line-height: 1.05;
  letter-spacing: -0.02em;
  max-width: 18ch;
}
.how__grid {
  margin-top: clamp(40px, 5vw, 64px);
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr));
  gap: 18px;
}
.panel {
  background: var(--bg);
  color: var(--ink);
  border: 3px solid var(--zine-ink);
  display: flex;
  flex-direction: column;
  box-shadow: 6px 6px 0 var(--zine-ink);
  transition: transform var(--dur-2) var(--ease-out), box-shadow var(--dur-2) var(--ease-out);
}
.panel--1 { transform: rotate(-1.4deg); }
.panel--2 { transform: rotate(1.1deg); }
.panel--3 { transform: rotate(-0.8deg); }
.panel:hover { transform: rotate(0deg) translateY(-6px); box-shadow: 10px 12px 0 var(--accent); }
.panel__art { position: relative; aspect-ratio: 1; overflow: hidden; border-bottom: 3px solid var(--zine-ink); }
.panel__img { position: absolute; inset: 0; }
.panel__chip {
  position: absolute;
  bottom: 16px;
  display: inline-flex;
  align-items: center;
  padding: 8px 13px;
  border-radius: 999px;
  border: 2px solid var(--zine-ink);
  font-weight: 600;
  font-size: 14px;
  line-height: 1.2;
}
.panel__chip--left { left: 16px; background: var(--surface); }
/* Зелёный — только семантика «отдаю» (DESIGN.md). */
.panel__chip--give { right: 16px; background: var(--give-tint); color: var(--give-deep); }
.panel__body { padding: 22px 22px 26px; }
.panel__num { font-family: var(--font-display); font-weight: 800; font-size: 15px; color: var(--accent-deep); }
.panel__title { margin-top: 6px; font-weight: 700; font-size: 23px; line-height: 1.15; }
.panel__text { margin-top: 10px; font-size: 16px; line-height: 1.55; color: var(--muted); }
@media (prefers-reduced-motion: reduce) {
  .panel { transition: none; }
}
</style>
