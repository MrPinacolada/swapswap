<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import LegalModal from '../components/LegalModal.vue'
import YandexCaptcha from '../components/YandexCaptcha.vue'
import { ApiError, claimReferralPhone, resolveReferral } from '../lib/api'
import { detectPlatform, type Platform } from '../lib/device'
import { reachDownloadGoal } from '../lib/analytics'
import { qrSvg } from '../lib/qr'
import { APK_READY } from '../lib/apk'
import { APP_STORE_READY, GOOGLE_PLAY_READY, appStoreUrl, playUrl } from '../lib/stores'
import { useLegalModal } from '../lib/useLegalModal'

/**
 * /i/:token — приземление реферальной ссылки (D-132, docs/architecture/referral-spec.md §6).
 *
 * Ссылку присылает подруга в мессенджер, поэтому открывают её почти всегда с телефона и почти
 * всегда во ВСТРОЕННОМ браузере (Telegram, Instagram, VK). Из этого следуют три вещи, каждая
 * из которых отражена в коде ниже:
 *
 *  1. Мобильная вёрстка — не «адаптив по остаточному принципу», а основной случай. Десктоп
 *     здесь редкий гость, и ему показывается QR, а не форма: номер вводят на том устройстве,
 *     куда потом ставят приложение.
 *  2. Переход в магазин из webview ломается молча. `location.replace` во встроенном браузере
 *     может быть проигнорирован без единой ошибки, поэтому автопереход — только ДОБАВКА к
 *     видимой кнопке, которая остаётся на экране в любом случае. Экран успеха без кнопки был
 *     бы тупиком ровно у того сегмента, ради которого страница и существует.
 *  3. Имени пригласившей на странице нет. Бэк его не отдаёт намеренно (§3 спеки): ссылку
 *     пересылают дальше и скриншотят, и имя стало бы утечкой третьему лицу.
 *
 * ТЕКСТЫ утверждены владельцем 2026-09-02 и меняться не могут — ни заголовок, ни подпись под
 * кнопкой. Исключение одно: лид про Даром заменён 25.10, когда линия ушла (гейт content-marketer). В подписи три несущие вещи: кликабельная ссылка на Политику ПРЯМО В СТРОКЕ (не в
 * футере), названная цель обработки и заверение «это мой номер». Правовое основание всей
 * ветки — законный интерес (ст. 6 ч. 1 п. 7), а не согласие: на момент хранения субъект не
 * идентифицирован, и подпись под кнопкой согласием ВЛАДЕЛЬЦА номера быть не может.
 */
const props = defineProps<{ token: string }>()

// Читалка юр-документов — та же, что в форме заявки: человек читает Политику, не уходя со
// страницы и не теряя набранный номер.
const { activeSlug, open: openLegal } = useLegalModal()

// Ключ SmartCaptcha приезжает на сборке (Vite инлайнит env). Пусто — виджета нет вовсе:
// форма работает, сервер про этот путь знает и режет квоту жёстче (тот же приём, что у заявки
// на вывоз вещей).
const SITEKEY = ((import.meta.env.VITE_SMARTCAPTCHA_CLIENT_KEY as string | undefined) ?? '').trim()

type Phase = 'checking' | 'invalid' | 'invite' | 'sent'

const phase = ref<Phase>('checking')
const platform = ref<Platform>('desktop')

const phone = ref('')
const hp = ref('') // honeypot — заполняют только боты
const captchaToken = ref('')
const captchaBroken = ref(false)
const captchaRef = ref<InstanceType<typeof YandexCaptcha> | null>(null)

const busy = ref(false)
const failed = ref<string | null>(null)
const showErrors = ref(false)

const root = ref<HTMLElement | null>(null)
const doneRef = ref<HTMLElement | null>(null)

let controller: AbortController | null = null
let redirectTimer: number | undefined

