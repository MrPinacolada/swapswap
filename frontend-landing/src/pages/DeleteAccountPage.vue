<script setup lang="ts">
// Static page for Google Play's "account deletion" requirement: a direct URL
// describing how a user deletes the account in-app and without the app.
// Content mirrors the retention rules of the Privacy Policy (/legal/privacy).
</script>

<template>
  <section class="page">
    <div class="container page__inner">
      <RouterLink to="/" class="page__back">
        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
          <path
            d="M14 6l-6 6 6 6"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
        На главную
      </RouterLink>

      <header class="page__head">
        <h1 class="page__title">Удаление аккаунта и данных</h1>
      </header>

      <div class="page__doc">
        <p class="da__lead">
          Аккаунт SWAPSWAP можно удалить в любой момент — прямо из приложения или, если его
          нет под рукой, по письму. Ниже оба способа.
        </p>

        <h2 class="da__h2">В приложении — самый быстрый способ</h2>
        <ol class="da__steps">
          <li>Открой <strong>Профиль → «Удалить аккаунт»</strong> и подтверди удаление.</li>
          <li>Вход в аккаунт блокируется сразу же.</li>
          <li>
            В течение <strong>30 дней</strong> аккаунт можно восстановить — просто войди
            снова по своему номеру телефона. Удалённые данные (Шкаф, фото, образы, переписка с
            Нитью, мудборд) при этом не возвращаются, согласия запрашиваются заново.
          </li>
          <li>
            После 30 дней профиль и данные полностью удаляются или обезличиваются —
            в сроки, описанные в Политике конфиденциальности.
          </li>
        </ol>

        <h2 class="da__h2">Без приложения</h2>
        <p>
          Напиши нам на
          <a href="mailto:support@swapswap.ru">support@swapswap.ru</a> с просьбой удалить
          аккаунт и укажи номер телефона, на который он зарегистрирован, — запрос должен
          прийти от владельца аккаунта. Мы обработаем его в течение
          <strong>10 рабочих дней</strong> и подтвердим удаление ответным письмом.
        </p>

        <!-- Сроки вынесены на саму страницу, а не оставлены ссылкой: Google требует, чтобы
             человек видел судьбу своих данных прямо на странице удаления, без перехода в
             политику (Play Data safety, подача 13.08.2026). Цифры — зеркало раздела 6
             политики 2.0; при их правке синхронизировать оба текста. -->
        <h2 class="da__h2">Что происходит с данными</h2>
        <p>
          Часть данных исчезает сразу вместе с аккаунтом, часть живёт ещё какое-то время —
          либо чтобы вы успели передумать, либо потому что этого требует закон:
        </p>
        <ul class="da__list">
          <li>
            <strong>Сразу:</strong> фото для примерки, образы и видео на нём, фото вещей и Шкаф,
            переписка с Нитью, мудборд и коллажи, мерки и дата рождения, действия в ленте
            магазинов и профиль вкуса.
          </li>
          <li>
            <strong>Номер телефона</strong> — через 30 дней после удаления превращается в
            необратимый хэш, через 365 дней хэш удаляется.
          </li>
          <li>
            <strong>Отметка о бесплатных возможностях</strong> (необратимый хэш номера без связи
            с аккаунтом) — хранится, чтобы бесплатное не выдавалось повторно.
          </li>
          <li>
            <strong>Платежи и доступ</strong> — в сроки, которые требует закон о налогах и защите
            прав потребителей. Оплаченный доступ при удалении прекращается, деньги за
            неиспользованное возвращаем по заявлению.
          </li>
          <li>
            <strong>Жалобы на ответы Нити и коллажи</strong> — 90 дней без связи с аккаунтом.
          </li>
          <li>
            <strong>Статистика использования</strong> — связь с человеком снимается сразу, сами
            записи удаляются в течение 12 месяцев.
          </li>
          <li>
            <strong>Копии у сервисов за рубежом</strong> (обработка фото и ответов Нити) хранятся
            по их правилам; удалить их мы не можем гарантировать.
          </li>
        </ul>
        <p>
          Полные формулировки и правовые основания —
          <RouterLink to="/legal/privacy">в Политике конфиденциальности</RouterLink>.
        </p>
      </div>
    </div>
  </section>
</template>

<style scoped>
/* Same quiet long-form scaffold as LegalPage: header clearance + one reading column. */
.page {
  padding-top: calc(68px + clamp(1.6rem, 5vw, 3.2rem));
  padding-bottom: clamp(3.5rem, 8vw, 6rem);
}
.page__inner { max-width: 760px; }

.page__back {
  display: inline-flex;
  align-items: center;
  gap: 0.35em;
  min-height: 44px;
  font-weight: 500;
  font-size: var(--step--1);
  color: var(--primary-deep);
  text-decoration-color: color-mix(in srgb, var(--primary-deep) 35%, transparent);
  text-underline-offset: 3px;
  transition: text-decoration-color var(--dur-1) var(--ease-out);
}
.page__back:hover { text-decoration-color: var(--primary-deep); }
.page__back svg { flex: none; }

.page__head { margin-top: clamp(0.8rem, 2vw, 1.4rem); }
.page__title {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-3);
  letter-spacing: -0.015em;
  line-height: 1.1;
  color: var(--ink);
}

/* Reading column — mirrors LegalArticle's measure and rhythm. */
.page__doc { margin-top: clamp(1.6rem, 4vw, 2.4rem); max-width: 68ch; color: var(--ink); }
.page__doc > * + * { margin-top: 0.9rem; }
.page__doc p { font-size: var(--step-0); line-height: 1.65; }
.page__doc strong { font-weight: 700; }

.da__lead { color: var(--muted); }
.da__h2 {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-1);
  line-height: 1.2;
  color: var(--ink);
  margin-top: 1.8rem;
}

/* A real ordered flow — the numbers carry meaning (step order), quiet markers. */
.da__steps {
  margin-top: 0.7rem;
  padding-left: 1.5rem;
  display: grid;
  gap: 0.6rem;
}
.da__steps li {
  font-size: var(--step-0);
  line-height: 1.6;
  padding-left: 0.25rem;
}
.da__steps li::marker {
  color: var(--primary);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

/* Сроки хранения: перечень без порядка — читается вразнобой, метрики те же, что у шагов. */
.da__list {
  margin-top: 0.7rem;
  padding-left: 1.5rem;
  display: grid;
  gap: 0.6rem;
}
.da__list li {
  font-size: var(--step-0);
  line-height: 1.6;
  padding-left: 0.25rem;
}
.da__list li::marker { color: var(--primary); }
</style>
