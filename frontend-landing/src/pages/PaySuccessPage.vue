<script setup lang="ts">
// return_url ЮKassa (D-55 + волна 6, `24-wave6-spec.md` 4.2 п. 7, решение 4.8 п. 2). Токен оплаты
// живёт только в памяти страницы оплаты и после перехода на ЮKassa уже потерян, поэтому здесь
// без опроса: доступ и пакеты зачисляет вебхук независимо от этой страницы, а включение видно в
// приложении (тост) и в боте («Оплата прошла»).
</script>

<template>
  <section class="page">
    <div class="container page__inner">
      <header class="page__head">
        <h1 class="page__title">Оплата принята</h1>
      </header>

      <p class="ps__text">
        Доступ или примерки включатся в течение пары минут, приложение и бот сообщат. Страницу можно
        закрыть.
      </p>
      <p class="ps__text ps__muted">
        Не включилось за полчаса? Напиши нам:
        <a href="mailto:support@swapswap.ru">support@swapswap.ru</a>, второй раз платить не нужно.
      </p>

      <a href="/open" class="btn btn--primary ps__open">Открыть SWAP</a>
      <RouterLink to="/pay" class="ps__back">← К оплате</RouterLink>
    </div>
  </section>
</template>

<style scoped>
.page {
  padding-top: calc(68px + clamp(1.6rem, 5vw, 3.2rem));
  padding-bottom: clamp(3.5rem, 8vw, 6rem);
}
.page__inner { max-width: 560px; display: grid; justify-items: start; }
.page__title {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-3);
  letter-spacing: -0.015em;
  line-height: 1.1;
  color: var(--ink);
}
.ps__text { margin-top: 1rem; font-size: var(--step-0); line-height: 1.6; color: var(--ink); }
.ps__muted { color: var(--muted); font-size: var(--step--1); }
.ps__text a { color: var(--primary-deep); }
.ps__open { margin-top: 1.6rem; min-height: 54px; }
.ps__back {
  display: inline-flex;
  align-items: center;
  margin-top: 0.8rem;
  min-height: 44px;
  font-weight: 500;
  font-size: var(--step--1);
  color: var(--primary-deep);
}
</style>
