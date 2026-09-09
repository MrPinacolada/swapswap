<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { metrikaClientId, reachGoal } from '../lib/analytics'
import { storedUtm } from '../lib/acquisition'
import { ApiError, submitPickupRequest, type PickupItemsEstimate } from '../lib/api'
import { useLegalModal } from '../lib/useLegalModal'
import YandexCaptcha from './YandexCaptcha.vue'

/**
 * Форма заявки «Заберём и выложим сами» — ОДНА на весь лендинг.
 *
 * Раньше жила внутри PickupRequestModal. Вынесена, когда под платный трафик появилась
 * страница /zaberem: копия формы означала бы две реализации одного контракта (honeypot,
 * тайминг, капча, дедуп-ответ, цель аналитики) — и правка на бэке чинила бы одну из них.
 *
 * ВЫСОТА — часть контракта, а не косметика (owner 2026-08-05: «портянка»). Десять полей
 * стопкой на посадочной под Директ означают, что кнопки не видно ни на одном экране, и цена
 * этого измеряется в оплаченных кликах. Форма ужата вдвое тремя приёмами:
 *   1. имя и телефон встают в ряд, когда контейнер шире 360px (container query, а не media:
 *      компонент живёт в двух разных по ширине контейнерах — модалке 560px и колонке ~440px,
 *      и ширина ЭКРАНА про них ничего не говорит);
 *   2. район и комментарий — оба необязательные — уехали под disclosure. Телефонный разговор
 *      всё равно начинается с «сначала перезвоним», так что эти поля дублируют созвон;
 *   3. юридическая сноска слита в один абзац. Факты в ней те же: 18+, право распорядиться
 *      вещами, основание обработки и ссылка на Политику — резать их нечем.
 *
 * Про openedAt. Сервер отбрасывает сабмиты быстрее 3 секунд с момента, когда человек увидел
 * форму. Здесь это МОНТИРОВАНИЕ компонента: в модалке он монтируется на открытии (лежит под
 * v-if), на странице — при загрузке. Оба раза отсчёт начинается тогда же, когда поля впервые
 * появились на экране.
 *
 * Успех заменяет форму целиком: человек уже всё сделал, показывать ему поля, которые можно
 * случайно отправить второй раз, незачем. Что предложить дальше — решает родитель через слот
 * `done-actions` (в модалке «Готово» закрывает окно, на странице закрывать нечего).
 */
const props = withDefaults(
  defineProps<{
    /**
     * Откуда открыта форма. ОДИН проп на два различия — раньше их было два булевых, а
     * описывали они одно и то же, и разъехаться им было делом времени.
     *
     * `modal` (главная): показывает вводную строку. Там вокруг формы нет ни строки текста, и
     *   «пока только Казань» сказать больше негде — поле города убрано, а подсказка под
     *   районом уехала под disclosure.
     * `landing` (/zaberem): вводной нет (факт про Казань стоит в шапке страницы и в вопросах),
     *   зато дополнительно шлётся цель `pickup_request_zaberem` — на неё оптимизируется
     *   кампания в Директе.
     */
    source?: 'modal' | 'landing'
  }>(),
  { source: 'modal' },
)

const emit = defineEmits<{ busy: [value: boolean] }>()

const legal = useLegalModal()

// Ключ клиента SmartCaptcha приезжает на СБОРКЕ (Vite инлайнит env в бандл). Пусто — виджета
// нет вообще: форма работает, сервер знает про этот путь и режет квоту жёстче.
const SITEKEY = ((import.meta.env.VITE_SMARTCAPTCHA_CLIENT_KEY as string | undefined) ?? '').trim()

const ESTIMATES: { value: PickupItemsEstimate; label: string }[] = [
  { value: 'UP_TO_5', label: 'До 5 вещей' },
  { value: 'FROM_6_TO_15', label: '6-15 вещей' },
  { value: 'MORE_THAN_15', label: 'Больше 15' },
]

const name = ref('')
const phone = ref('')
const district = ref('')
const estimate = ref<PickupItemsEstimate>('FROM_6_TO_15')
const comment = ref('')
const hpWebsite = ref('') // honeypot — скрыт от людей, заполняют только боты
const captchaToken = ref('')
const captchaBroken = ref(false)