// ── Магазин по платформе ─────────────────────────────────────────────────────────────────────
// Тот же источник ссылок, что у остального лендинга (lib/stores.ts, значения из env на сборке).
const isIos = computed(() => platform.value === 'ios')
// Play-ссылка идёт через playUrl (P1, code-fixes.md §1.2): в `referrer` уезжают только метки
// визита из `swap.utm`. Токена приглашения там нет и быть не может - он живёт в пути роутера,
// а мост наполняется из query-параметров (A2-FR-04: отдать токен наружу = слить граф «кто кого
// позвал»).
const storeUrl = computed(() => (isIos.value ? appStoreUrl('invite') : playUrl('invite')))
const storeReady = computed(() => (isIos.value ? APP_STORE_READY : GOOGLE_PLAY_READY))
const storeName = computed(() => (isIos.value ? 'App Store' : 'Google Play'))

const inviteUrl = computed(() => `${window.location.origin}/i/${props.token}`)
// QR рисуется в браузере: код у каждой ссылки свой, заранее ассетом его не положить.
const qr = computed(() => {
  try {
    return qrSvg(inviteUrl.value)
  } catch {
    return '' // защита от невероятного: длиннее версии 10 наша ссылка не бывает
  }
})

const phoneError = computed(() => {
  const digits = phone.value.replace(/\D/g, '')
  if (!digits) return 'Без номера приглашение тебя не найдёт'
  // Мягкая проверка от опечаток: настоящая нормализация живёт на сервере.
  if (digits.length < 11 || digits.length > 15) return 'Похоже, номер введён неверно'
  return null
})

/** Уводим в магазин: цель аналитики (как на всех кнопках установки) + попытка автоперехода. */
function goToStore(): void {
  if (!storeReady.value) return
  reachDownloadGoal(isIos.value ? 'download_app_store' : 'download_google_play')
  // Задержка даёт хиту аналитики улететь до выгрузки страницы (тот же приём, что на /get).
  // Во встроенном браузере переход может не сработать вовсе — кнопка на экране остаётся.
  redirectTimer = window.setTimeout(() => window.location.replace(storeUrl.value), 500)
}

async function submit(): Promise<void> {
  showErrors.value = true
  if (phoneError.value || busy.value) {
    await nextTick()
    root.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
    return
  }
  busy.value = true
  failed.value = null
  controller?.abort()
  controller = new AbortController()
  try {
    await claimReferralPhone(
      {
        token: props.token,
        phone: phone.value.trim(),
        hp: hp.value,
        captcha_token: captchaToken.value || undefined,
      },
      controller.signal,
    )
    phase.value = 'sent'
    await nextTick()
    // Форма исчезла из DOM вместе со сфокусированной кнопкой — без явного переноса фокус
    // падает на body, и скринридер не прочитает, что вообще произошло.
    doneRef.value?.focus()
    goToStore()
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') return
    if (e instanceof ApiError && e.code === 'captcha_failed') {
      // Две РАЗНЫЕ ситуации под одним кодом ответа, и путать их нельзя. Обычная — человек не
      // прошёл проверку, ему есть что пройти заново. Вторая — виджет вообще не загрузился
      // (частый случай во встроенном браузере мессенджера), и тогда «пройди её ещё раз»
      // отправляет человека к тому, чего на экране нет. Здесь бэк послаблений не делает
      // (в отличие от заявки на вывоз), так что честный выход — обычный браузер или магазин.
      failed.value = captchaBroken.value
        ? 'Проверка на робота не загрузилась. Попробуй открыть ссылку в обычном браузере телефона — или ставь приложение по ссылке ниже'
        : 'Проверка не прошла. Пройди её ещё раз и отправь номер заново'
      captchaRef.value?.reset() // токен одноразовый и уже сгорел
    } else if (e instanceof ApiError && e.status === 429) {
      failed.value = 'Слишком часто. Попробуй чуть позже.'
    } else {
      failed.value = 'Не получилось отправить. Проверь интернет и попробуй ещё раз'
    }
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  platform.value = detectPlatform()
  controller = new AbortController()
  void resolveReferral(props.token, controller.signal)
    .then((res) => {
      phase.value = res.valid ? 'invite' : 'invalid'
    })
    .catch((e: unknown) => {
      if ((e as Error)?.name === 'AbortError') return
      // Сеть отвалилась или бэк лежит — это НЕ повод говорить человеку «ссылка не работает».
      // Показываем обычную страницу: токен всё равно проверяется на самом claim-phone, а
      // «сломанная ссылка» из-за нашего пятисотого — это потерянный человек на ровном месте.
      phase.value = 'invite'
    })
})

