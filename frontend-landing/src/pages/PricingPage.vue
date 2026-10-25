<script setup lang="ts">
// Публичная витрина цен. Живёт отдельно от /pay сознательно: касса требует SMS-вход, а цены
// обязаны читаться без авторизации — и проверяющим из ЮKassa при верификации магазина, и
// человеку, который просто хочет знать «сколько это стоит».
//
// Прайс НЕ хардкодим: единственный источник — конфиг бэка через публичный /billing/products.
// Иначе скриншот для платёжного провайдера рано или поздно разойдётся с реальным списанием.
import { computed, onMounted, ref } from 'vue'

import {
  billingCatalog,
  type BillingCatalog,
  type BillingProduct,
  type PeriodProduct,
} from '../lib/billing'
import { perUnit, plural, rub } from '../lib/format'
import { MERCHANT } from '../lib/merchant'

const catalog = ref<BillingCatalog | null>(null)
const failed = ref(false)

const tryonPacks = computed<BillingProduct[]>(() =>
  (catalog.value?.products ?? []).filter((p) => p.wallet === 'tryon'),
)
const lookPacks = computed<BillingProduct[]>(() =>
  (catalog.value?.products ?? []).filter((p) => p.wallet === 'look'),
)
// Волна 6: доступ на 30 дней — те же строки «что входит», что в приложении и боте (3.1).
const periods = computed<PeriodProduct[]>(() => catalog.value?.periods ?? [])
const planName = (plan: string) => (plan === 'pro' ? 'Pro' : 'Basic')
// Бесплатное у нового пользователя. Нулевое не печатаем: в 2.0 стартовых примерок вещи нет
// (`tryon_welcome_credits_2_0`), и строка «0 примерок вещи» читалась бы как издёвка.
const freeParts = computed(() => {
  const c = catalog.value
  if (!c) return []
  return [
    { count: c.free_tryon_credits, what: 'вещи' },
    { count: c.free_look_credits, what: 'образа' },
  ].filter((p) => p.count > 0)
})

onMounted(async () => {
  try {
    catalog.value = await billingCatalog()
  } catch {
    failed.value = true
  }
})
</script>