const busy = ref(false)
const failed = ref<string | null>(null)
const ticket = ref<string | null>(null)
const showErrors = ref(false)
const captchaRef = ref<InstanceType<typeof YandexCaptcha> | null>(null)

const root = ref<HTMLElement | null>(null)
const done = ref<HTMLElement | null>(null)
let openedAt = 0
let controller: AbortController | null = null

// D-84: ClientID запрашиваем ЗАРАНЕЕ, на монтировании, а не в момент отправки. Счётчик может
// быть заблокирован, и тогда колбэк не придёт никогда — ждать его на клике значило бы задержать
// отправку заявки на секунду с лишним ради аналитики. Не успели — уходит null, и конверсию
// просто не выгрузим.
const ymClientId = ref<string | null>(null)

// СНЯТО 2026-08-05: здесь стояла защита от повторной отправки цели через localStorage на 24ч.
// Идея была верная (не платить дважды за одного лида при оплате за конверсии), реализация —
// негодная: ключ переживал перезагрузки и «очистку кеша», из-за чего цель молча не уходила
// именно тогда, когда запуск и проверяют. Отладка этого заняла вечер, а спасала защита от
// случая, который требует от человека перезагрузить страницу и заполнить форму заново.
//
// Правильное место для дедупа — сервер: он и так знает, новая это заявка или повтор того же
// телефона (`pickup_dedup_hours`), и никакой блокировщик ему не мешает. Туда и переедет,
// вместе с выгрузкой офлайн-конверсий по ClientID.

const nameError = computed(() => (name.value.trim() ? null : 'Напиши, как к тебе обращаться'))
const phoneError = computed(() => {
  const digits = phone.value.replace(/\D/g, '')
  if (!digits) return 'Укажи номер - без него не сможем перезвонить'
  // Мягкая проверка: настоящая нормализация живёт на сервере, здесь только отсечь опечатки.
  if (digits.length < 11 || digits.length > 15) return 'Похоже, номер введён неверно'
  return null
})
const valid = computed(() => !nameError.value && !phoneError.value)

function setBusy(value: boolean) {
  busy.value = value
  emit('busy', value)
}

// Микроконверсия «начал заполнять». НЕ ref: в шаблоне не участвует, а лишняя реактивность тут
// означала бы лишний рендер на первом же нажатии клавиши.
let startSent = false

/**
 * Первый ввод в форму → цель. Слушатель ОДИН, на самой форме: `input` всплывает, поэтому его
 * ловят и текстовые поля, и радио-группа, и textarea. Вешать по обработчику на каждое поле —
 * это шесть мест, где однажды забудут флаг, и цена клика превратится в цену нажатия клавиши.
 *
 * `startSent` гарантирует ровно одно срабатывание за жизнь компонента, каким бы путём ни
 * пришёл ввод. Компонент живёт до успеха: на экране успеха форма из DOM исчезает целиком.
 *
 * Honeypot исключён: его заполняют только боты, и платить за них обучением алгоритма незачем.
 * (Настоящие боты обычно проставляют value напрямую и события не порождают, но полагаться на
 * это нельзя — проверка стоит одну строку.)
 */
function markStart(e: Event) {
  if (startSent) return
  if ((e.target as HTMLElement | null)?.closest('.hp')) return
  startSent = true
  reachGoal(props.source === 'landing' ? 'pickup_form_start_zaberem' : 'pickup_form_start')
}