onBeforeUnmount(() => {
  controller?.abort()
  if (redirectTimer !== undefined) window.clearTimeout(redirectTimer)
})
</script>

<template>
  <div ref="root" class="inv">
    <div class="inv__card">
      <!-- Проверка токена занимает один запрос; вместо мигания скелетом держим место. -->
      <p v-if="phase === 'checking'" class="inv__checking" role="status">Секунду…</p>

      <template v-else-if="phase === 'invalid'">
        <h1 class="inv__title inv__title--calm">Ссылка не работает</h1>
        <p class="inv__lead">
          Наверное, она устарела или скопировалась не целиком. Приложение можно поставить и без
          приглашения — оно от этого не меняется.
        </p>
        <RouterLink class="btn btn--primary btn--block" to="/">На главную</RouterLink>
      </template>

      <div v-else-if="phase === 'sent'" ref="doneRef" class="inv__done" role="status" tabindex="-1">
        <h1 class="inv__title inv__title--calm">Номер запомнили</h1>
        <p class="inv__lead">
          Осталось поставить приложение и войти по этому же номеру — приглашение найдёт тебя само.
        </p>
        <!-- Кнопка магазина ВИДИМАЯ и главная, а не «на случай если». Во встроенном браузере
             мессенджера автопереход часто не срабатывает и не сообщает об этом.
             Цель аналитики на клике НЕ дублируем: она уже ушла при переходе на этот экран
             (goToStore) — иначе один человек считался бы двумя установками. -->
        <a v-if="storeReady" class="btn btn--primary btn--block" :href="storeUrl" rel="noopener"
          >Открыть {{ storeName }}</a
        >
        <RouterLink v-else class="btn btn--primary btn--block" to="/#download"
          >Как установить</RouterLink
        >
        <p v-if="storeReady" class="inv__hint">Если магазин не открылся сам — нажми кнопку выше.</p>
        <!-- Android без сервисов Google упрётся в пустой Play; APK — рабочий путь для него.
             Гейт по APK_READY обязателен: файл раздаётся только когда задан VITE_APK_URL, а без
             него подпись «скачать APK» обещала бы то, чего на странице установки нет. -->
        <RouterLink v-if="storeReady && !isIos && APK_READY" class="inv__alt" to="/#download"
          >Нет Google Play? Скачать APK напрямую</RouterLink
        >
      </div>

      <template v-else>
        <h1 class="inv__title">Тебя пригласили в SWAP</h1>
        <p class="inv__lead">
          Здесь можно спросить ИИ-стилиста, с чем носить вещь, и увидеть образ на своём фото. Образы
          собираются из твоих вещей и из магазинов.
        </p>

        <!-- Десктоп: формы номера нет. Номер вводят на телефоне — там же, куда ставят
             приложение; ввод с компьютера привязал бы приглашение к устройству, которого в
             сделке нет. -->
        <div v-if="platform === 'desktop'" class="inv__qr">
          <div
            class="inv__qrPlate"
            role="img"
            aria-label="QR-код с этой ссылкой: наведи камеру телефона"
            v-html="qr"
          />
          <p class="inv__qrHint">
            Наведи камеру телефона на код — приглашение откроется на нём, там и продолжишь.
          </p>
        </div>

        <form v-else class="inv__form" novalidate @submit.prevent="submit">
          <label class="fld">
            <span class="fld__l">Твой номер</span>
            <input
              v-model="phone"
              class="fld__i"
              type="tel"
              inputmode="tel"
              maxlength="20"
              autocomplete="tel"
              placeholder="+7 900 000-00-00"
              :aria-invalid="showErrors && !!phoneError"
              :aria-describedby="
                showErrors && phoneError ? 'inv-phone-err inv-phone-hint' : 'inv-phone-hint'
              "
            />
            <span v-if="showErrors && phoneError" id="inv-phone-err" class="fld__e">
              {{ phoneError }}
            </span>
            <span id="inv-phone-hint" class="fld__h">
              Он нужен, чтобы приглашение нашло тебя после установки. Звонить и слать рассылку не
              будем.
            </span>
          </label>

          <!-- Honeypot: вне табуляции и вне экрана, человек его не видит. -->
          <div class="hp" aria-hidden="true">
            <label>
              Сайт
              <input v-model="hp" type="text" tabindex="-1" autocomplete="off" />
            </label>
          </div>

          <YandexCaptcha
            v-if="SITEKEY && !captchaBroken"
            ref="captchaRef"
            v-model="captchaToken"
            :sitekey="SITEKEY"
            @error="captchaBroken = true"
          />

          <p v-if="failed" class="inv__err" role="alert">{{ failed }}</p>

          <button type="submit" class="btn btn--primary btn--block" :disabled="busy">
            {{ busy ? 'Отправляем…' : failed ? 'Попробовать снова' : 'Дальше' }}
          </button>

          <!-- ТЕКСТ УТВЕРЖДЁН ВЛАДЕЛЬЦЕМ, НЕ ПРАВИТЬ. Ссылка на Политику стоит прямо в строке
               и открывается читалкой поверх страницы: уводить человека с наполовину
               заполненной формы на отдельный документ — значит потерять его. -->
          <p class="inv__legal">
            Нажимая «Дальше», подтверждаю, что это мой номер, и соглашаюсь с
            <a
              class="linklike"
              href="/legal/privacy"
              @click.prevent="openLegal('privacy')"
              >политикой обработки персональных данных</a
            >
            для участия в реферальной программе SWAP.
          </p>

          <!-- Появляется только после неудачной отправки. На первом экране такой ссылки нет —
               она конкурировала бы с самим смыслом страницы; но человек, у которого отправка
               не проходит (капча легла, бэк молчит), не должен остаться без приложения. -->
          <a
            v-if="(failed || captchaBroken) && storeReady"
            class="inv__alt"
            :href="storeUrl"
            rel="noopener"
            @click="reachDownloadGoal(isIos ? 'download_app_store' : 'download_google_play', $event)"
            >Пропустить и просто установить приложение</a
          >
        </form>
      </template>
    </div>
  </div>

  <LegalModal v-model:slug="activeSlug" />
