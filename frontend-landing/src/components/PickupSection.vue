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
 * Выглядит НЕ как две секции выше: это не фича продукта, а услуга, поэтому утопленная полоса,
 * а не белая рама с фото. Кнопка призрачная, не чёрная: на мобиле снизу висит основной док
 * «Забрать APK», две чёрные кнопки дрались бы за один палец.
 *
 * Про баллы сказано прямо. Раньше блок обещал «баллы за вещи зависят от количества и
 * состояния» — по решению владельца вещи публикуются от аккаунта SWAP, и дарителю баллы не
 * идут. Промолчать про это значило бы оставить в живых обещание, которого мы не исполняем.
 */
const modalOpen = ref(false)
</script>

<template>
  <section class="pickup">
    <div class="pickup__band reveal">
      <div class="pickup__copy">
        <h2 class="pickup__h2">Заберём и выложим сами</h2>
        <p class="pickup__text">
          Руки не доходят разобрать шкаф - приедем, заберём вещи, сфотографируем и выложим за
          тебя. Подойдут чистые вещи в хорошем состоянии: те, что ещё поживут в чьём-то
          гардеробе.
        </p>
        <p class="pickup__text">
          Сначала перезвоним и всё обсудим - время выбираешь ты. Пока приезжаем по Казани.
        </p>
        <p class="pickup__points">
          Баллов за эти вещи не будет: выкладываем их от аккаунта SWAP, а не от твоего. Зато
          тебе не нужно делать ничего - ни фотографировать, ни переписываться, ни встречаться.
        </p>
      </div>

      <div class="pickup__cta">
        <button type="button" class="btn btn--ghost" @click="modalOpen = true">
          Оставить заявку
        </button>
        <span class="pickup__micro">Пока бесплатно, для первых пользователей</span>
      </div>
    </div>

    <PickupRequestModal v-model:open="modalOpen" />
  </section>
</template>

<style scoped>
.pickup {
  padding-block: clamp(2rem, 5vw, 3.5rem);
}

/* Утопленная полоса: тише и белой рамы примерки, и розового блока баллов — услуга не должна
   кричать громче самого продукта. */
.pickup__band {
  /* Не .container: он даёт max-width + auto, но ниже 1120px фон дотягивался до края экрана,
     а соседние банды (примерка, баллы) сидят на margin-inline: clamp(8px, 2vw, 16px). Ломалось
     ровно на мобильных ширинах, где вся аудитория (замерено гейтом). */
  width: min(1120px, 100% - 2 * clamp(8px, 2vw, 16px));
  margin-inline: auto;
  background: var(--surface-sunk);
  border-radius: clamp(20px, 3vw, 32px);
  padding: clamp(1.5rem, 4vw, 2.6rem);
  display: grid;
  gap: clamp(1.1rem, 3vw, 1.6rem);
}

.pickup__h2 {
  font-size: var(--step-2);
  max-width: 18ch;
}
.pickup__text {
  margin-top: 0.7rem;
  color: var(--muted);
  font-size: var(--step-0);
  max-width: 58ch;
}
/* Строка про баллы — не сноска: человек должен увидеть её до того, как нажмёт кнопку.
   Отделена линией, а не жирностью: мелкий болд читался бы как предупреждение, хотя это
   просто честное условие услуги. */
.pickup__points {
  margin-top: 1.1rem;
  padding-top: 1rem;
  border-top: 1px solid color-mix(in srgb, var(--ink) 12%, transparent);
  color: var(--ink);
  font-size: var(--step-0); /* ступень сносок противоречила бы смыслу: это условие, не мелкий шрифт */
  max-width: 58ch;
}

.pickup__cta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.9rem;
}
.pickup__micro {
  font-size: var(--step--1);
  font-weight: 600;
  /* primary-deep, а не accent-deep: на утопленном фоне тот давал 4.53 при пороге 4.5 —
     запас 0.03. Здесь 5.22, и это тот же цвет, которым набрана кнопка рядом. */
  color: var(--primary-deep);
}

@media (min-width: 900px) {
  .pickup__band {
    grid-template-columns: 1.35fr auto;
    align-items: start;
    gap: clamp(2rem, 4vw, 3rem);
  }
  .pickup__cta {
    flex-direction: column;
    align-items: center;
    text-align: center;
  }
  .pickup__micro {
    max-width: 20ch;
  }
}
</style>
