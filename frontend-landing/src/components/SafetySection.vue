<script setup lang="ts">
import MarkerText from "./MarkerText.vue";

const photo =
  "https://images.unsplash.com/photo-1539533113208-f6df8cc8b543?w=1600&h=1000&fit=crop&crop=entropy&q=80&auto=format";

// Блок трёх фич (owner 2026-07-19, тексты из его Telegram-драфтов) — humanizer-ru + гейты
// content-marketer (финальные строки) и ux-researcher (фича 3 — отдельная карточка-оффер,
// а не строка списка; одна строка safety-reassurance внизу вместо старого 4-пунктового списка;
// плашка про разрешения переехала в InstallSection — она про «перед установкой»).
const features = [
  {
    k: "Примерь, не выходя из дома",
    t: "Понравилась вещь в ленте — примерь её на себе. <br> Видно, твоё или мимо, ещё до переписки",
  },
  {
    k: "Свой гардероб в телефоне",
    t: "Сфотографируй свою одежду и собирай из них образы.<br> Чужую вещь из ленты можно добавить в свой виртуальный гардероб и посмотреть, как она впишется.",
  },
];

// «Оставить заявку»: URL из env (владелец даст Telegram-форму позже); фолбэк — письмо в поддержку
// с шаблоном полей, чтобы не было пустого «письма в никуда» (ux-гейт).
const pickupUrl =
  (import.meta.env.VITE_PICKUP_REQUEST_URL as string | undefined)?.trim() ||
  `mailto:support@swapswap.ru?subject=${encodeURIComponent("Заявка: заберите и выложите мои вещи")}&body=${encodeURIComponent(
    "Город и район:\nСколько примерно вещей:\nТелефон для связи:\n",
  )}`;
</script>

<template>
  <section class="safe">
    <!-- One contained rounded frame, same gutter + radius + clip as the green block above,
         so the two stacked blocks read as one rhythm. Inside: an editorial split —
         a framed photo panel on one side, a content panel on the other. -->
    <div class="safe__frame reveal">
      <div
        class="safe__media"
        :style="{ backgroundImage: `url(${photo})` }"
        role="img"
        aria-label="Девушка разбирает гардероб, отдаёт вещи, которые больше не носит"
      >
        <span class="safe__chip">из рук в руки, по-соседски</span>
      </div>

      <div class="safe__panel">
        <h2 class="safe__h2">
          Шкаф разберётся <MarkerText>почти сам</MarkerText>
        </h2>
        <p class="safe__lead">
          Примеряй вещи на себя до встречи, <br>собирай образы из своего шкафа.<br> А
          если руки не доходят - разберём его за тебя.
        </p>

        <dl class="safe__list">
          <div v-for="(f, i) in features" :key="i" class="srow">
            <dt>{{ f.k }}</dt>
            <dd v-html="f.t"></dd>
          </div>
        </dl>

        <!-- Фича 3 — офлайн-оффер с конверсионной целью, поэтому карточка с CTA,
             а не строка списка (ux-гейт: кнопка в dd тонет в скан-режиме). -->
        <div class="safe__offer">
          <h3 class="safe__offer-h">Заберём и выложим сами</h3>
          <p class="safe__offer-text">
            Руки не доходят разобрать шкаф —
            <br>приедем, заберём вещи, сфотографируем и выложим за тебя.<br> Что подойдёт: чистые вещи в
            хорошем состоянии, <br>которые ещё будут жить в чьём-то гардеробе.
            <br>Баллы за вещи зависят от их
            количества и состояния.
          </p>
          <div class="safe__offer-cta">
            <a :href="pickupUrl" class="btn btn--primary">Оставить заявку</a>
            <span class="safe__offer-micro"
              >Пока бесплатно, для первых пользователей</span
            >
          </div>
        </div>

        <!-- Одна строка вместо старого safety-списка: «встреча с незнакомцем» — топ-возражение
             этой аудитории, совсем без reassurance секцию не оставляем (ux-гейт п.4). -->
        <!-- <p class="safe__reassure">
          Встреча - только после чата, место и время выбираешь ты. Передумала -
          отменяешь без штрафа.
        </p> -->
      </div>
    </div>
  </section>
</template>