</template>

<style scoped>
/* Верхний отступ отдельно от нижнего: шапка фиксированная (68px), и на мобиле var(--section-y)
   её не перекрывает — заголовок уезжал бы под неё. */
.inv {
  min-height: 70svh;
  display: grid;
  align-content: start;
  justify-items: center;
  padding: max(var(--section-y), 92px) var(--gutter) var(--section-y);
}
.inv__card {
  width: 100%;
  max-width: 30rem;
  display: grid;
  gap: 1.1rem;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-lg);
  box-shadow: var(--shadow-card);
  padding: clamp(1.25rem, 5vw, 2rem);
}

.inv__checking {
  color: var(--muted);
  text-align: center;
  padding-block: 2rem;
}

/* Заголовок приглашения — единственный H1 страницы, кегль как у секционных заголовков:
   --step-4 (хиро-размер) в узкой карточке разваливается на пять строк. */
.inv__title {
  font-family: var(--font-display);
  font-size: var(--step-2);
  letter-spacing: -0.02em;
}
.inv__title--calm {
  font-family: var(--font-body);
  font-weight: 700;
}
.inv__done {
  display: grid;
  gap: 1.1rem;
}
.inv__done:focus {
  outline: none; /* фокус переносим программно, для скринридера — рамка тут была бы шумом */
}
.inv__lead {
  color: var(--muted);
  max-width: 34ch;
}

