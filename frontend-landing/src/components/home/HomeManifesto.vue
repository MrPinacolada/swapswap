<script setup lang="ts">
import ArtImage from './ArtImage.vue'
// Манифест, Why (концепт 2026-09-26): зачёркнутые привычки и полароид на скотче.
</script>

<template>
  <section id="why" class="hm">
    <div class="hm__edge" aria-hidden="true"></div>
    <div class="hm__grid">
      <div class="hm__copy">
        <h2 class="hm__title">Вещь заслуживает, чтобы её <span class="hm__hl">носили</span></h2>
        <div class="hm__struck">
          <p><s>Купить «на всякий случай»</s></p>
          <p><s>Хранить «когда-нибудь надену»</s></p>
          <p><s>Не отдавать, потому что жалко</s></p>
        </div>
        <p class="hm__lead">
          Мы делаем SWAP, чтобы в шкафу жили только вещи, которые хочется надеть завтра утром.
          Остальные находят ту, кто будет их носить.
        </p>
      </div>
      <figure class="hm__polaroid">
        <span class="hm__tape" aria-hidden="true"></span>
        <div class="hm__paper">
          <ArtImage name="manifesto-room" alt="Героиня SWAP дома с любимой курткой" class="hm__img" />
          <figcaption class="hm__caption">Любимое не пылится в шкафу ♥</figcaption>
        </div>
      </figure>
    </div>
  </section>
</template>

<style scoped>
.hm { scroll-margin-top: 92px; position: relative; padding: clamp(72px, 10vw, 136px) var(--gutter); }
/* Манифест стоит за тёмной секцией «Как» (owner 2026-09-26): её рваный низ заходит сюда зубцами. */
.hm__edge {
  position: absolute;
  top: -1px;
  left: 0;
  right: 0;
  height: 26px;
  background: var(--ink);
  clip-path: polygon(
    0 0, 100% 0, 100% 45%, 95% 75%, 90% 40%, 85% 80%, 80% 35%, 75% 70%, 70% 40%, 65% 85%, 60% 35%,
    55% 70%, 50% 45%, 45% 80%, 40% 30%, 35% 70%, 30% 45%, 25% 85%, 20% 35%, 15% 75%, 10% 40%,
    5% 70%, 0 45%
  );
}
.hm__grid {
  max-width: 1120px;
  margin: 0 auto;
  display: flex;
  flex-wrap: wrap;
  gap: clamp(40px, 6vw, 88px);
  align-items: center;
}
.hm__copy { flex: 1 1 440px; min-width: 0; }
.hm__title { font-size: clamp(34px, 4.4vw, 60px); line-height: 1.04; letter-spacing: -0.02em; }
/* Маркер под словом: полоса пыльной розы на нижних двух третях строки. */
.hm__hl { background: linear-gradient(transparent 58%, var(--primary-soft) 58%, var(--primary-soft) 92%, transparent 92%); }
.hm__struck { margin-top: 36px; display: grid; gap: 10px; }
.hm__struck p { font-weight: 600; font-size: clamp(19px, 1.6vw, 23px); line-height: 1.4; color: var(--muted); }
.hm__struck s { text-decoration-color: var(--accent-deep); text-decoration-thickness: 2px; }
.hm__lead { margin-top: 32px; font-size: clamp(17px, 1.3vw, 19px); line-height: 1.6; max-width: 44ch; }
.hm__polaroid { flex: 1 1 420px; min-width: 0; position: relative; padding: 18px; margin: 0; }
.hm__tape {
  position: absolute;
  top: 0;
  left: 50%;
  width: 120px;
  height: 30px;
  transform: translateX(-50%) rotate(-3deg);
  background: rgba(210, 155, 171, 0.7);
  z-index: 2;
}
.hm__paper {
  background: var(--surface);
  padding: 14px 14px 18px;
  transform: rotate(1.6deg);
  box-shadow: 0 2px 6px rgba(44, 42, 38, 0.06), 0 24px 50px -20px rgba(124, 51, 80, 0.35);
}
.hm__img { aspect-ratio: 4 / 3; }
.hm__caption { margin: 12px 4px 0; font-family: var(--font-hand); font-size: 20px; line-height: 1.3; color: var(--ink); }
</style>
