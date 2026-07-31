<script setup lang="ts">
import { items } from '../data/items'

/**
 * Вторая секция разреза: виртуальный гардероб (D-66).
 *
 * Подача СПЕЦИАЛЬНО другая, чем у примерки. Там фото в раме, здесь — вещи прямо на бумаге
 * страницы: секция показывает механику буквально («вот твои вещи в телефоне»), а не
 * иллюстрирует её сток-фотографией шкафа. Кадры те же, что в свайп-ленте, поэтому браузер
 * берёт их из кэша, а человек узнаёт вещи, которые уже видел выше.
 *
 * Ровная сетка одинаковых карточек тут запрещена (DESIGN.md, Don't): лёгкий разнобой по
 * наклону и высоте — это «полка», а не витрина каталога.
 */
// Пальто исключено: этот же кадр стоит фоном в секции примерки выше, и на широком экране
// оба видны разом — повтор читается как переиспользованный сток (гейты 2026-07-31).
const shelf = items.filter((i) => i.id !== 'coat').slice(0, 5)
const tilt = [-1.6, 0.9, -0.6, 1.4, -1.1]
</script>

<template>
  <section class="wr">
    <div class="wr__inner container">
      <div class="wr__copy reveal">
        <h2 class="wr__h2">Свой гардероб в телефоне</h2>
        <p class="wr__lead">
          Сфотографируй свою одежду и собирай из неё образы. Чужую вещь из ленты можно добавить
          в гардероб и посмотреть, как она впишется.
        </p>
      </div>

      <!-- tabindex/role: горизонтальный скроллер без фокусируемых потомков Chrome фокусирует
           сам, а Firefox и Safari — нет, и до дальних вещей с клавиатуры не добраться. -->
      <ul class="wr__shelf reveal" tabindex="0" role="group" aria-label="Вещи из гардероба">
        <li
          v-for="(it, i) in shelf"
          :key="it.id"
          class="wr__item"
          :style="{ '--tilt': `${tilt[i % tilt.length]}deg` }"
        >
          <img :src="it.photo" :alt="`${it.title}, ${it.cond}`" loading="lazy" decoding="async" />
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.wr {
  padding-block: clamp(2rem, 5vw, 3.5rem);
}
.wr__inner {
  display: grid;
  gap: clamp(1.4rem, 4vw, 2.4rem);
}

.wr__h2 {
  font-size: var(--step-3);
  max-width: 15ch;
}
.wr__lead {
  margin-top: 0.7rem;
  color: var(--muted);
  font-size: var(--step-1);
  max-width: 44ch;
}

/* Полка: горизонтальная лента с прокруткой на узких экранах — это честнее, чем сжимать
   пять кадров до почтовых марок. Сетка появляется, когда для неё есть место. */
.wr__shelf {
  list-style: none;
  margin: 0;
  /* Без этого флекс растягивает нечётные карточки на высоту соседок со сдвигом, а картинка
     держит жёсткое соотношение — под фото вылезает полоса фона, и задуманный разнобой
     превращается в ровный ряд с белыми хвостами (замерено гейтом). */
  align-items: flex-start;
  padding: 0.6rem 0 1rem;
  display: flex;
  gap: clamp(0.6rem, 2vw, 1rem);
  overflow-x: auto;
  overscroll-behavior-x: contain;
  scroll-snap-type: x proximity;
  -webkit-overflow-scrolling: touch;
  scrollbar-width: none;
}
.wr__shelf::-webkit-scrollbar {
  display: none;
}

.wr__item {
  flex: 0 0 clamp(126px, 34vw, 168px);
  scroll-snap-align: start;
  border-radius: var(--r-md);
  overflow: clip;
  background: var(--surface);
  box-shadow: var(--shadow-card);
  transform: rotate(var(--tilt));
  transition: transform var(--dur-2) var(--ease-out);
}
/* Вторая и четвёртая чуть ниже — полка живая, а не выровненная по линейке. */
.wr__item:nth-child(even) {
  margin-top: clamp(10px, 2.5vw, 18px);
}
.wr__item:hover {
  transform: rotate(0deg) translateY(-4px);
}
.wr__item img {
  width: 100%;
  aspect-ratio: 3 / 4;
  object-fit: cover;
}

@media (min-width: 900px) {
  .wr__inner {
    /* minmax(0, …) обязателен: по умолчанию fr-колонка не уже своего содержимого, и стопка
       с отрицательными отступами выдавливала текстовую колонку в 200px — заголовок рассыпался
       по слову на строку. */
    grid-template-columns: minmax(0, 0.8fr) minmax(0, 1.2fr);
    align-items: center;
    gap: clamp(2rem, 5vw, 4rem);
  }
  /* На широком экране лента превращается в СТОПКУ: вещи заходят друг на друга, как на полке.
     Ровный ряд одинаковых карточек здесь читался бы как каталог (и обрезался бы по краю
     колонки — пять кадров в ряд не помещаются), а стопка помещается целиком и остаётся
     похожей на шкаф. */
  .wr__shelf {
    overflow: visible;
    padding-block: 1.4rem;
    scroll-snap-type: none;
    /* Зазор обнуляем: расстояние между вещами теперь задаёт нахлёст, а не gap. Оставленный
       gap складывался с отрицательным отступом, стопка получалась шире колонки и уезжала
       за правый край. */
    gap: 0;
    justify-content: center;
  }
  .wr__item {
    flex-basis: clamp(120px, 11.7vw, 150px);
  }
  .wr__item + .wr__item {
    /* Нахлёст примерно на четверть: больше — и вещи перестают узнаваться, стопка
       превращается в набор обрезков. */
    margin-left: clamp(-2.6rem, -3.1vw, -2rem);
  }
  /* Ближняя вещь перекрывает дальнюю — иначе стопка распадается на плоские прямоугольники. */
  .wr__item:nth-child(1) { z-index: 1; }
  .wr__item:nth-child(2) { z-index: 2; }
  .wr__item:nth-child(3) { z-index: 3; }
  .wr__item:nth-child(4) { z-index: 4; }
  .wr__item:nth-child(5) { z-index: 5; }
  .wr__item:hover {
    z-index: 6;
  }
}

@media (prefers-reduced-motion: reduce) {
  /* Наклон в покое — это рисунок, а не движение: гасим только переходы и подъём по ховеру,
     иначе полка превращается в ровный каталог именно у тех, кто просил меньше анимации. */
  .wr__item {
    transition: none;
  }
  .wr__item:hover {
    transform: rotate(var(--tilt));
  }
  .wr__shelf {
    scroll-snap-type: none;
  }
}
</style>