<template>
  <section class="pr">
    <div class="container pr__inner">
      <RouterLink to="/" class="pr__back">← На главную</RouterLink>

      <header class="pr__head">
        <h1 class="pr__title">Цены</h1>
        <p v-if="periods.length" class="pr__lead">
          Платное в SWAPSWAP: <strong>доступ на 30 дней</strong> (образ на тебе каждое утро,
          примерки и Нить) и <strong>пакеты примерок</strong>. Автопродления нет: срок оплачивается
          заново, когда захочешь.
        </p>
        <p v-else class="pr__lead">
          Платная в SWAPSWAP одна функция: <strong>виртуальная примерка</strong>. Приложение
          показывает выбранную вещь на твоей фотографии, чтобы не гадать, сядет ли она.
        </p>
      </header>

      <!-- Сначала отвечаем на главный вопрос: а надо ли вообще платить. -->
      <p v-if="freeParts.length" class="pr__free">
        Бесплатно у каждого нового пользователя:
        <template v-for="(part, i) in freeParts" :key="part.what"
          ><template v-if="i"> и </template
          ><strong
            >{{ part.count }} {{ plural(part.count, 'примерка', 'примерки', 'примерок') }}</strong
          >
          {{ part.what }}</template
        >. Пакеты нужны только когда бесплатные закончились.
      </p>

      <div v-if="failed" class="pr__failed" role="status">
        Не удалось загрузить актуальный прайс. Полный перечень пакетов и цен есть в
        <RouterLink to="/legal/oferta">публичной оферте</RouterLink>, либо напиши нам на
        <a :href="`mailto:${MERCHANT.email}`">{{ MERCHANT.email }}</a>.
      </div>

      <!-- Волна 6: доступ на 30 дней. Только когда продаётся (флаг на сервере). -->
      <section v-if="periods.length" class="pr__block" aria-labelledby="pr-access">
        <h2 id="pr-access" class="pr__h2">Доступ на 30 дней</h2>
        <p class="pr__note">Оплата сразу за 30 дней. Автопродления нет.</p>
        <ul class="pr__list">
          <li v-for="p in periods" :key="p.key" class="pr__row pr__row--period">
            <span class="pr__count">{{ planName(p.plan) }}</span>
            <span class="pr__per">{{ p.days }} дней</span>
            <span class="pr__price display">{{ rub(p.price_rub) }}</span>
            <ul class="pr__includes">
              <li v-for="line in p.includes" :key="line">{{ line }}</li>
            </ul>
          </li>
        </ul>
      </section>

      <!-- Примерка вещи: плоский прайс-лист на бумаге. Цена — крупно, Unbounded (по DESIGN.md
           он зарезервирован под мега-слова и крупные числа). -->
      <section class="pr__block" aria-labelledby="pr-tryon">
        <h2 id="pr-tryon" class="pr__h2">Примерка вещи</h2>
        <p class="pr__note">Одна вещь из ленты на твоём фото. Единица — одна примерка.</p>

        <ul v-if="tryonPacks.length" class="pr__list">
          <li v-for="p in tryonPacks" :key="p.key" class="pr__row">
            <span class="pr__count">
              {{ p.credits }}
              <span class="pr__unit">{{
                plural(p.credits, 'примерка', 'примерки', 'примерок')
              }}</span>
            </span>
            <span class="pr__per">{{ perUnit(p.price_rub, p.credits) }} за штуку</span>
            <span class="pr__price display">{{ rub(p.price_rub) }}</span>
          </li>
        </ul>
        <ul v-else-if="!failed" class="pr__list" aria-hidden="true">
          <li v-for="i in 4" :key="i" class="pr__row pr__row--skeleton">
            <span class="pr__sk pr__sk--count" />
            <span class="pr__sk pr__sk--per" />
            <span class="pr__sk pr__sk--price" />
          </li>
        </ul>
      </section>

      <!-- Примерка образа: отдельная утопленная плита. Другой контейнер и другая единица —
           чтобы два кошелька не читались как один прайс, разбитый на две половины. -->
      <section v-if="!catalog || lookPacks.length" class="pr__plate" aria-labelledby="pr-look">
        <h2 id="pr-look" class="pr__h2">Примерка образа</h2>
        <p class="pr__note pr__note--plate">
          Собранный комплект целиком — до трёх вещей из твоего гардероба за одну примерку.
          Единица — один образ, баланс отдельный от примерок вещи.
        </p>

        <ul v-if="lookPacks.length" class="pr__list pr__list--plate">
          <li v-for="p in lookPacks" :key="p.key" class="pr__row">
            <span class="pr__count">
              {{ p.credits }}
              <span class="pr__unit">{{ plural(p.credits, 'образ', 'образа', 'образов') }}</span>
            </span>
            <span class="pr__per">{{ perUnit(p.price_rub, p.credits) }} за образ</span>
            <span class="pr__price display">{{ rub(p.price_rub) }}</span>
          </li>
        </ul>
        <ul v-else-if="!failed && !catalog" class="pr__list pr__list--plate" aria-hidden="true">
          <li v-for="i in 3" :key="i" class="pr__row pr__row--skeleton">
            <span class="pr__sk pr__sk--count" />
            <span class="pr__sk pr__sk--per" />
            <span class="pr__sk pr__sk--price" />
          </li>
        </ul>
      </section>

      <section class="pr__block" aria-labelledby="pr-terms">
        <h2 id="pr-terms" class="pr__h2">Условия</h2>
        <dl class="pr__terms">
          <dt>Валюта и налог</dt>
          <dd>
            Все цены — в рублях РФ. НДС не облагается: Исполнитель применяет налог на
            профессиональный доход (НПД).
          </dd>

          <dt>Куда зачисляется</dt>
          <dd>
            На баланс твоей учётной записи (определяется по номеру телефона) — независимо от
            того, где ты оплатил: в приложении, здесь на сайте или в Telegram-боте. Баланс
            один, покупки суммируются с бесплатными примерками.
          </dd>

          <dt>Когда списывается</dt>
          <dd>
            Только за успешно сформированное изображение. Если примерка не удалась из-за
            технической ошибки, она не списывается; образ списывается лишь когда собрался
            целиком — частичный результат бесплатный.
          </dd>

          <dt>Срок действия</dt>
          <dd>Не ограничен, пока существует учётная запись. Подписки нет — платишь разово.</dd>

          <dt>Оплата</dt>
          <dd>
            Картой или через СБП на защищённой странице
            <abbr title="ООО «НКО ЮМани»">ЮKassa</abbr>. Данные карты обрабатывает платёжный
            сервис — нам они не передаются. Чек по НПД формируется в сервисе ФНС «Мой налог» и
            приходит на номер телефона учётной записи.
          </dd>
        </dl>
      </section>

      <section class="pr__block" aria-labelledby="pr-refund">
        <h2 id="pr-refund" class="pr__h2">Возврат</h2>
        <p class="pr__body">
          От неиспользованного остатка пакета можно отказаться в любой момент — деньги
          вернём пропорционально тому, что осталось. Напиши на
          <a :href="`mailto:${MERCHANT.email}`">{{ MERCHANT.email }}</a> с номера телефона,
          на который зарегистрирована учётная запись; ответим в течение 10 дней (ст. 31
          Закона «О защите прав потребителей»). Порядок расчёта и остальные условия — в
          <RouterLink to="/legal/oferta">публичной оферте</RouterLink>.
        </p>
      </section>

      <footer class="pr__merchant">
        <h2 class="pr__h2 pr__h2--quiet">Продавец услуги</h2>
        <p class="pr__req">
          {{ MERCHANT.name }}<br />
          ОГРНИП {{ MERCHANT.ogrnip }} · ИНН {{ MERCHANT.inn }}<br />
          E-mail: <a :href="`mailto:${MERCHANT.email}`">{{ MERCHANT.email }}</a><br />
          {{ MERCHANT.address ? `Адрес для претензий: ${MERCHANT.address}` : MERCHANT.addressNote }}
        </p>
        <p class="pr__links">
          <RouterLink to="/legal/oferta">Публичная оферта</RouterLink> ·
          <RouterLink to="/legal/privacy">Политика конфиденциальности</RouterLink> ·
          <RouterLink to="/pay">Перейти к оплате</RouterLink>
        </p>
      </footer>
    </div>
  </section>
