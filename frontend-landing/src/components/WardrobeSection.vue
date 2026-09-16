<script setup lang="ts">
import { items } from '../data/items'
import model800 from '../assets/tryon-sweater-800.webp'
import model1400 from '../assets/tryon-sweater-1400.webp'

/**
 * Гардероб и примерка одной секцией (owner 2026-07-31: «попробуй объединить»).
 *
 * Раньше это были две соседние секции. Исходный SafetySection резали на три, потому что он
 * мешал три РАЗНЫЕ мысли — примерку, гардероб и офлайн-забор вещей. Но примерка и гардероб —
 * одна мысль: твои вещи живут в телефоне, и любую можно примерить. Офлайн-забор остаётся
 * отдельной секцией, он про другое.
 *
 * Слияние обязано что-то УБРАТЬ, иначе это два блока под общим заголовком. Убрана вложенная
 * карточка вещи, которая в отдельной секции примерки лежала на углу портрета и показывала
 * «вот эта вещь из ленты». Теперь её роль играет сама полка: свитер на ней стоит верхним, и
 * он же надет на портрете. Дублировать его третьим кадром незачем.
 *
 * Композиция — рассказ слева направо: полка (много вещей) → портрет (одна, надетая). Размерный
 * скачок и делает повествование, поэтому портрет заметно крупнее карточек. Ряд выровнен по
 * низу: вещи стоят на общей линии, как на настоящей полке.
 *
 * Ровная сетка одинаковых карточек тут запрещена (DESIGN.md, Don't): лёгкий разнобой по
 * наклону и высоте — это «полка», а не витрина каталога.
 *
 * Модель на портрете синтетическая (fashn product-to-model из нашего же товарного кадра), не
 * портрет живого человека со стока: чужое изображение на лендинг не попадает, ст. 152.1 ГК не
 * задевается.
 */

// Порядок задан вручную, а не взят из колоды. Причина — в z-index'ах ниже: они растут к
// последней карточке, поэтому ПОСЛЕДНЯЯ лежит сверху стопки и видна целиком, а первая сильнее
// всех перекрыта. Значит порядок решает, что человек увидит раньше всего.
//   · сверху — кремовый свитер: он в палитре и это та самая вещь, которую портрет показывает
//     надетой, так что полка и примерка узнаются друг в друге;
//   · кроссовки уведены в середину: их кадр самый тёмный из пяти (вещь стоит на деревянном
//     полу), и верхней карточкой он перетягивал взгляд — ровно та же беда, что была у прежнего
//     кадра на газоне, только тоном, а не цветом;
//   · платье первым: единственный лайфстайл-кадр набора, и слева он прикрыт соседкой.
// Пальто в полку не входит: его кадр — фрагмент пояса у холодной серо-синей кирпичной стены,
// то есть и не вещь целиком, и мимо палитры.
const SHELF_ORDER = ['dress', 'sneakers', 'bag', 'jeans', 'sweater']
const shelf = SHELF_ORDER.map((id) => items.find((i) => i.id === id)).filter(
  (i): i is (typeof items)[number] => Boolean(i),
)
const tilt = [-1.6, 0.9, -0.6, 1.4, -1.1]
</script>

<template>
  <section class="wr">
    <div class="wr__inner container">
      <div class="wr__copy reveal">
        <h2 class="wr__h2">Свой гардероб в телефоне</h2>
        <p class="wr__lead">
          Добавь свою одежду из галереи и собирай из неё образы. Чужую вещь из ленты добавь в
          гардероб и примерь на себе, не выходя из дома. Видно, твоё или мимо, ещё до переписки.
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
          <picture>
            <source type="image/avif" :srcset="it.photo.avif" />
            <img :src="it.photo.webp" :alt="`${it.title}, ${it.cond}`" loading="lazy" decoding="async" />
          </picture>
        </li>
      </ul>

      <figure class="wr__worn reveal">
        <img
          :src="model1400"
          :srcset="`${model800} 800w, ${model1400} 1400w`"
          sizes="(min-width: 900px) 340px, 62vw"
          width="1400"
          height="1875"
          alt="Девушка в том же кремовом вязаном свитере - результат примерки"
          loading="lazy"
          decoding="async"
        />
        <!-- Подпись честная: кадр сгенерирован приложением, а не снят. Она же связывает
             портрет с полкой словами, а не только совпадением вещи. -->
        <figcaption class="wr__cap">Свитер с полки - и он же после примерки в приложении</figcaption>
      </figure>
    </div>
  </section>
</template>

<style scoped>
.wr {
  padding-block: clamp(2.4rem, 6vw, 4rem);
}
.wr__inner {
  display: grid;
  gap: clamp(1.6rem, 4vw, 2.4rem);
}

.wr__h2 {
  font-size: var(--step-3);
  max-width: 15ch;
  text-wrap: balance;
}
.wr__lead {
  margin-top: 0.7rem;
  color: var(--muted); /* 5.27:1 на --bg */
  font-size: var(--step-1);
  max-width: 52ch;
}

/* Полка: горизонтальная лента с прокруткой на узких экранах — это честнее, чем сжимать
   пять кадров до почтовых марок. Стопка появляется, когда для неё есть место. */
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
/* <picture> — только переключатель формата (AVIF → WebP), своей коробки ему не положено. */
.wr__item picture {
  display: contents;
}
.wr__item img {
  width: 100%;
  aspect-ratio: 3 / 4;
  object-fit: cover;
}

/* Портрет — итог рассказа, поэтому крупнее карточек и без наклона: наклон принадлежит полке. */
.wr__worn {
  margin: 0;
  width: min(62vw, 300px);
}
.wr__worn img {
  display: block;
  width: 100%;
  height: auto;
  border-radius: var(--r-xl);
}
.wr__cap {
  margin-top: 0.7rem;
  color: var(--muted);
  font-size: var(--step--1);
  max-width: 34ch;
}

@media (min-width: 900px) {
  /* Портрет вдвое выше карточек полки, поэтому ряд «полка → портрет» по общей нижней линии
     оставлял над полкой пустое поле в четверть экрана. Вместо ряда — сетка: текст и полка
     идут друг под другом слева, портрет держит правую колонку на всю высоту и этим полем
     распоряжается. Порядок чтения остаётся тем же: сначала вещи, потом одна из них надетая. */
  .wr__inner {
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas:
      'copy worn'
      'shelf worn';
    align-items: start;
    column-gap: clamp(1.5rem, 4vw, 3.5rem);
    row-gap: clamp(1rem, 3vw, 1.8rem);
  }
  .wr__copy {
    grid-area: copy;
  }
  .wr__worn {
    grid-area: worn;
    align-self: end;
  }
  /* На широком экране лента превращается в СТОПКУ: вещи заходят друг на друга, как на полке.
     Ровный ряд одинаковых карточек здесь читался бы как каталог (и обрезался бы по краю
     колонки — пять кадров в ряд не помещаются), а стопка помещается целиком и остаётся
     похожей на шкаф. */
  .wr__shelf {
    grid-area: shelf;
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
  .wr__worn {
    width: clamp(260px, 26vw, 340px);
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