async function submit() {
  showErrors.value = true
  if (!valid.value || busy.value) {
    // Ошибки появляются выше кнопки, а в модалке ещё и выше линии сгиба — без переноса
    // фокуса нажатие выглядит как «кнопка не сработала» (гейты 2026-07-31).
    await nextTick()
    root.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
    return
  }
  setBusy(true)
  failed.value = null
  controller?.abort()
  controller = new AbortController()
  try {
    const out = await submitPickupRequest(
      {
        contact_name: name.value.trim(),
        phone: phone.value.trim(),
        city: 'Казань', // пока принимаем только Казань, см. подсказку под районом
        district: district.value.trim() || undefined,
        items_estimate: estimate.value,
        comment: comment.value.trim() || undefined,
        captcha_token: captchaToken.value || undefined,
        captcha_unavailable: captchaBroken.value || !SITEKEY,
        hp_website: hpWebsite.value,
        form_open_ms: Date.now() - openedAt,
        ym_client_id: ymClientId.value ?? undefined,
        // Метки визита прикладываем к самой заявке (P2, code-fixes.md §2.4): мост по хэшу IP
        // связывает клик только с РЕГИСТРАЦИЕЙ в приложении, а заявка с /zaberem до него не
        // доходит вовсе - без этих полей платный лид неотличим от органического.
        ...storedUtm(),
      },
      controller.signal,
    )
    ticket.value = out.ticket
    // Цель шлём ЗДЕСЬ, а не в обработчике клика: засчитывать надо ПРИНЯТУЮ сервером заявку.
    // Автоцель Метрики «отправка формы» этого не умеет — она срабатывает на сам submit, то есть
    // и на опечатку в телефоне, и на непройденную капчу, и на 429. Директ учился бы на людях,
    // которые заявку так и не оставили.
    //
    // РОВНО ОДНА цель на отправку (owner 2026-08-05). Раньше с посадочной уходили обе — общая и
    // уточняющая, — и это создавало ловушку: цель `pickup_request` с условием «Содержит» ловит
    // и `pickup_request_zaberem`, то есть одна заявка считалась бы двумя. Теперь у каждого входа
    // своя цель, а суммарный счёт услуги собирается в Метрике мультицелью из этих двух.
    reachGoal(props.source === 'landing' ? 'pickup_request_zaberem' : 'pickup_request')
    // Форма заменяется экраном успеха, сфокусированная кнопка исчезает из DOM — без явного
    // переноса фокус падает на body и следующий Tab уходит мимо.
    await nextTick()
    done.value?.focus()
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') return
    if (e instanceof ApiError && e.code === 'captcha_failed') {
      failed.value = 'Проверка не прошла. Пройди её ещё раз и отправь заявку заново'
      // Сбрасываем ТОЛЬКО здесь: токен SmartCaptcha одноразовый, и он сгорел. На 429 сервер
      // до проверки не дошёл (квоты стоят раньше капчи) — гнать человека через виджет
      // второй раз не за что.
      captchaRef.value?.reset()
    } else if (e instanceof ApiError && e.status === 429) {
      failed.value = 'Слишком часто. Попробуй чуть позже.'
    } else {
      failed.value =
        'Не получилось отправить. Проверь интернет и попробуй ещё раз или напиши на support@swapswap.ru'
    }
  } finally {
    setBusy(false)
  }
}

onMounted(() => {
  openedAt = Date.now()
  void metrikaClientId().then((id) => {
    ymClientId.value = id
  })
})

onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <div ref="root" class="pkf">
    <div v-if="ticket !== null" ref="done" class="pkf__done" role="status" tabindex="-1">
      <p class="pkf__doneH">Заявка у нас!</p>
      <p class="pkf__doneT">
        <template v-if="ticket"
          >Номер обращения <b>{{ ticket }}</b
          >. </template
        >Перезвоним, как только разберём очередь. Дальше всё на нас: заберём вещи,
        сфотографируем и найдём им новых хозяев.
      </p>
      <slot name="done-actions" />
    </div>

    <form v-else class="pkf__form" novalidate @input="markStart" @submit.prevent="submit">
      <p v-if="props.source === 'modal'" class="pkf__sub">
        Приезжаем пока только по Казани. Сначала перезвоним и обо всём договоримся, время
        встречи выбираешь ты.
      </p>

      <!-- Имя и телефон — один смысловой блок «как с тобой связаться», и в ряд они занимают
           одну высоту вместо двух. Порог 360px, а не медиазапрос: см. шапку файла. -->
      <div class="pkf__row">
        <label class="fld">
          <span class="fld__l">Как тебя зовут</span>
          <input
            v-model="name"
            class="fld__i"
            type="text"
            maxlength="80"
            autocomplete="given-name"
            placeholder="Мария"
            :aria-invalid="showErrors && !!nameError"
            :aria-describedby="showErrors && nameError ? 'pkf-name-err' : undefined"
          />
          <span v-if="showErrors && nameError" id="pkf-name-err" class="fld__e">
            {{ nameError }}
          </span>
        </label>

        <label class="fld">
          <span class="fld__l">Телефон</span>
          <input
            v-model="phone"
            class="fld__i"
            type="tel"
            inputmode="tel"
            maxlength="20"
            autocomplete="tel"
            placeholder="+7 900 000-00-00"
            :aria-invalid="showErrors && !!phoneError"
            :aria-describedby="showErrors && phoneError ? 'pkf-phone-err' : undefined"
          />
          <span v-if="showErrors && phoneError" id="pkf-phone-err" class="fld__e">
            {{ phoneError }}
          </span>
        </label>
      </div>

      <fieldset class="fld fld--set">
        <legend class="fld__l">Сколько примерно вещей</legend>
        <div class="chips">
          <label v-for="e in ESTIMATES" :key="e.value" class="chip">
            <input v-model="estimate" type="radio" name="estimate" :value="e.value" />
            <span>{{ e.label }}</span>
          </label>
        </div>
      </fieldset>

      <!-- Оба поля необязательные, и оба дублируют созвон, с которого работа всё равно
           начинается. Стопкой они добавляли форме треть высоты — тут они по желанию.
           Отдельного поля «Город» не было и раньше (owner 2026-08-01: кнопка не влезала в
           попап): выбирать не из чего, пока город один, а выключенный селект не получает
           фокус, его подпись не читается скринридером и по контрасту он неотличим от
           активного. Настоящий select вернём, когда городов станет больше. -->
      <details class="pkf__more">
        <summary class="pkf__moreS">Добавить место и комментарий</summary>
        <div class="pkf__moreBody">
          <label class="fld">
            <span class="fld__l">Место или метро</span>
            <input
              v-model="district"
              class="fld__i"
              type="text"
              maxlength="80"
              placeholder="Например, Вахитовский"
            />
            <span class="fld__h">Точный адрес не нужен, уточним по телефону.</span>
          </label>

          <label class="fld">
            <span class="fld__l">Ещё что-то важное</span>
            <textarea
              v-model="comment"
              class="fld__i fld__i--area"
              maxlength="500"
              rows="2"
              placeholder="Например: вещей много, лучше приехать на машине"
            />
          </label>
        </div>
      </details>

      <!-- Honeypot: поле вне табуляции и вне экрана. Человек его не видит и не заполнит. -->
      <div class="hp" aria-hidden="true">
        <label>
          Сайт
          <input v-model="hpWebsite" type="text" tabindex="-1" autocomplete="off" />
        </label>
      </div>

      <YandexCaptcha
        v-if="SITEKEY && !captchaBroken"
        ref="captchaRef"
        v-model="captchaToken"
        :sitekey="SITEKEY"
        @error="captchaBroken = true"
      />
      <p v-if="captchaBroken" class="pkf__note">
        Проверка на робота сейчас не грузится. Ничего, отправляй заявку так - если понадобится,
        уточним детали по телефону.
      </p>

      <p v-if="failed" class="pkf__err" role="alert">{{ failed }}</p>

      <button type="submit" class="btn btn--primary btn--block" :disabled="busy">
        {{ busy ? 'Отправляем…' : failed ? 'Попробовать снова' : 'Отправить заявку' }}
      </button>

      <!-- Один абзац вместо двух. Фактов столько же: возраст, право распорядиться вещами,
           основание обработки и куда идти читать. Резать тут нечего, а вот пересказывать
           одно и то же двумя абзацами форма себе позволить не может. -->
      <p class="pkf__legal">
        Оставляя заявку, подтверждаешь: тебе есть 18 лет, а вещи твои или ты вправе ими
        распорядиться. Имя и телефон нужны, чтобы перезвонить и договориться о вывозе; это
        обращение по твоей инициативе, отдельного согласия оно не требует (п. 5 ч. 1 ст. 6
        152-ФЗ).
        <template v-if="SITEKEY && !captchaBroken">
          Форму проверяет SmartCaptcha от Яндекса: сервис смотрит на технические данные
          браузера, чтобы отличить человека от робота.
        </template>
        Где храним данные - в
        <button type="button" class="linklike" @click="legal.open('privacy')">
          Политике конфиденциальности</button
        >.
      </p>
    </form>
  </div>
</template>

<style scoped>
/* Контейнер для container query: компонент живёт в модалке (~509px) и в колонке страницы
   (~390px), поэтому раскладку полей задаёт ширина ФОРМЫ, а не окна. */
.pkf {
  container-type: inline-size;
}