</template>

<style scoped>
/* Документ-страница: одна колонка, тот же вертикальный ритм, что у /legal и /delete-account. */
.pr {
  padding-top: calc(68px + clamp(1.6rem, 5vw, 3.2rem));
  padding-bottom: clamp(3.5rem, 8vw, 6rem);
}
.pr__inner { max-width: 820px; }

.pr__back {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  font-weight: 500;
  font-size: var(--step--1);
  color: var(--primary-deep);
}

.pr__head { margin-top: clamp(0.8rem, 2vw, 1.4rem); }
.pr__title {
  font-family: var(--font-body); /* Unbounded держим для цен, не для заголовка */
  font-weight: 700;
  font-size: var(--step-3);
  letter-spacing: -0.015em;
  line-height: 1.1;
}
.pr__lead {
  margin-top: 0.9rem;
  max-width: 62ch;
  font-size: var(--step-1);
  line-height: 1.5;
  color: var(--ink);
}

/* Нейтральная плашка, НЕ зелёная: зелёный в системе — строго семантика «отдаю» (DESIGN.md),
   и красить им «бесплатно» значило бы врать глазу. */
.pr__free {
  margin-top: clamp(1.4rem, 3vw, 2rem);
  padding: 0.95rem 1.1rem;
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  background: var(--surface);
  color: var(--ink);
  font-size: var(--step-0);
  line-height: 1.55;
  max-width: 62ch;
}
.pr__failed {
  margin-top: clamp(1.4rem, 3vw, 2rem);
  padding: 0.95rem 1.1rem;
  border: 1px solid color-mix(in srgb, var(--primary-deep) 35%, transparent);
  border-radius: var(--r-md);
  background: color-mix(in srgb, var(--primary-deep) 7%, var(--surface));
  font-size: var(--step--1);
  line-height: 1.55;
  max-width: 62ch;
}

