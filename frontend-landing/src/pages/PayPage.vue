<script setup lang="ts">
// D-55 PR-L1: касса примерок. Три шага в одной колонке: телефон → код → пакеты.
// Требования ЮKassa/оферты соблюдены прямо на странице: описание услуги, цены,
// ссылка на оферту и реквизиты ИП видимы ДО кнопки «Оплатить».
import { computed, onMounted, ref } from 'vue'
import {
  billingCatalog,
  billingConfig,
  clearPayToken,
  createPayment,
  getPayToken,
  requestCode,
  setPayToken,
  verifyCode,
  type BillingCatalog,
  type BillingConfig,
} from '../lib/billing'
import { perUnit, rub } from '../lib/format'
import { MERCHANT } from '../lib/merchant'

type Step = 'phone' | 'code' | 'packages'

const step = ref<Step>('phone')
const phone = ref('+7')
const code = ref('')
const devCode = ref<string | null>(null)
const resendIn = ref(0)
const busy = ref(false)
const error = ref('')
const config = ref<BillingConfig | null>(null)
const preview = ref<BillingCatalog | null>(null) // публичный прайс для шагов до входа
const selected = ref<string | null>(null)

const canSubmitPhone = computed(() => /^\+7\d{10}$/.test(phone.value.replace(/[\s()-]/g, '')))
// Кошельки независимы: секция «Примерки» (одиночные) и «Образы» (примерка лука в гардеробе).
const tryonProducts = computed(() =>
  (config.value?.products ?? []).filter((p) => p.wallet === 'tryon'),
)
const lookProducts = computed(() =>
  (config.value?.products ?? []).filter((p) => p.wallet === 'look'),
)

function fail(e: unknown): void {
  error.value = e instanceof Error ? e.message : 'Что-то пошло не так. Попробуй ещё раз.'
}

async function loadConfig(token: string): Promise<boolean> {
  try {
    config.value = await billingConfig(token)
    step.value = 'packages'
    if (!selected.value && tryonProducts.value.length > 1)
      selected.value = tryonProducts.value[1].key
    return true
  } catch (e) {
    const status = (e as { status?: number }).status
    if (status === 401) {
      clearPayToken()
      return false
    }
    fail(e)
    return false
  }
}

onMounted(async () => {
  const token = getPayToken()
  if (token && (await loadConfig(token))) return // живая сессия → сразу к пакетам
  // Иначе показываем прайс ДО входа: раньше страница была тупиком «введи телефон, чтобы
  // узнать цены». Телефон нужен только для зачисления и чека, а не чтобы посмотреть прайс.
  preview.value = await billingCatalog().catch(() => null)
})