<style scoped>
/* The page paper shows above and below; the section just owns vertical rhythm. */
.safe {
  padding-block: clamp(2.5rem, 6vw, 4.5rem);
}

/* The frame mirrors PointsSection EXACTLY (margin-inline + radius + clip) so two
   stacked rounded inset blocks read as a deliberate sequence, not a full-bleed clash. */
.safe__frame {
  margin-inline: clamp(8px, 2vw, 16px);
  border-radius: clamp(24px, 4vw, 40px);
  overflow: clip;
  background: var(--surface);
  box-shadow: var(--shadow-float);
  display: grid;
  grid-template-rows: auto auto; /* mobile: photo banner on top, content below */
}

/* Photo = a clearly framed window inside the block. It fills its column and is
   clipped by the frame's radius; it never bleeds to the page edge. */
.safe__media {
  position: relative;
  background-size: cover;
  background-position: 50% 36%;
  min-height: clamp(190px, 46vw, 280px);
  box-shadow: inset 0 -1px 0 var(--line); /* seats the photo against the panel */
}

.safe__chip {
  position: absolute;
  left: clamp(0.9rem, 3vw, 1.5rem);
  bottom: clamp(0.9rem, 3vw, 1.5rem);
  padding: 0.5rem 0.95rem;
  border-radius: var(--r-pill);
  /* B-32-паритет с чипами баллов: белый текст читается только на глубокой розе,
     на среднем --accent он давал бы ~3.2:1. */
  background: var(--primary-deep);
  color: var(--surface);
  font-size: var(--step--1);
  font-weight: 600;
  box-shadow: var(--shadow-accent);
}

/* Content lives on solid --surface — body text is ink/muted on near-white,
   so contrast is structurally guaranteed (no text rides the photo). */
.safe__panel {
  padding: clamp(1.7rem, 4.5vw, 3.2rem);
  display: grid;
  align-content: start;
  gap: clamp(0.85rem, 2vw, 1rem);
}

.safe__h2 {
  font-size: var(--step-3);
  max-width: 18ch;
}
.safe__lead {
  color: var(--muted);
  font-size: var(--step-1);
  max-width: 46ch;
}

.safe__list {
  margin: clamp(0.6rem, 1.5vw, 1rem) 0 0;
  display: grid;
  gap: 0;
}
.srow {
  padding: clamp(0.85rem, 2vw, 1.05rem) 0;
  border-top: 1px solid var(--line);
}
.srow:first-child {
  border-top: 0;
  padding-top: 0;
}
.srow dt {
  font-weight: 700;
  color: var(--ink);
}
.srow dd {
  margin: 0.25rem 0 0;
  color: var(--muted);
  font-size: var(--step--1);
  max-width: 60ch;
}

/* ---- Фича 3: карточка-оффер ---- */
.safe__offer {
  margin-top: clamp(0.4rem, 1.5vw, 0.8rem);
  padding: clamp(1.1rem, 2.5vw, 1.5rem) clamp(1.2rem, 2.5vw, 1.6rem);
  background: var(--surface-sunk);
  border-radius: var(--r-md);
  max-width: 62ch;
}
.safe__offer-h {
  font-size: var(--step-1);
  font-weight: 700;
}
.safe__offer-text {
  margin-top: 0.45rem;
  color: var(--muted);
  font-size: var(--step--1);
  line-height: 1.55;
}
.safe__offer-cta {
  margin-top: 1rem;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.8rem;
}
.safe__offer-micro {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--accent-deep);
}

.safe__reassure {
  font-size: var(--step--1);
  color: var(--muted);
  max-width: 62ch;
}

/* ≥860px: the editorial split. Photo and content become two columns sharing the
   frame; the seam is the column edge. Copy leads, so it takes the larger side. */
@media (min-width: 860px) {
  .safe__frame {
    grid-template-rows: none;
    grid-template-columns: 0.82fr 1fr;
    align-items: stretch;
  }
  .safe__media {
    min-height: 100%;
    box-shadow: inset -1px 0 0 var(--line); /* vertical seam instead of horizontal */
  }
}

@media (prefers-reduced-motion: reduce) {
  .safe__frame {
    transition: none;
  }
}
</style>