.pkf__form {
  display: grid;
  gap: 1.05rem;
}
.pkf__sub {
  color: var(--muted);
  font-size: var(--step--1);
  margin-bottom: 0.2rem;
}

.pkf__row {
  display: grid;
  gap: 1.05rem;
}
@container (min-width: 360px) {
  .pkf__row {
    grid-template-columns: 1fr 1fr;
    /* Ошибка под одним полем не должна ронять соседнее: выравниваем по верху. */
    align-items: start;
  }
}

.fld {
  display: grid;
  gap: 0.4rem;
  border: 0;
  padding: 0;
  min-width: 0;
}
.fld--set {
  margin: 0;
}
.fld__l {
  font-weight: 600;
  font-size: var(--step--1);
  color: var(--ink);
  padding: 0;
}
.fld__i {
  width: 100%;
  min-height: 44px;
  padding: 0.55rem 0.75rem;
  font: inherit;
  /* РОВНО 16px, а не max(16px, --step-0). 16 — порог, ниже которого iOS зумит страницу на
     фокусе поля, а --step-0 разгонялся до 18px на широких экранах: ввод выходил крупнее
     собственной подписи (14.7px), и в узкой колонке плейсхолдер «+7 900 000-00-00» не
     помещался и обрезался (owner 2026-08-05). Поле не заголовок, расти ему незачем. */
  font-size: 16px;
  color: var(--ink);
  background: var(--bg);
  border: 1.5px solid var(--line);
  border-radius: var(--r-sm);
  transition: border-color var(--dur-1) var(--ease-out);
}
.fld__i::placeholder {
  /* Плейсхолдер тоже обязан читаться: --muted даёт ~5:1 на светлой бумаге. */
  color: var(--muted);
}
.fld__i:focus {
  border-color: var(--primary);
  outline: none;
}
.fld__i[aria-invalid='true'] {
  border-color: var(--accent-deep);
}
.fld__i--area {
  min-height: 76px;
  resize: vertical;
  line-height: 1.5;
}
.fld__h {
  font-size: var(--step--1);
  color: var(--muted);
}
.fld__e {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--accent-deep);
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.chip input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.chip span {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  padding: 0 0.9rem;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  color: var(--ink);
  font-size: var(--step--1);
  font-weight: 600;
  white-space: nowrap;
  transition: background var(--dur-1) var(--ease-out), color var(--dur-1) var(--ease-out);
}
.chip input:checked + span {
  background: var(--primary-deep);
  color: var(--surface);
}
.chip input:focus-visible + span {
  outline: 2px solid var(--primary);
  outline-offset: 3px;
}

/* Раскрывашка необязательных полей. Волосяная линия сверху — во всю ширину, чтобы блок
   читался как продолжение формы, а не как вставленная плашка. */
.pkf__more {
  border-top: 1px solid var(--line);
  padding-top: 0.5rem;
}
.pkf__moreS {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  min-height: 44px;
  color: var(--primary-deep);
  font-size: var(--step--1);
  font-weight: 600;
  cursor: pointer;
  list-style: none;
}
.pkf__moreS::-webkit-details-marker {
  display: none;
}
.pkf__moreS::before {
  content: '+';
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: var(--r-pill);
  background: color-mix(in srgb, var(--primary-deep) 12%, transparent);
  font-size: 1rem;
  line-height: 1;
}
.pkf__more[open] .pkf__moreS::before {
  content: '−';
}
.pkf__moreBody {
  display: grid;
  gap: 1.05rem;
  padding-top: 0.6rem;
  padding-bottom: 0.3rem;
}

.hp {
  position: absolute;
  left: -9999px;
  width: 1px;
  height: 1px;
  overflow: hidden;
}

.pkf__note,
.pkf__legal {
  font-size: var(--step--1);
  color: var(--muted);
  line-height: 1.5;
}
.pkf__err {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--accent-deep);
}
.linklike {
  border: 0;
  padding: 0;
  background: none;
  color: var(--primary-deep);
  font: inherit;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.pkf__done:focus {
  outline: none;
}
.pkf__done {
  display: grid;
  gap: 0.7rem;
  justify-items: start;
  padding-block: 0.5rem;
}
.pkf__doneH {
  font-size: var(--step-1);
  font-weight: 700;
}
.pkf__doneT {
  color: var(--muted);
}
</style>
