<script setup lang="ts">
// Первая из трёх секций, на которые разрезан бывший SafetySection (он мешал в одном блоке
// примерку, гардероб и офлайн-услугу — три разные мысли и три разные цели, owner 2026-07-31).
//
// Приём оставлен прежний: фото в раме слева, текст справа. Он уже работает, и пальто на кадре
// ровно про примерку. Соседние две секции сделаны ИНАЧЕ намеренно: три одинаковые рамы подряд
// читались бы как шаблон, а не как рассказ.
const photo =
  'https://images.unsplash.com/photo-1539533113208-f6df8cc8b543?w=1600&h=1000&fit=crop&crop=entropy&q=80&auto=format'
</script>

<template>
  <section class="tryon">
    <div class="tryon__frame reveal">
      <div
        class="tryon__media"
        :style="{ backgroundImage: `url(${photo})` }"
        role="img"
        aria-label="Девушка в бежевом пальто, кадр крупным планом"
      />

      <div class="tryon__panel">
        <h2 class="tryon__h2">Примерь, не выходя из дома</h2>
        <p class="tryon__lead">
          Понравилась вещь в ленте - примерь её на себе. Видно, твоё или мимо, ещё до переписки.
        </p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.tryon {
  padding-block: clamp(2.5rem, 6vw, 4.5rem);
}

/* Рама повторяет PointsSection по gutter и радиусу — два вложенных блока подряд должны
   читаться одним ритмом, а не спорить краями. */
.tryon__frame {
  margin-inline: clamp(8px, 2vw, 16px);
  border-radius: clamp(24px, 4vw, 40px);
  overflow: clip;
  background: var(--surface);
  box-shadow: var(--shadow-float);
  display: grid;
  grid-template-rows: auto auto;
}

.tryon__media {
  background-size: cover;
  background-position: 50% 36%;
  min-height: clamp(190px, 46vw, 280px);
  box-shadow: inset 0 -1px 0 var(--line);
}

/* Текст живёт на плотной поверхности: ни одна строка не едет по фото, поэтому контраст
   гарантирован структурно, а не подбором. */
.tryon__panel {
  padding: clamp(1.7rem, 4.5vw, 3.2rem);
  display: grid;
  align-content: center;
  gap: clamp(0.7rem, 2vw, 1rem);
}
.tryon__h2 {
  font-size: var(--step-3);
  max-width: 16ch;
}
.tryon__lead {
  color: var(--muted);
  font-size: var(--step-1);
  max-width: 40ch;
}

@media (min-width: 860px) {
  .tryon__frame {
    grid-template-rows: none;
    grid-template-columns: 0.82fr 1fr;
    align-items: stretch;
  }
  .tryon__media {
    min-height: 100%;
    box-shadow: inset -1px 0 0 var(--line);
  }
}
</style>