async function submitPhone(): Promise<void> {
  error.value = ''
  busy.value = true
  try {
    const out = await requestCode(phone.value.replace(/[\s()-]/g, ''))
    devCode.value = out.dev_code
    resendIn.value = out.resend_in
    step.value = 'code'
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function submitCode(): Promise<void> {
  error.value = ''
  busy.value = true
  try {
    const out = await verifyCode(phone.value.replace(/[\s()-]/g, ''), code.value.trim())
    if (out.reactivation_required) {
      error.value = 'Аккаунт был удалён. Восстанови его в приложении SWAPSWAP, потом возвращайся.'
      return
    }
    if (out.consent_required || out.is_new_user) {
      // Покупают примерки существующие пользователи; регистрация — в приложении.
      error.value =
        'Сначала заверши регистрацию в приложении SWAPSWAP — потом здесь можно будет докупить примерки.'
      return
    }
    setPayToken(out.access_token)
    await loadConfig(out.access_token)
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function pay(): Promise<void> {
  const token = getPayToken()
  if (!token || !selected.value) return
  error.value = ''
  busy.value = true
  try {
    const out = await createPayment(token, selected.value)
    window.location.href = out.confirmation_url // hosted-страница ЮKassa
  } catch (e) {
    fail(e)
    busy.value = false
  }
}
</script>

<template>
  <section class="page">
    <div class="container page__inner">
      <RouterLink to="/" class="page__back">← На главную</RouterLink>

      <header class="page__head">
        <h1 class="page__title">Пакеты виртуальных примерок</h1>
        <p class="pay__lead">
          Виртуальная примерка в приложении SWAPSWAP: выбираешь вещь из ленты — и видишь её на
          своём фото. Пакеты зачисляются на твой аккаунт по номеру телефона и суммируются
          с бесплатными примерками.
        </p>
      </header>

      <p v-if="error" class="pay__error" role="alert">{{ error }}</p>

      <!-- Шаг 1: телефон -->
      <form v-if="step === 'phone'" class="pay__card" @submit.prevent="submitPhone">
        <label class="pay__label" for="pay-phone">Номер телефона аккаунта SWAPSWAP</label>
        <input
          id="pay-phone"
          v-model="phone"
          class="pay__input"
          type="tel"
          inputmode="tel"
          autocomplete="tel"
          placeholder="+7 900 000-00-00"
        />
        <button class="btn btn--primary pay__submit" :disabled="!canSubmitPhone || busy">
          {{ busy ? 'Отправляем…' : 'Получить код' }}
        </button>
        <p class="pay__hint">
          Пришлём код звонком или SMS — как при входе в приложение. Лимиты кодов общие с
          приложением.
        </p>
      </form>

      <!-- Шаг 2: код -->
      <form v-else-if="step === 'code'" class="pay__card" @submit.prevent="submitCode">
        <label class="pay__label" for="pay-code">Код из звонка или SMS</label>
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
        <button class="btn btn--primary pay__submit" :disabled="code.trim().length < 4 || busy">
          {{ busy ? 'Проверяем…' : 'Войти' }}
        </button>
        <button type="button" class="pay__linkbtn" @click="step = 'phone'">Другой номер</button>
      </form>

      <!-- Шаг 3: пакеты -->
      <div v-else-if="config" class="pay__card">
        <template v-if="config.enabled">
          <p class="pay__balance">
            На балансе: <strong>{{ config.balance }}</strong> примерок ·
            <strong>{{ config.look_balance }}</strong> образов
          </p>
          <fieldset class="pay__packs">
            <legend class="pay__label">Примерки — одна вещь на твоём фото</legend>
            <label
              v-for="p in tryonProducts"
              :key="p.key"
              class="pay__pack"
              :class="{ 'pay__pack--on': selected === p.key }"
            >
              <input v-model="selected" type="radio" name="pack" :value="p.key" />
              <span class="pay__pack-count">{{ p.credits }} шт</span>
              <span class="pay__pack-per">{{ (p.price_rub / p.credits).toFixed(0) }} ₽/шт</span>
              <span class="pay__pack-price">{{ p.price_rub }} ₽</span>
            </label>
          </fieldset>
          <fieldset v-if="lookProducts.length" class="pay__packs">
            <legend class="pay__label">Образы — примерка целого лука из гардероба</legend>
            <label
              v-for="p in lookProducts"
              :key="p.key"
              class="pay__pack"
              :class="{ 'pay__pack--on': selected === p.key }"
            >
              <input v-model="selected" type="radio" name="pack" :value="p.key" />
              <span class="pay__pack-count">{{ p.credits }} шт</span>
              <span class="pay__pack-per">{{ (p.price_rub / p.credits).toFixed(0) }} ₽/шт</span>
              <span class="pay__pack-price">{{ p.price_rub }} ₽</span>
            </label>
          </fieldset>
          <button class="btn btn--primary pay__submit" :disabled="!selected || busy" @click="pay">
            {{ busy ? 'Создаём платёж…' : 'Оплатить через ЮKassa' }}
          </button>
          <p class="pay__hint">
            Оплата на защищённой странице ЮKassa (карта или СБП). Данные карты нам не
            передаются. Чек по НПД придёт на номер учётной записи. Нажимая «Оплатить», ты принимаешь
            <RouterLink to="/legal/oferta">оферту на услугу «Виртуальная примерка»</RouterLink>
            — в ней же условия возврата неиспользованного остатка.
          </p>
        </template>
        <p v-else class="pay__hint">
          Покупка примерок временно недоступна. Загляни позже — бесплатные примерки в
          приложении работают как обычно.
        </p>
      </div>

      <!-- Прайс виден ДО входа: телефон нужен для зачисления и чека, а не для просмотра цен. -->
      <section v-if="preview && step !== 'packages'" class="pay__preview">
        <h2 class="pay__previewTitle">Что и сколько стоит</h2>
        <ul class="pay__previewList">
          <li v-for="p in preview.products" :key="p.key">
            <span class="pay__previewName">
              {{ p.credits }} {{ p.wallet === 'look' ? 'образов' : 'примерок' }}
            </span>
            <span class="pay__previewPer">{{ perUnit(p.price_rub, p.credits) }} за шт.</span>
            <span class="pay__previewPrice">{{ rub(p.price_rub) }}</span>
          </li>
        </ul>
        <p class="pay__hint">
          Подробные условия, возвраты и реквизиты — на странице
          <RouterLink to="/pricing">цен</RouterLink>.
        </p>
      </section>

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
.page__head { margin-top: clamp(0.8rem, 2vw, 1.4rem); }
.page__title {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-3);
  letter-spacing: -0.015em;
  line-height: 1.1;
  color: var(--ink);
}
.pay__lead { margin-top: 0.9rem; color: var(--muted); font-size: var(--step-0); line-height: 1.6; }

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

.pay__card {
  margin-top: clamp(1.4rem, 3vw, 2rem);
  padding: clamp(1.2rem, 3vw, 1.8rem);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 18px;
  display: grid;
  gap: 0.9rem;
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
.pay__submit { width: 100%; min-height: 52px; }
.pay__hint { font-size: var(--step--1); color: var(--muted); line-height: 1.55; }
.pay__hint a { color: var(--primary-deep); text-decoration: underline; text-underline-offset: 3px; }
.pay__dev { font-size: var(--step--1); color: var(--give-deep); font-weight: 600; }
.pay__linkbtn {
  justify-self: start;
  min-height: 44px;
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

.pay__balance { font-size: var(--step-0); color: var(--ink); }
.pay__packs { display: grid; gap: 0.55rem; border: none; padding: 0; margin: 0; }
.pay__pack {
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: baseline;
  gap: 0.8rem;
  padding: 0.85rem 1rem;
  border: 1.5px solid var(--line);
  border-radius: 12px;
  cursor: pointer;
  transition: border-color var(--dur-1) var(--ease-out), background var(--dur-1) var(--ease-out);
}
.pay__pack input { position: absolute; opacity: 0; pointer-events: none; }
.pay__pack--on {
  border-color: var(--primary-deep);
  background: color-mix(in srgb, var(--primary-deep) 6%, var(--surface));
}
.pay__pack-count { font-weight: 700; font-size: var(--step-0); color: var(--ink); }
.pay__pack-per { font-size: var(--step--1); color: var(--muted); }
.pay__pack-price {
  font-weight: 700;
  font-size: var(--step-0);
  color: var(--primary-deep);
  font-variant-numeric: tabular-nums;
}

/* Прайс до входа — справочный блок, тише формы: цены видно, но фокус остаётся на телефоне. */
.pay__preview { margin-top: clamp(1.4rem, 3vw, 2rem); }
.pay__previewTitle {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-1);
  letter-spacing: -0.015em;
}
.pay__previewList { list-style: none; margin: 0.7rem 0 0; padding: 0; }
.pay__previewList li {
  display: grid;
  grid-template-columns: 1fr auto;
  grid-template-areas: 'name price' 'per price';
  align-items: baseline;
  column-gap: 0.8rem;
  padding-block: 0.6rem;
  border-top: 1px solid var(--line);
}
.pay__previewList li:last-child { border-bottom: 1px solid var(--line); }
.pay__previewName { grid-area: name; font-weight: 600; color: var(--ink); }
.pay__previewPer {
  grid-area: per;
  font-size: var(--step--1);
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.pay__previewPrice {
  grid-area: price;
  align-self: center;
  font-weight: 700;
  font-size: var(--step-1);
  color: var(--primary-deep);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.pay__requisites {
  margin-top: clamp(1.6rem, 4vw, 2.4rem);
  font-size: var(--step--1);
  color: var(--muted);
  line-height: 1.7;
}
.pay__requisites a { color: var(--primary-deep); }
</style>
