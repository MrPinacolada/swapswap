<script setup lang="ts">
import { ref } from 'vue'
import PickupRequestModal from './PickupRequestModal.vue'
import photoAvif from '../assets/pickup-stack.avif'
import photoWebp from '../assets/pickup-stack.webp'

/**
 * Третья секция разреза: офлайн-услуга «приедем и заберём».
 *
 * Стоит сразу за блоком баллов (owner 2026-07-31). Гейты ставили его после установки, боясь,
 * что услуга уведёт человека с бесплатной установки APK на дорогой выезд; владелец эту защиту
 * снял сознательно в пользу смыслового соседства: блок баллов объясняет правило («баллы
 * приходят, когда отдаёшь»), а эта секция — исключение из него («за эти вещи баллов не будет,
 * их выкладывает аккаунт SWAP»). Правило и исключение стоят вплотную.
 *
 * Пятая редакция. Четыре предыдущие спорили о том, где стоит кнопка и как набран заголовок,
 * а мешало другое: это был единственный блок страницы БЕЗ изображения — серо-розовое поле
 * текста в самом низу, тогда как соседи держатся на фото вещей или на плотной розе. Судейская
 * панель поставила это диагнозом, и владелец его подтвердил, забраковав как раз тот вариант,
 * который панель отранжировала последним (голая типографика, 3 и 4 балла из 10).
 *
 * Заодно снят вес с заголовка. В прошлой версии он был набран Unbounded 800 и оказывался самым
 * тяжёлым шрифтовым блоком страницы — при том что секция на ней самая второстепенная. Кричало
 * то, что должно тихо предлагать.
 *
 * Приём специально не повторяет соседей: у примерки портрет на бумаге с вложенной карточкой
 * вещи, у гардероба — стопка кадров, у баллов — drenched-роза. Здесь слой: кадр как подложка
 * и отдельный лист поверх него. Не «две колонки одной рамы» — фотография выступает над листом
 * и под ним, поэтому видно, что предметов два.
 *
 * Кнопка призрачная, не чёрная: на мобиле снизу висит основной док «Забрать APK», две чёрные
 * кнопки дрались бы за один палец. Подписи под кнопкой нет — owner её снял, не возвращать.
 *
 * Про баллы сказано прямо и ДО кнопки: вещи публикуются от аккаунта SWAP, дарителю баллы не
 * идут. Промолчать значило бы оставить в живых обещание, которого мы не исполняем.
 */
const modalOpen = ref(false)

// Стопка сложенных вещей в руках, домашний свет, тёплая стена. Ни с одним изображением страницы
// не пересекается: колода data/items.ts и сгенерированный кадр примерки заняты, повтор читался
// бы как переиспользованный сток.
//
// Кадр лежит в репозитории (2026-09-16), а не тянется с Unsplash: из РФ без VPN их CDN не
// открывается. Исходник — photo-1777394615575-ec1da2f97c31, скачан по прежнему URL с теми же
// параметрами (w=800&h=800&fit=crop&q=62): 800/q=62 вместо 1200/q=80, потому что секция ниже
// сгиба, но качается в той же волне и отбирает канал у героя (см. data/items.ts). AVIF + WebP —
// по той же причине, что и в колоде.
</script>

<template>
  <section class="pickup">
    <div class="pickup__stage">
      <figure class="pickup__photo reveal">
        <picture>
          <source type="image/avif" :srcset="photoAvif" />
          <img
            :src="photoWebp"
            alt="Стопка сложенных вещей в руках: собрали дома и увозим"
            loading="lazy"
            decoding="async"
          />
        </picture>
      </figure>

      <!-- Текст живёт на плотной поверхности, ни одна строка не едет по фото: контраст
           гарантирован структурно, а не подбором прозрачностей. -->
      <div class="pickup__sheet reveal">
        <h2 class="pickup__h2">Заберём и выложим сами</h2>
        <p class="pickup__punch">Ты просто открываешь дверь.</p>
        <p class="pickup__text">
          Приедем, заберём вещи, сфотографируем и поставим в ленту. Подойдёт чистая одежда в
          хорошем состоянии: та, что ещё поживёт в чьём-то гардеробе.
        </p>
        <p class="pickup__text">
          Сначала перезвоним и всё обсудим, время выбираешь ты. Пока приезжаем только по Казани.
        </p>

        <p class="pickup__deal">
          <b>Баллов за эти вещи не будет</b>: в ленту они уходят от аккаунта SWAPSWAP, а не от
          твоего. Зато ни фотографировать, ни переписываться, ни встречаться не придётся.
        </p>

        <button type="button" class="btn btn--ghost pickup__btn" @click="modalOpen = true">
          Оставить заявку
        </button>
      </div>
    </div>

    <PickupRequestModal v-model:open="modalOpen" />
  </section>
