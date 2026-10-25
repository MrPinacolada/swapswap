<script setup lang="ts">
import ArtImage from './ArtImage.vue'
import coatAvif from '../../assets/deck-coat.avif'
import coatWebp from '../../assets/deck-coat.webp'
// What (концепт 2026-09-26): ленты карточками-зинами, хром товара как в приложении. Реальные
// бренды не показываем — в карточках «МАГАЗИН». Третья карточка, SWAP Даром, снята вместе с
// линией 25.10.

// «SWAP Kids» как в приложении (mobile/src/components/kids/KidsIdentity.tsx, KIDS_LETTERS): не
// ярлык, а слово, у каждой буквы свой цвет из детского паттерна. Цвета держать в синхроне с мобилкой.
const KIDS_LETTERS: [string, string | null][] = [
  ['S', '#C7901B'],
  ['W', '#F4707E'],
  ['A', '#3FAEB0'],
  ['P', '#6F6E6C'],
  [' ', null],
  ['K', '#F4707E'],
  ['i', '#C7901B'],
  ['d', '#3FAEB0'],
  ['s', '#6F6E6C'],
]
</script>

<template>
  <section id="feeds" class="feeds">
    <div class="feeds__inner">
      <div class="feeds__head">
        <h2 class="feeds__title">Две ленты в одном приложении</h2>
        <p class="feeds__lead">Переключаются тапом по заголовку. Внутри только одежда: платья, обувь, сумки, аксессуары и детское.</p>
      </div>

      <div class="feeds__grid">
        <article class="zine zine--shop">
          <div class="zine__photo">
            <picture class="zine__pic">
              <source type="image/avif" :srcset="coatAvif" />
              <img :src="coatWebp" alt="Пальто из магазина" loading="lazy" decoding="async" width="480" height="624" />
            </picture>
            <span class="zine__price">12 990 ₽</span>
            <div class="zine__band">
              <p class="zine__store">МАГАЗИН</p>
              <p class="zine__name">Пальто с поясом</p>
            </div>
          </div>
          <p class="zine__feed">SWAP <span class="zine__tag zine__tag--shop">Shop</span></p>
          <p class="zine__text">Женская одежда из магазинов. Выбираешь размер и покупаешь на сайте магазина по его цене.</p>
        </article>

        <article class="zine zine--kids">
          <div class="zine__photo">
            <ArtImage name="kids" alt="Героиня SWAP с дочкой выбирают дождевик" class="zine__pic" />
            <span class="zine__price">2 490 ₽</span>
            <div class="zine__band">
              <p class="zine__store">МАГАЗИН</p>
              <p class="zine__name">Дождевик детский</p>
            </div>
          </div>
          <p class="zine__feed" aria-label="SWAP Kids">
            <span aria-hidden="true"><span v-for="([ch, c], i) in KIDS_LETTERS" :key="i" :style="c ? { color: c } : undefined">{{ ch }}</span></span>
          </p>
          <p class="zine__text">Детское из тех же магазинов, для девочек и мальчиков. Растут быстро, выбирать удобно.</p>
        </article>

      </div>
    </div>
  </section>
</template>

<style scoped>
.feeds { scroll-margin-top: 92px; position: relative; padding: clamp(80px, 10vw, 136px) var(--gutter); }
.feeds__inner { max-width: 1120px; margin: 0 auto; }
.feeds__head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 20px 40px; }
.feeds__title { flex: 1 1 420px; min-width: 0; font-size: clamp(32px, 4vw, 54px); line-height: 1.05; letter-spacing: -0.02em; }
.feeds__lead { flex: 0 1 340px; font-size: 17px; line-height: 1.55; color: var(--muted); }
.feeds__grid {
  margin-top: clamp(40px, 5vw, 60px);
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr));
  gap: 28px;
  /* Карточек две (Даром снят 25.10): ширина как у трёх в 1120, иначе зины растягивались вдвое. */
  max-width: 740px;
}
.zine {
  background: var(--surface);
  color: var(--ink);
  border: 3px solid var(--zine-ink);
  border-radius: 20px;
  padding: 16px 16px 22px;
  display: flex;
  flex-direction: column;
  box-shadow: 6px 6px 0 var(--zine-ink);
  transition: transform var(--dur-2) var(--ease-out), box-shadow var(--dur-2) var(--ease-out);
}
.zine--shop { transform: rotate(-1.2deg); }
.zine--kids { transform: rotate(0.9deg); }
.zine:hover { transform: rotate(0deg) translateY(-6px); box-shadow: 10px 12px 0 var(--accent); }
.zine__photo {
  position: relative;
  aspect-ratio: 4 / 5;
  border-radius: 14px;
  overflow: hidden;
  border: 2px solid var(--zine-ink);
  background: var(--surface-sunk);
}
.zine__pic { position: absolute; inset: 0; }
/* Фото товаров — по верхнему краю (голова модели); иллюстрация Kids — ArtImage, по центру. */
.zine__pic img { width: 100%; height: 100%; object-fit: cover; object-position: top; }
.zine__price {
  position: absolute;
  top: 14px;
  left: 14px;
  background: var(--btn-bg);
  color: #fff;
  border-radius: 999px;
  padding: 5px 12px 6px;
  font-weight: 700;
  font-size: 13px;
  line-height: 1.3;
  transform: rotate(-3deg);
  box-shadow: 2px 2px 0 var(--accent);
}
.zine__band {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 40px 14px 14px;
  background: linear-gradient(to top, rgba(39, 33, 40, 0.72), rgba(39, 33, 40, 0));
  color: #fff;
}
.zine__store { font-size: 12px; font-weight: 600; letter-spacing: 0.03em; opacity: 0.85; line-height: 1.2; }
.zine__name { margin-top: 4px; font-size: 17px; font-weight: 700; line-height: 1.3; }
.zine__feed {
  margin-top: 20px;
  display: flex;
  align-items: center;
  gap: 8px;
  font-family: var(--font-display);
  font-weight: 800;
  font-size: 26px;
  line-height: 1.2;
  letter-spacing: -0.04em;
}
.zine__tag { font-size: 18px; border-radius: 5px; transform: rotate(-4deg); }
.zine__tag--shop { background: var(--btn-bg); color: #fff; padding: 2px 7px 4px; }
.zine__text { margin-top: 10px; font-size: 16px; line-height: 1.55; color: var(--muted); }
@media (prefers-reduced-motion: reduce) {
  .zine { transition: none; }
}
</style>
