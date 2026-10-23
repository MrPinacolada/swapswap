<script setup lang="ts">
// Касса на сайте (D-55 + SWAP 2.0, волна 6, `24-wave6-spec.md` шаг 4, бриф 4.8 п. 3).
//
// Сначала выбор, потом аккаунт: тарифы и пакеты видны и выбираются до входа (цены до авторизации —
// требование ЮKassa), номер и код — подтверждение аккаунта перед оплатой, а не «вход на сайт».
// Код — первым в привязанный Telegram; ответ одинаковый, есть у номера бот или нет (решение 4.8).
// Аккаунт на сайте не создаётся: нет его — «сначала зарегистрируйся в приложении».
// Токен оплаты — только в памяти (security M-6): перезагрузка страницы — код заново.
import { computed, onMounted, ref } from 'vue'

import tryonImg from '../assets/tryon-sweater-800.webp'
import { reachGoal } from '../lib/analytics'
import {
  billingCatalog,
  clearPayToken,
  createPayment,
  getPayToken,
  setPayToken,
  siteCode,
  siteMe,
  siteSession,
  type BillingCatalog,
  type SiteAccount,
} from '../lib/billing'
import { plural, rub } from '../lib/format'
import { MERCHANT } from '../lib/merchant'

type Step = 'phone' | 'code' | 'account'
type Option = {
  key: string
  title: string
  sub: string
  price: number
  lines: string[]
  note?: string
  /** Оплачено вперёд — строка без выбора (горизонт — один срок). */
  paid?: string
}

const MONTHS = [
  'января',
  'февраля',
  'марта',
  'апреля',
  'мая',
  'июня',
  'июля',
  'августа',
  'сентября',
  'октября',
  'ноября',
  'декабря',
]
const DAY_MS = 86_400_000

function dayMonth(iso: string | Date): string {
  const d = typeof iso === 'string' ? new Date(iso) : iso
  return Number.isNaN(d.getTime()) ? '' : `${d.getDate()} ${MONTHS[d.getMonth()]}`
}

const planName = (p: string) => (p === 'pro' ? 'Pro' : 'Basic')

const catalog = ref<BillingCatalog | null>(null)
const loadFailed = ref(false)
const step = ref<Step>('phone')
const phone = ref('+7')
const code = ref('')
const via = ref<'telegram' | 'call'>('telegram')
const devCode = ref<string | null>(null)
const busy = ref<false | 'telegram' | 'call' | 'verify' | 'pay'>(false)
const error = ref('')
const needsApp = ref(false)
const account = ref<SiteAccount | null>(null)
const picked = ref<string | null>(null)

const cleanPhone = computed(() => phone.value.replace(/[\s()-]/g, ''))
const canSubmitPhone = computed(() => /^\+7\d{10}$/.test(cleanPhone.value))
const enabled = computed(() => catalog.value?.enabled === true)

