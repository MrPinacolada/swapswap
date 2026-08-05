<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";

// The rules of the economy (left column). Bold term + plain body — scans, unlike the old wall.
const rules = [
  {
    k: "Отдала вещь - получила баллы",
    t: "Баллы начисляются только за то, что забрали.<br>Сколько именно баллов - зависит от вещи её состояния: кофта даёт 7 баллов, почти новое пальто - 15",
  },
  {
    k: "Взяла вещь - списались баллы",
    t: "Начисление и списание происходят \nпо факту встречи и передачи",
  },
  {
    k: "Баллы кончились - время отдать самой",
    t: "Наверняка есть вещь, которая висит без дела или уже неактуальна. Отдай её, и снова сможешь брать вещи из ленты, которые тебе приглянулись",
  },
  {
    k: "Баллы нельзя купить, продать или перевести",
    t: "Это счёт активности, не валюта и не кошелёк",
  },
];

// The wallet ledger (right column = the figure). Numbers match the decided economy
// (D-01: alpha bonus = 20, owner-directed, коммит e782751) and sum to the shown balance (28).
//
// ⚠️ Бонус здесь ЗАХАРДКОЖЕН и обязан совпадать с `signup_bonus_points` в backend/app/core/
// config.py. Он уже расходился: конфиг ушёл с 30 на 20, а лендинг, онбординг мобилки и ToS
// остались на старых числах — страница обещала 30, приложение 30, договор 9, начислялось 20
// (owner заметил 2026-07-31). При следующей правке бонуса пройти по всем четырём.
// Значение ещё и env-overridable (SIGNUP_BONUS_POINTS), то есть может разъехаться без деплоя.
const ledger = [
  { label: "Бонус за старт", amount: 20, kind: "give" as const },
  { label: "Отдала пальто", amount: 15, kind: "give" as const },
  { label: "Взяла кофту", amount: -7, kind: "take" as const },
];
const target = ledger.reduce((s, r) => s + r.amount, 0); // 28

const balance = ref(target); // visible by default (no-JS / headless safe)
const card = ref<HTMLElement | null>(null);
const live = ref(false);
let io: IntersectionObserver | null = null;
let raf = 0;

onMounted(() => {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduce || !("IntersectionObserver" in window) || !card.value) {
    live.value = true;
    return;
  }
  balance.value = 0; // only now (JS + motion) do we hold at 0 to count up on reveal
  io = new IntersectionObserver(
    ([e]) => {
      if (!e.isIntersecting) return;
      io?.disconnect();
      live.value = true;
      const t0 = performance.now();
      const dur = 950;
      const tick = (now: number) => {
        const p = Math.min(1, (now - t0) / dur);
        const eased = 1 - Math.pow(1 - p, 3);
        balance.value = Math.round(target * eased);
        if (p < 1) raf = requestAnimationFrame(tick);
      };
      raf = requestAnimationFrame(tick);
    },
    { threshold: 0.3 },
  );
  io.observe(card.value);
});
onBeforeUnmount(() => {
  io?.disconnect();
  cancelAnimationFrame(raf);
});
</script>

<template>
  <section id="points" class="points section">
    <div class="points__grid">
      <div class="points__intro reveal">
        <h2 class="points__h2">
          Обмен за баллы,<span class="points__hot"> а не за деньги</span>
        </h2>
        <p class="points__lead">
          Первые баллы дарим при регистрации, <br> чтобы ты могла сразу что-то
          забрать.<br> Дальше они приходят, когда отдаёшь одежду.
        </p>
        <dl class="points__rules">
          <div v-for="(r, i) in rules" :key="i" class="prow">
            <dt>{{ r.k }}</dt>
            <dd v-html="r.t"></dd>
          </div>
        </dl>
      </div>

      <!-- The figure: a slice of the app's wallet screen, floating on the green like
           Safety's plaque floats on the photo. It *shows* the give⇄take mechanic. -->
      <!-- is-in продублирован в биндинге: при смене динамического :class Vue переписывает
           атрибут class целиком и стирает is-in, добавленный глобальным reveal-observer'ом
           через classList — карточка исчезала ровно в момент старта count-up (live=true). -->
      <div
        ref="card"
        class="wallet reveal"
        :class="{ 'is-live': live, 'is-in': live }"
        role="img"
        aria-label="Экран баланса в приложении: 28 баллов активности: бонус за старт +20, отдала пальто +15, взяла кофту −7"
      >
        <div class="wallet__head">
          <span class="wallet__brand">SWAPSWAP</span>
          <span class="wallet__chip">твой баланс</span>
        </div>
        <div class="wallet__balance">
          <span class="wallet__num display">{{ balance }}</span>
          <span class="wallet__unit">баллов<br />активности</span>
        </div>
        <dl class="ledger" aria-hidden="true">
          <div
            v-for="(l, i) in ledger"
            :key="i"
            class="lrow"
            :style="{ '--d': i }"
          >
            <dt>{{ l.label }}</dt>
            <dd class="amt" :class="`amt--${l.kind}`">
              {{ l.amount > 0 ? "+" + l.amount : l.amount }}
            </dd>
          </div>
        </dl>
        <p class="wallet__foot">
          <b>20</b> дарим на старте, первую вещь берёшь сразу
        </p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.points {
  background: var(--primary-deep);
  color: var(--on-deep);
  border-radius: clamp(24px, 4vw, 40px);
  margin-inline: clamp(8px, 2vw, 16px);
  overflow: clip;
}
.points :deep(h2) {
  color: var(--on-deep);
}
.points__hot {
  color: var(--on-deep-accent);
}