.inv__form {
  display: grid;
  gap: 1.05rem;
}

/* Поля — общий контракт лендинга: 44px касание, 16px шрифт (ниже iOS зумит страницу на
   фокусе). */
.fld {
  display: grid;
  gap: 0.4rem;
  min-width: 0;
}
.fld__l {
  font-weight: 600;
  font-size: var(--step--1);
  color: var(--ink);
}
.fld__i {
  width: 100%;
  min-height: 48px;
  padding: 0.55rem 0.75rem;
  font: inherit;
  font-size: 16px;
  color: var(--ink);
  background: var(--bg);
  border: 1.5px solid var(--line);
  border-radius: var(--r-sm);
  transition: border-color var(--dur-1) var(--ease-out);
}
.fld__i::placeholder {
  color: var(--muted);
}
.fld__i:focus {
  border-color: var(--primary);
  outline: none;
}
.fld__i[aria-invalid='true'] {
  border-color: var(--accent-deep);
}
.fld__h {
  font-size: var(--step--1);
  color: var(--muted);
  line-height: 1.5;
}
.fld__e {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--accent-deep);
}

.hp {
  position: absolute;
  left: -9999px;
  width: 1px;
  height: 1px;
  overflow: hidden;
}

.inv__err {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--accent-deep);
}

/* Юридическая подпись под кнопкой. ЦВЕТ И КЕГЛЬ ЗДЕСЬ — ЧАСТЬ ТРЕБОВАНИЯ, а не вкусовщина:
   строка несёт цель обработки и заверение вводящего, поэтому она стоит в потоке (не в
   раскрывашке), основным кеглем и цветом текста (--ink, ~15:1 на карточке), а не --muted
   мелким. Мелкое серое по светлому — ровно тот приём, которым такие строки прячут. */
.inv__legal {
  font-size: var(--step-0);
  line-height: 1.5;
  color: var(--ink);
}
/* Именно <a>, а не <button>: кнопка — inline-BLOCK, поэтому внутри абзаца она становится
   отдельной коробкой со своим центрированием, и подпись рвётся на четыре куска (поймано
   владельцем на живой странице 2026-09-02). Ссылка течёт в строке как текст, даёт клавиатуру
   и AT бесплатно, а с href ведёт на реальную страницу, если JS не поднялся. */
.linklike {
  border: 0;
  padding: 0;
  background: none;
  cursor: pointer;
  color: var(--primary-deep); /* 5.7:1 на светлой карточке */
  font: inherit;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.inv__hint {
  font-size: var(--step--1);
  color: var(--muted);
}
.inv__alt {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--primary-deep);
  text-underline-offset: 3px;
  justify-self: start;
  min-height: 44px; /* палец, а не курсор */
  display: inline-flex;
  align-items: center;
}

/* Десктопный QR. Плашка и поля — те же, что у статичных кодов лендинга (QrGetCode): светлая
   подложка под зоной тишины приходит из токена, модули берут currentColor. */
.inv__qr {
  display: grid;
  justify-items: center;
  gap: 0.9rem;
  text-align: center;
}
.inv__qrPlate {
  width: 11rem;
  padding: 0.6rem;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  color: var(--ink); /* модули QR — currentColor */
  line-height: 0;
}
.inv__qrPlate :deep(svg) {
  display: block;
  width: 100%;
  height: auto;
}
.inv__qrHint {
  font-size: var(--step--1);
  color: var(--muted);
  max-width: 32ch;
}
</style>