/** Строки тарифов под аккаунт — те же правила, что на экране оплаты в приложении (2.4, 1.5). */
const periodOptions = computed<Option[]>(() => {
  const periods = catalog.value?.periods ?? []
  const basic = periods.find((p) => p.plan === 'basic')
  const pro = periods.find((p) => p.plan === 'pro')
  const a = account.value
  const out: Option[] = []
  const plan = a?.plan ?? 'free'
  const end = a?.period_end ? new Date(a.period_end) : null
  const aheadSub = end
    ? `с ${dayMonth(end)} по ${dayMonth(new Date(end.getTime() + 30 * DAY_MS))}`
    : '30 дней'
  const paidLine = a?.next_period_end ? `Оплачено до ${dayMonth(a.next_period_end)}` : ''
  if (basic && plan === 'free') {
    out.push({ key: basic.key, title: 'Basic', sub: '30 дней', price: basic.price_rub, lines: basic.includes })
  } else if (basic && plan === 'basic') {
    out.push(
      a?.can_buy_ahead
        ? {
            key: basic.key,
            title: 'Basic вперёд',
            sub: aheadSub,
            price: basic.price_rub,
            lines: ['Ещё 30 дней того же, ничего не сгорит'],
          }
        : { key: basic.key, title: 'Basic вперёд', sub: aheadSub, price: basic.price_rub, lines: [], paid: paidLine },
    )
  }
  if (pro && plan !== 'pro') {
    out.push({
      key: pro.key,
      title: 'Pro',
      sub: plan === 'basic' ? '30 дней, с сегодня' : '30 дней',
      price: pro.price_rub,
      lines: pro.includes,
      note:
        plan === 'basic'
          ? a?.next_plan
            ? 'Оставшиеся дни Basic, и оплаченные вперёд тоже, пересчитаю в дни Pro'
            : 'Оставшиеся дни Basic пересчитаю в дни Pro'
          : undefined,
    })
  } else if (pro && plan === 'pro') {
    out.push(
      a?.can_buy_ahead
        ? { key: pro.key, title: 'Pro вперёд', sub: aheadSub, price: pro.price_rub, lines: pro.includes }
        : { key: pro.key, title: 'Pro вперёд', sub: aheadSub, price: pro.price_rub, lines: [], paid: paidLine },
    )
  }
  return out
})

const packs = computed(() => (catalog.value?.products ?? []).filter((p) => p.wallet === 'tryon'))
const lookPacks = computed(() => (catalog.value?.products ?? []).filter((p) => p.wallet === 'look'))

const selectable = computed(() => [
  ...periodOptions.value.filter((o) => !o.paid).map((o) => o.key),
  ...packs.value.map((p) => p.key),
  ...lookPacks.value.map((p) => p.key),
])
// Сразу отмечено: при живом Basic — Pro, иначе первый тариф, без тарифов — средний пакет.
const selected = computed<string | null>(() => {
  if (picked.value && selectable.value.includes(picked.value)) return picked.value
  if (account.value?.plan === 'basic' && selectable.value.includes('pro_30')) return 'pro_30'
  const first = periodOptions.value.find((o) => !o.paid)
  return first?.key ?? packs.value[1]?.key ?? packs.value[0]?.key ?? null
})

const selectedPrice = computed(() => {
  const o = periodOptions.value.find((x) => x.key === selected.value)
  if (o) return o.price
  return (catalog.value?.products ?? []).find((p) => p.key === selected.value)?.price_rub ?? 0
})
const isPeriod = computed(() => periodOptions.value.some((o) => o.key === selected.value))
const payLabel = computed(() => {
  const o = periodOptions.value.find((x) => x.key === selected.value)
  if (o && account.value?.plan === 'basic' && o.key === 'pro_30') return `Перейти на Pro · ${o.price} ₽`
  return `Оплатить ${selectedPrice.value} ₽`
})

const accountStatus = computed(() => {
  const a = account.value
  if (!a) return ''
  if (a.plan === 'free' || !a.period_end) return 'Сейчас бесплатный доступ'
  const next = a.next_period_end ? `, потом до ${dayMonth(a.next_period_end)}` : ''
  return `Сейчас ${planName(a.plan)} до ${dayMonth(a.period_end)}${next}`
})

function fail(e: unknown): void {
  error.value = e instanceof Error ? e.message : 'Что-то пошло не так. Попробуй ещё раз.'
}

onMounted(async () => {
  try {
    catalog.value = await billingCatalog()
  } catch {
    loadFailed.value = true
  }
})

function choose(key: string): void {
  if (!picked.value) reachGoal('pay_step_choice')
  picked.value = key
}