</template>

<style scoped>
.pickup {
  padding-block: clamp(2rem, 5vw, 3.5rem);
}

.pickup__stage {
  position: relative;
  isolation: isolate;
  /* flow-root, а не просто relative: без BFC верхний отрицательный отступ листа схлопывается
     наружу, и кадр перестаёт выступать над ним — слои сливаются в обычную двухколонку. */
  display: flow-root;
  margin-inline: clamp(8px, 2vw, 16px);
}

.pickup__photo {
  margin: 0;
  border-radius: clamp(24px, 4vw, 40px);
  overflow: clip;
  background: var(--surface-sunk); /* подложка на время загрузки, без прыжка макета */
}
/* <picture> — только переключатель формата (AVIF → WebP), своей коробки ему не положено. */
.pickup__photo picture {
  display: contents;
}
.pickup__photo img {
  width: 100%;
  height: 100%;
  aspect-ratio: 5 / 4;
  object-fit: cover;
  /* Кадр посажен по низу: руки со стопкой — это и есть довод секции, их резать нельзя. */
  object-position: 50% 66%;
}

/* Лист поднят на кадр: это отдельный предмет сверху, а не половина рамы. */
.pickup__sheet {
  position: relative;
  z-index: 1;
  margin: clamp(-4.5rem, -11vw, -2.8rem) clamp(12px, 4vw, 28px) 0;
  padding: clamp(1.4rem, 5vw, 2rem);
  background: var(--surface);
  border-radius: var(--r-xl);
  box-shadow: var(--shadow-float);
}

.pickup__h2 {
  font-size: var(--step-2);
  max-width: 16ch;
}
.pickup__punch {
  margin-top: 0.6rem;
  color: var(--ink);
  font-size: var(--step-0);
  font-weight: 600;
}
.pickup__text {
  margin-top: 0.7rem;
  color: var(--muted); /* #6b5e64 на --surface = 5.82:1 */
  font-size: var(--step-0);
  max-width: 46ch;
}

/* Честное условие — не сноска под звёздочкой: та же ступень, что и текст, ink, отбито
   волосяной линией. Читается как отдельный пункт сделки ровно там, где человек решает,
   жать ли кнопку. */
.pickup__deal {
  margin-top: clamp(1rem, 3vw, 1.3rem);
  padding-top: clamp(0.9rem, 2.5vw, 1.1rem);
  border-top: 1px solid var(--line);
  color: var(--ink); /* 14.87:1 на --surface */
  font-size: var(--step-0);
  max-width: 46ch;
}
.pickup__deal b {
  font-weight: 700;
  color: var(--accent-deep); /* 5.50:1 на --surface */
}

.pickup__btn {
  margin-top: clamp(1.1rem, 3vw, 1.4rem);
}

/* Планшет: 5:4 на 700–900px давал кадр высотой под 600px — он съедал экран целиком.
   Полоса становится шире, лист прижимается влево, и фото видно справа от него. */
@media (min-width: 560px) {
  .pickup__photo img {
    aspect-ratio: 16 / 9;
    object-position: 50% 62%;
  }
  .pickup__sheet {
    width: min(34rem, calc(100% - 2 * clamp(12px, 4vw, 28px)));
    margin-right: 0;
  }
}

@media (min-width: 880px) {
  /* Кадр уходит вправо и держит всю высоту сцены, лист ложится на его левый край.
     Поля задаёт сцена (padding), а не отступы листа: тогда фото выступает над листом и под
     ним, и видно, что это два слоя, а не две колонки одной рамы. */
  .pickup__stage {
    padding-block: clamp(1.8rem, 4vw, 3rem);
  }
  .pickup__photo {
    position: absolute;
    inset: 0 0 0 auto;
    width: 62%;
    z-index: 0;
  }
  .pickup__photo img {
    aspect-ratio: auto;
    object-position: 50% 60%;
  }
  .pickup__sheet {
    width: min(34rem, 54%);
    margin: 0 0 0 clamp(1.5rem, 5vw, 4rem);
    padding: clamp(1.8rem, 3vw, 2.4rem);
  }
  .pickup__h2 {
    font-size: var(--step-3);
    max-width: 14ch;
  }
}

/* Своего движения у секции нет: вход отдан общему .reveal, который в base.css уже включается
   только под prefers-reduced-motion: no-preference. Гасим лишь общий подъём кнопки. */
@media (prefers-reduced-motion: reduce) {
  .pickup__btn {
    transition: none;
  }
  .pickup__btn:hover {
    transform: none;
  }
}
</style>