/* Content spans most of the green slab now (was a narrow 1120 column with big empty sides). */
.points__grid {
  display: grid;
  gap: clamp(2rem, 5vw, 5rem);
  align-items: center;
  width: 100%;
  max-width: 1360px;
  margin-inline: auto;
  padding-inline: clamp(1.5rem, 5vw, 4rem);
}
@media (min-width: 880px) {
  .points__grid {
    grid-template-columns: 1fr 1fr;
  }
}

.points__h2 {
  font-size: var(--step-3);
  max-width: 18ch;
}
.points__lead {
  margin-top: 1rem;
  color: var(--on-deep-muted);
  font-size: var(--step-1);
  max-width: 40ch;
}

/* Rules as a scannable term/body list (was an unreadable green-on-green wall). */
.points__rules {
  margin: clamp(1.6rem, 3vw, 2.2rem) 0 0;
  display: grid;
  gap: 0;
}
.prow {
  padding: clamp(0.8rem, 2vw, 1.05rem) 0;
  border-top: 1px solid color-mix(in srgb, #fff 22%, transparent);
}
.prow:last-child {
  border-bottom: 1px solid color-mix(in srgb, #fff 22%, transparent);
}
.prow dt {
  font-weight: 700;
  font-size: var(--step-0);
  color: var(--on-deep-accent);
}
.prow dd {
  margin: 0.15rem 0 0;
  color: var(--on-deep);
  font-size: var(--step--1);
  max-width: 47ch;
}

/* ---- Wallet card (the figure) ---- */
.wallet {
  background: var(--surface);
  color: var(--ink);
  border-radius: var(--r-xl);
  box-shadow: var(--shadow-float);
  padding: clamp(1.5rem, 3.2vw, 2.2rem);
  max-width: 520px;
  justify-self: center;
  width: 100%;
}
.wallet__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.wallet__brand {
  font-family: var(--font-display);
  font-weight: 800;
  letter-spacing: -0.03em;
  font-size: var(--step-0);
  color: var(--primary-deep);
}
.wallet__chip {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--muted);
  background: var(--surface-sunk);
  padding: 0.28em 0.7em;
  border-radius: var(--r-pill);
}
.wallet__balance {
  margin-top: clamp(1rem, 2.5vw, 1.4rem);
  display: flex;
  align-items: baseline;
  gap: 0.7rem;
}
.wallet__num {
  font-size: clamp(3.2rem, 2rem + 5vw, 4.8rem);
  line-height: 0.85;
  color: var(--primary-deep);
  font-variant-numeric: tabular-nums;
}
.wallet__unit {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--muted);
  line-height: 1.1;
}

.ledger {
  margin: clamp(1.1rem, 2.5vw, 1.5rem) 0 0;
  display: grid;
  gap: 0;
}
.lrow {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  padding: 0.7rem 0;
  border-top: 1px solid var(--line);
  font-size: var(--step-0);
}
.lrow dt {
  color: var(--ink);
}
.amt {
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  padding: 0.22em 0.6em;
  border-radius: var(--r-pill);
  line-height: 1;
}
.amt--give {
  color: var(--give-deep);
  background: color-mix(in srgb, var(--give) 16%, transparent);
}
.amt--take {
  color: var(--accent-deep);
  background: color-mix(in srgb, var(--accent) 20%, transparent);
}

.wallet__foot {
  margin-top: clamp(1rem, 2.5vw, 1.4rem);
  font-size: var(--step--1);
  color: var(--muted);
}
.wallet__foot b {
  color: var(--accent-deep);
  font-weight: 800;
}

/* Ledger rows stagger in when the card reveals — enhancement only, visible by default. */
@media (prefers-reduced-motion: no-preference) {
  html.js .wallet .lrow {
    opacity: 0;
    transform: translateY(10px);
    transition:
      opacity 0.5s var(--ease-out),
      transform 0.5s var(--ease-out);
    transition-delay: calc(var(--d) * 0.12s + 0.15s);
  }
  html.js .wallet.is-live .lrow {
    opacity: 1;
    transform: none;
  }
}
</style>