.pr__block { margin-top: clamp(2.2rem, 5vw, 3.4rem); }
.pr__h2 {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-2);
  letter-spacing: -0.015em;
  line-height: 1.15;
}
.pr__h2--quiet { font-size: var(--step-1); color: var(--muted); }
.pr__note {
  margin-top: 0.45rem;
  max-width: 58ch;
  font-size: var(--step--1);
  line-height: 1.55;
  color: var(--muted);
}
.pr__body { margin-top: 0.7rem; max-width: 62ch; font-size: var(--step-0); line-height: 1.65; }

/* Прайс-лист: строки на бумаге с волосяными разделителями. Цена держит правый край,
   поэтому колонка цены фиксированной ширины и tabular-nums — числа не «пляшут». */
.pr__list { list-style: none; margin: 1.1rem 0 0; padding: 0; }
.pr__row {
  display: grid;
  grid-template-columns: 1fr auto;
  grid-template-areas: 'count price' 'per price';
  align-items: baseline;
  column-gap: 1rem;
  padding-block: 0.95rem;
  border-top: 1px solid var(--line);
}
.pr__row:last-child { border-bottom: 1px solid var(--line); }
.pr__count {
  grid-area: count;
  font-weight: 600;
  font-size: var(--step-1);
  color: var(--ink);
}
.pr__unit { font-weight: 500; }
.pr__per {
  grid-area: per;
  margin-top: 0.15rem;
  font-size: var(--step--1);
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.pr__price {
  grid-area: price;
  align-self: center;
  font-size: clamp(1.55rem, 1.2rem + 1.4vw, 2.1rem);
  color: var(--primary-deep);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

/* Образы — утопленная плита: другой контейнер отделяет второй кошелёк от первого. */
.pr__plate {
  margin-top: clamp(2.2rem, 5vw, 3.4rem);
  padding: clamp(1.3rem, 4vw, 2.1rem);
  border-radius: var(--r-xl);
  background: var(--surface-sunk);
}
.pr__note--plate { color: color-mix(in srgb, var(--ink) 72%, transparent); }
.pr__list--plate .pr__row { border-color: color-mix(in srgb, var(--ink) 12%, transparent); }

/* Скелет прайса: пока каталог грузится, страница держит форму и не «прыгает». */
.pr__row--skeleton { grid-template-areas: 'count price' 'per price'; }
.pr__sk {
  display: block;
  border-radius: var(--r-pill); /* полоски-заглушки: таблетка из шкалы, не произвольные 6px */
  background: color-mix(in srgb, var(--ink) 9%, transparent);
}
.pr__sk--count { grid-area: count; width: 8.5em; height: 1.1em; }
.pr__sk--per { grid-area: per; width: 6.5em; height: 0.8em; margin-top: 0.4rem; }
.pr__sk--price { grid-area: price; align-self: center; width: 4.5em; height: 1.5em; }
@media (prefers-reduced-motion: no-preference) {
  .pr__sk { animation: pr-pulse 1.4s var(--ease-out) infinite; }
  @keyframes pr-pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.55; }
  }
}

/* Условия: определения, а не карточки — это справочный текст. */
.pr__terms { margin-top: 1.1rem; }
.pr__terms dt {
  margin-top: 1.1rem;
  font-weight: 600;
  font-size: var(--step-0);
  color: var(--ink);
}
.pr__terms dt:first-child { margin-top: 0; }
.pr__terms dd {
  margin: 0.25rem 0 0;
  max-width: 62ch;
  font-size: var(--step-0);
  line-height: 1.6;
  color: var(--muted);
}
.pr__terms abbr { text-decoration: none; border-bottom: 1px dotted var(--muted); cursor: help; }

.pr__merchant {
  margin-top: clamp(2.6rem, 6vw, 4rem);
  padding-top: clamp(1.4rem, 3vw, 2rem);
  border-top: 1px solid var(--line);
}
.pr__req {
  margin-top: 0.6rem;
  font-size: var(--step--1);
  line-height: 1.75;
  color: var(--muted);
}
.pr__links { margin-top: 0.9rem; font-size: var(--step--1); line-height: 1.8; color: var(--muted); }
.pr__row--period { grid-template-areas: 'count price' 'per price' 'inc inc'; }
.pr__includes {
  grid-area: inc;
  margin: 0.4rem 0 0;
  padding-left: 1.1rem;
  font-size: var(--step--1);
  line-height: 1.55;
  color: var(--ink);
}
</style>
