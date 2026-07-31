<script setup lang="ts">
import { ref } from 'vue'
import PickupRequestModal from './PickupRequestModal.vue'

/**
 * Третья секция разреза: офлайн-услуга «приедем и заберём».
 *
 * Стоит ПОСЛЕ блока установки осознанно: тот, кто дочитал сюда, установку уже пропустил, и
 * оффер ловит его вместо потери. Поставить раньше — значит менять дешёвую установку на
 * дорогой выезд (три гейта из четырёх сошлись на этом, 2026-07-31).
 *
 * Четвёртая редакция (owner дважды: «не нравится»). Первые три спорили о том, где стоит кнопка,
 * а мешала не кнопка: блок был единственным на странице БЕЗ изображения и без цвета, то есть
 * серо-розовой плитой текста в самом низу. Плита снята совсем. Держит блок теперь одна фраза,
 * набранная Unbounded'ом прямо на бумаге страницы: на этой странице так не набрано больше
 * ничего, кроме hero и финального SWAP, и этого хватает, чтобы секция читалась как реплика,
 * а не как ещё один абзац.
 *
 * Почему НЕ как соседи: розовый drenched занят «Баллами», белая рама с фото — примеркой,
 * стопка кадров на бумаге — гардеробом. Здесь нет ни плиты, ни рамы, ни карточек.
 * Кнопка призрачная, не чёрная: на мобиле снизу висит основной док «Забрать APK», две чёрные
 * кнопки дрались бы за один палец. Подписи под кнопкой нет — owner её удалил, не возвращать.
 *
 * Про баллы сказано прямо и в ink, а не мелким серым: вещи публикуются от аккаунта SWAP, и
 * дарителю баллы не идут. Условие стоит вплотную над кнопкой — ровно там, где человек решает,
 * жать ли её.
 */
const modalOpen = ref(false)
</script>

<template>
  <section class="pk">
    <div class="pk__inner container">
      <!-- Панч-слово вынесено на свою строку со сдвигом (жест wordmark'а, где нижний SWAP
           смещён вправо) и заканчивается точкой: это сказанная фраза, а не заголовок-вывеска.
           NBSP держит «и» при «выложим» — на узком экране союз не остаётся в конце строки. -->
      <h2 class="pk__say reveal">
        Заберём и&nbsp;выложим<span class="pk__hot">сами.</span>
      </h2>

      <div class="pk__grid reveal">
        <div class="pk__near">
          <p class="pk__punch">Ты просто открываешь дверь.</p>
          <p class="pk__note">
            Приедем, заберём вещи, сфотографируем и поставим в ленту. Подойдёт чистая одежда в
            хорошем состоянии: та, что ещё поживёт в чьём-то гардеробе.
          </p>
          <p class="pk__note">
            Сначала перезвоним и всё обсудим, время выбираешь ты. Пока приезжаем только по Казани.
          </p>
        </div>

        <div class="pk__act">
          <p class="pk__fine">
            Баллов за эти вещи не будет: в ленту они уходят от аккаунта SWAP, а не от твоего. Зато
            ни фотографировать, ни переписываться, ни встречаться не придётся.
          </p>
          <button type="button" class="btn btn--ghost pk__btn" @click="modalOpen = true">
            Оставить заявку
          </button>
        </div>
      </div>
    </div>

    <PickupRequestModal v-model:open="modalOpen" />
  </section>
</template>

<style scoped>
.pk {
  padding-block: clamp(3.2rem, 8vw, 6rem);
}
/* Ширину берёт .container (1120 + gutter), а не собственная банда с margin-inline: у соседних
   секций края плит, здесь края текста — блок должен сидеть на общей колонке страницы. */
.pk__inner {
  display: grid;
}

/* Одна фраза, набранная так, что она сама работает картинкой: Unbounded 800 на бумаге, без
   плиты и без рамы. Ступень выше обычной h2 страницы (step-3), но заметно ниже финального
   мега-SWAP в CTA (6.5rem, uppercase, по центру) — услуга не спорит с главной кнопкой. */
.pk__say {
  font-family: var(--font-display);
  font-weight: 800;
  font-size: clamp(2.15rem, 1.2rem + 2.9vw, 3.4rem);
  line-height: 1.02;
  letter-spacing: -0.035em; /* пол DESIGN.md = -0.045em, держимся выше */
  text-wrap: balance;
}
.pk__hot {
  display: block;
  margin-left: 0.85em; /* сдвиг заметный: 0.14em читался как случайность вёрстки */
  color: var(--accent-deep); /* 4.98:1 на --bg */
}

/* Единственная линия в блоке: делит «сказанное» и «подробности», и от неё же висят обе
   колонки низа. Полноширинная — это разделитель секции, а не side-stripe у карточки. */
.pk__grid {
  margin-top: clamp(1.4rem, 3.5vw, 2rem);
  padding-top: clamp(1.2rem, 3vw, 1.7rem);
  border-top: 1px solid var(--line);
  display: grid;
  gap: clamp(1.9rem, 5vw, 2.3rem);
}
@media (min-width: 820px) {
  .pk__grid {
    grid-template-columns: minmax(0, 1.06fr) minmax(0, 0.94fr);
    gap: clamp(2.4rem, 6vw, 5rem);
  }
}

.pk__punch {
  font-size: var(--step-1);
  font-weight: 600;
  color: var(--ink);
  max-width: 24ch;
}
.pk__note {
  margin-top: 0.8rem;
  color: var(--muted); /* 5.27:1 на --bg */
  font-size: var(--step-0);
  max-width: 46ch;
}

.pk__act {
  display: grid;
  align-content: start;
  justify-items: start;
  gap: clamp(1.1rem, 3vw, 1.4rem);
}
/* Условие набрано ink и ступенью основного текста, а не сносок: это не мелкий шрифт под
   звёздочкой, а часть сделки, и человек читает его прямо перед нажатием. */
.pk__fine {
  color: var(--ink);
  font-size: var(--step-0);
  max-width: 42ch;
}
.pk__btn {
  min-height: 52px; /* тач-таргет с запасом, но ниже 56 у primary «Скачать» */
  padding-inline: 1.5rem;
}

/* Панч-слово приходит на такт позже основной строки — так человек добавляет главное слово в
   конце фразы. Только поверх уже видимого дефолта (html.js ставит инлайн-скрипт в index.html)
   и только при no-preference. */
@media (prefers-reduced-motion: no-preference) {
  html.js .pk__say .pk__hot {
    opacity: 0;
    transform: translateY(0.18em);
    transition:
      opacity var(--dur-3) var(--ease-out) 0.18s,
      transform var(--dur-3) var(--ease-out) 0.18s;
  }
  html.js .pk__say.is-in .pk__hot {
    opacity: 1;
    transform: none;
  }
}
</style>
