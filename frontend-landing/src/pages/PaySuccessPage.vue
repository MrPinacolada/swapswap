<script setup lang="ts">
// D-55 PR-L1: return_url ЮKassa. Поллим баланс до зачисления (webhook асинхронный) и зовём
// обратно в приложение. Без токена (другой браузер/сессия истекла) — честный текст: платёж
// зачисляется по вебхуку независимо от этой страницы.
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { billingBalance, getPayToken } from '../lib/billing'

const state = ref<'polling' | 'done' | 'unknown'>('polling')
const balance = ref<number | null>(null)
let timer: ReturnType<typeof setInterval> | null = null
let baseline: number | null = null
let ticks = 0

onMounted(async () => {
  const token = getPayToken()
  if (!token) {
    state.value = 'unknown'
    return
  }
  try {
    baseline = (await billingBalance(token)).balance
    balance.value = baseline
  } catch {
    state.value = 'unknown'
    return
  }
  timer = setInterval(async () => {
    ticks += 1
    if (ticks > 30) {
      // ~60с: вебхук мог прийти до baseline-замера — не висим вечно.
      if (timer) clearInterval(timer)
      state.value = 'unknown'
      return
    }
    try {
      const b = (await billingBalance(token!)).balance
      balance.value = b
      if (baseline !== null && b > baseline) {
        if (timer) clearInterval(timer)
        state.value = 'done'
      }
    } catch {
      /* транзиентная сеть — следующий тик */
    }
  }, 2000)
})

onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})
</script>

<template>
  <section class="page">
    <div class="container page__inner">
      <header class="page__head">
        <h1 v-if="state === 'done'" class="page__title">Примерки зачислены ✅</h1>
        <h1 v-else-if="state === 'polling'" class="page__title">Ждём подтверждение оплаты…</h1>
        <h1 v-else class="page__title">Оплата обрабатывается</h1>
      </header>

      <p v-if="state === 'done'" class="ps__text">
        Баланс: <strong>{{ balance }}</strong> примерок. Возвращайся в приложение SWAP —
        всё уже там.
      </p>
      <p v-else-if="state === 'polling'" class="ps__text">
        Обычно это занимает несколько секунд. Страницу можно закрыть — примерки зачислятся
        автоматически, баланс виден в приложении.
      </p>
      <p v-else class="ps__text">
        Если оплата прошла, примерки зачислятся автоматически в течение пары минут — проверь
        баланс в приложении SWAP. Вопросы —
        <a href="mailto:support@swapswap.ru">support@swapswap.ru</a>.
      </p>

      <RouterLink to="/pay" class="ps__back">← К пакетам</RouterLink>
    </div>
  </section>
</template>

<style scoped>
.page {
  padding-top: calc(68px + clamp(1.6rem, 5vw, 3.2rem));
  padding-bottom: clamp(3.5rem, 8vw, 6rem);
}
.page__inner { max-width: 560px; }
.page__title {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-3);
  letter-spacing: -0.015em;
  line-height: 1.1;
  color: var(--ink);
}
.ps__text { margin-top: 1rem; font-size: var(--step-0); line-height: 1.6; color: var(--ink); }
.ps__text a { color: var(--primary-deep); }
.ps__back {
  display: inline-flex;
  align-items: center;
  margin-top: 1.6rem;
  min-height: 44px;
  font-weight: 500;
  font-size: var(--step--1);
  color: var(--primary-deep);
}
</style>