async function requestCode(channel: 'telegram' | 'call'): Promise<void> {
  error.value = ''
  needsApp.value = false
  busy.value = channel
  try {
    const out = await siteCode(cleanPhone.value, channel)
    via.value = channel
    devCode.value = out.dev_code
    step.value = 'code'
    reachGoal('pay_step_code')
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function confirmCode(): Promise<void> {
  error.value = ''
  busy.value = 'verify'
  try {
    const out = await siteSession(cleanPhone.value, code.value.trim())
    setPayToken(out.pay_token)
    account.value = out.account
    step.value = 'account'
    reachGoal('pay_step_account')
  } catch (e) {
    if ((e as { code?: string }).code === 'site_account_required') needsApp.value = true
    fail(e)
  } finally {
    busy.value = false
  }
}

function notMine(): void {
  clearPayToken()
  account.value = null
  code.value = ''
  devCode.value = null
  error.value = ''
  step.value = 'phone'
}

async function pay(): Promise<void> {
  const token = getPayToken()
  if (!token || !selected.value) return
  error.value = ''
  busy.value = 'pay'
  try {
    const out = await createPayment(token, selected.value)
    reachGoal('pay_step_redirect')
    window.location.href = out.confirmation_url // hosted-страница ЮKassa
  } catch (e) {
    const err = e as { code?: string; status?: number }
    if (err.status === 401) {
      notMine()
      error.value = 'Сессия оплаты истекла. Запроси код заново.'
    } else {
      if (err.code === 'access_paid_ahead') account.value = await siteMe(token).catch(() => account.value)
      fail(e)
    }
    busy.value = false
  }
}
</script>

<template>
  <section class="page">
    <div class="container page__inner">
      <RouterLink to="/" class="page__back">← На главную</RouterLink>

      <header class="pay__head">
        <img :src="tryonImg" alt="Образ на ней: свитер на её фото" class="pay__frame" width="88" height="117" />
        <div>
          <h1 class="page__title">{{ catalog?.periods?.length ? 'Доступ на 30 дней и примерки' : 'Пакеты виртуальных примерок' }}</h1>
          <p class="pay__lead">
            {{
              catalog?.periods?.length
                ? 'Образ на тебе каждое утро и примерки вещей из магазинов. Автопродления нет.'
                : 'Виртуальная примерка в приложении SWAPSWAP: вещь из ленты на твоём фото.'
            }}
          </p>
        </div>
      </header>

      <p v-if="loadFailed" class="pay__error" role="alert">
        Не удалось загрузить цены. Попробуй обновить страницу.
      </p>
      <p v-else-if="catalog && !enabled" class="pay__hint pay__off">
        Оплата сейчас недоступна. Загляни позже, бесплатное в приложении работает как обычно.
      </p>

      <!-- 1. Выбор: виден и доступен до входа. -->
      <div v-if="catalog && enabled" class="pay__options" role="radiogroup" aria-label="Что оплатить">
        <template v-for="o in periodOptions" :key="o.key">
          <div v-if="o.paid" class="pay__opt pay__opt--paid" aria-disabled="true">
            <span class="pay__optHead"><span class="pay__dot pay__dot--none" /><b>{{ o.title }}</b></span>
            <span class="pay__optSub">{{ o.sub }}</span>
            <span class="pay__optLine">{{ o.paid }}</span>
          </div>
          <label v-else class="pay__opt" :class="{ 'pay__opt--on': selected === o.key }">
            <input type="radio" name="what" :value="o.key" :checked="selected === o.key" @change="choose(o.key)" />
            <span class="pay__optHead">
              <span class="pay__dot" :class="{ 'pay__dot--on': selected === o.key }" />
              <b>{{ o.title }}</b>
              <b class="pay__optPrice">{{ rub(o.price) }}</b>
            </span>
            <span class="pay__optSub">{{ o.sub }}</span>
            <span v-for="line in o.lines" :key="line" class="pay__optLine pay__optLine--item">{{ line }}</span>
            <span v-if="o.note" class="pay__optNote">{{ o.note }}</span>
          </label>
        </template>

        <template v-if="packs.length">
          <span class="pay__packsLabel">{{ periodOptions.length ? 'Или пакет примерок' : 'Примерки вещи' }}</span>
          <div class="pay__packs">
            <label v-for="p in packs" :key="p.key" class="pay__pack">
              <input type="radio" name="what" :value="p.key" :checked="selected === p.key" @change="choose(p.key)" />
              <span class="pay__dot" :class="{ 'pay__dot--on': selected === p.key }" />
              <span class="pay__packName">{{ p.credits }} {{ plural(p.credits, 'примерка', 'примерки', 'примерок') }}</span>
              <b>{{ rub(p.price_rub) }}</b>
            </label>
          </div>
        </template>
        <template v-if="lookPacks.length">
          <span class="pay__packsLabel">Примерки образа</span>
          <div class="pay__packs">
            <label v-for="p in lookPacks" :key="p.key" class="pay__pack">
              <input type="radio" name="what" :value="p.key" :checked="selected === p.key" @change="choose(p.key)" />
              <span class="pay__dot" :class="{ 'pay__dot--on': selected === p.key }" />
              <span class="pay__packName">{{ p.credits }} {{ plural(p.credits, 'образ', 'образа', 'образов') }}</span>
              <b>{{ rub(p.price_rub) }}</b>
            </label>
          </div>
        </template>
      </div>

      <p v-if="error" class="pay__error" role="alert">
        {{ error }}
        <RouterLink v-if="needsApp" to="/get" class="pay__inline">Скачать приложение</RouterLink>
      </p>

      <!-- 2. Аккаунт: номер и код — подтверждение перед оплатой. -->
      <form v-if="enabled && step === 'phone'" class="pay__card" @submit.prevent="requestCode('telegram')">
        <label class="pay__label" for="pay-phone">Номер аккаунта SWAP</label>
        <input
          id="pay-phone"
          v-model="phone"
          class="pay__input"
          type="tel"
          inputmode="tel"
          autocomplete="tel"
          placeholder="+7 900 000-00-00"
        />
        <button class="btn btn--primary pay__submit" :disabled="!canSubmitPhone || busy !== false">
          {{ busy === 'telegram' ? 'Отправляем…' : 'Код в Telegram' }}
        </button>
        <button
          type="button"
          class="pay__ghost"
          :disabled="!canSubmitPhone || busy !== false"
          @click="requestCode('call')"
        >
          {{ busy === 'call' ? 'Звоним…' : 'Код звонком' }}
        </button>
      </form>

      <form v-else-if="enabled && step === 'code'" class="pay__card" @submit.prevent="confirmCode">
        <label class="pay__label" for="pay-code">Код подтверждения</label>
        <p class="pay__hint">
          <template v-if="via === 'telegram'">
            Если бот SWAP подключён к этому номеру, код уже в Telegram.
            <button type="button" class="pay__linkbtn" :disabled="busy !== false" @click="requestCode('call')">
              Не пришёл? Позвоним ›
            </button>
          </template>
          <template v-else>Позвоним и продиктуем код. Если звонок не дойдёт, придёт SMS.</template>
        </p>
        <p v-if="devCode" class="pay__dev">Dev-код: {{ devCode }}</p>
        <input
          id="pay-code"
          v-model="code"
          class="pay__input"
          inputmode="numeric"
          autocomplete="one-time-code"
          maxlength="6"
          placeholder="0000"
        />
        <button class="btn btn--primary pay__submit" :disabled="code.trim().length < 4 || busy !== false">
          {{ busy === 'verify' ? 'Проверяем…' : 'Подтвердить' }}
        </button>
        <button type="button" class="pay__linkbtn" @click="step = 'phone'">Другой номер</button>
      </form>

      <!-- 3. Аккаунт подтверждён — оплата. -->
      <div v-else-if="enabled && step === 'account' && account" class="pay__card">
        <p class="pay__account">
          <b>Аккаунт: {{ account.name ? `${account.name}, ` : '' }}{{ account.phone_mask }}</b>
          <span>{{ accountStatus }}</span>
        </p>
        <button type="button" class="pay__linkbtn" @click="notMine">Не мой аккаунт</button>
        <button class="btn btn--primary pay__submit" :disabled="!selected || busy !== false" @click="pay">
          {{ busy === 'pay' ? 'Создаём платёж…' : payLabel }}
        </button>
      </div>

      <p v-if="enabled" class="pay__hint pay__terms">
        <template v-if="isPeriod">Автопродления нет: срок оплачивается заново, когда захочешь. </template>
        Оплата на защищённой странице ЮKassa (карта или СБП), данные карты нам не передаются. Чек по
        НПД придёт на номер аккаунта. Нажимая «Оплатить», ты принимаешь
        <RouterLink to="/legal/oferta">публичную оферту</RouterLink>, в ней и условия возврата.
      </p>

      <!-- Реквизиты — видимы до оплаты (требование ЮKassa/оферты). -->
      <footer class="pay__requisites">
        Исполнитель: {{ MERCHANT.shortName }} · ОГРНИП {{ MERCHANT.ogrnip }} · ИНН
        {{ MERCHANT.inn }} ·
        <a :href="`mailto:${MERCHANT.email}`">{{ MERCHANT.email }}</a> ·
        <RouterLink to="/pricing">Цены и условия</RouterLink> ·
        <RouterLink to="/legal/oferta">Публичная оферта</RouterLink> ·
        <RouterLink to="/legal/privacy">Политика конфиденциальности</RouterLink>
      </footer>
    </div>
  </section>
</template>

<style scoped>
.page {
  padding-top: calc(68px + clamp(1.6rem, 5vw, 3.2rem));
  padding-bottom: clamp(3.5rem, 8vw, 6rem);
}
.page__inner { max-width: 560px; }
.page__back {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  font-weight: 500;
  font-size: var(--step--1);
  color: var(--primary-deep);
}
.page__title {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-2);
  letter-spacing: -0.015em;
  line-height: 1.12;
  color: var(--ink);
  text-wrap: balance;
}

.pay__head {
  margin-top: clamp(0.8rem, 2vw, 1.4rem);
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 1rem;
  align-items: center;
}
.pay__frame {
  width: 88px;
  height: 117px;
  border-radius: 14px;
  object-fit: cover;
  object-position: 50% 18%;
  background: var(--surface-sunk);
}
.pay__lead { margin-top: 0.5rem; color: var(--muted); font-size: var(--step--1); line-height: 1.5; }

.pay__options { margin-top: clamp(1.2rem, 3vw, 1.6rem); display: grid; gap: 0.65rem; }
.pay__opt {
  position: relative;
  display: grid;
  gap: 0.15rem;
  padding: 0.85rem 1rem 0.95rem;
  border: 1px solid var(--line);
  border-radius: 16px;
  cursor: pointer;
  transition: border-color var(--dur-1) var(--ease-out), background var(--dur-1) var(--ease-out);
}
.pay__opt--on { border: 1.5px solid var(--ink); background: var(--surface); }
.pay__opt--paid { cursor: default; opacity: 0.55; }
.pay__opt input,
.pay__pack input { position: absolute; opacity: 0; pointer-events: none; }
.pay__opt:has(input:focus-visible),
.pay__pack:has(input:focus-visible) { outline: 2px solid var(--primary-deep); outline-offset: 2px; }
.pay__optHead { display: flex; align-items: center; gap: 0.75rem; font-size: var(--step-0); color: var(--ink); }
.pay__optPrice { margin-left: auto; font-variant-numeric: tabular-nums; }
.pay__optSub { margin-left: 2.1rem; font-size: var(--step--1); color: var(--muted); }
.pay__optLine { margin-left: 2.1rem; font-size: var(--step--1); line-height: 1.45; color: var(--ink); }
.pay__optLine--item { padding-left: 1em; text-indent: -1em; }
.pay__optLine--item::before { content: '•'; display: inline-block; width: 1em; text-indent: 0; }
.pay__optNote { margin: 0.35rem 0 0 2.1rem; font-size: var(--step--1); font-weight: 600; color: var(--primary-deep); }
.pay__dot {
  flex: none;
  width: 1.35rem;
  height: 1.35rem;
  box-sizing: border-box;
  border-radius: 50%;
  border: 1.5px solid #b9aab1;
}
.pay__dot--on { border: 7px solid var(--ink); background: var(--surface); }
.pay__dot--none { border: none; }
.pay__packsLabel { margin-top: 0.35rem; font-size: var(--step--1); font-weight: 600; color: var(--muted); }
.pay__packs { border: 1px solid var(--line); border-radius: 16px; padding: 0 1rem; }
.pay__pack {
  position: relative;
  display: flex;
  align-items: center;
  gap: 0.75rem;
  min-height: 48px;
  cursor: pointer;
  color: var(--ink);
}
.pay__pack + .pay__pack { border-top: 1px solid var(--line); }
.pay__packName { flex: 1; }

.pay__error {
  margin-top: 1.2rem;
  padding: 0.8rem 1rem;
  border: 1px solid color-mix(in srgb, var(--primary-deep) 40%, transparent);
  border-radius: 12px;
  background: color-mix(in srgb, var(--primary-deep) 8%, var(--surface));
  color: var(--ink);
  font-size: var(--step--1);
  line-height: 1.5;
}
.pay__inline { margin-left: 0.4rem; color: var(--primary-deep); text-decoration: underline; }

.pay__card {
  margin-top: clamp(1.2rem, 3vw, 1.6rem);
  padding: clamp(1.1rem, 3vw, 1.5rem);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 18px;
  display: grid;
  gap: 0.8rem;
}
.pay__label { font-weight: 600; font-size: var(--step--1); color: var(--ink); }
.pay__input {
  width: 100%;
  min-height: 52px;
  padding: 0 1rem;
  font: inherit;
  font-size: var(--step-0);
  color: var(--ink);
  background: var(--surface-sunk);
  border: 1.5px solid transparent;
  border-radius: 12px;
}
.pay__input:focus-visible { outline: none; border-color: var(--primary-deep); }
.pay__submit { width: 100%; min-height: 54px; }
.pay__ghost {
  width: 100%;
  min-height: 48px;
  font: inherit;
  font-weight: 600;
  color: var(--primary-deep);
  background: transparent;
  border: 1.5px solid var(--primary-deep);
  border-radius: 13px;
  cursor: pointer;
}
.pay__ghost:disabled { opacity: 0.45; cursor: default; }
.pay__hint { font-size: var(--step--1); color: var(--muted); line-height: 1.55; }
.pay__hint a { color: var(--primary-deep); text-decoration: underline; text-underline-offset: 3px; }
.pay__off { margin-top: 1.2rem; }
.pay__terms { margin-top: 1rem; }
.pay__dev { font-size: var(--step--1); color: var(--give-deep); font-weight: 600; }
.pay__linkbtn {
  justify-self: start;
  min-height: 44px;
  padding: 0;
  font: inherit;
  font-size: var(--step--1);
  font-weight: 500;
  color: var(--primary-deep);
  background: none;
  border: none;
  cursor: pointer;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.pay__account { display: grid; gap: 0.2rem; color: var(--ink); font-size: var(--step-0); }
.pay__account span { color: var(--muted); font-size: var(--step--1); }

.pay__requisites {
  margin-top: clamp(1.6rem, 4vw, 2.4rem);
  font-size: var(--step--1);
  color: var(--muted);
  line-height: 1.7;
}
.pay__requisites a { color: var(--primary-deep); }

@media (prefers-reduced-motion: reduce) {
  .pay__opt { transition: none; }
}
</style>
