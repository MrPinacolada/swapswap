<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { acceptInvite, previewInvite } from '../api/admins'
import { ApiError } from '../api/client'
import { fmtDate } from '../lib/format'
import { auth } from '../stores/auth'
import type { InvitePreviewOut } from '../types'

/**
 * D-139: принятие приглашения в CRM.
 *
 * Токен приезжает во ФРАГМЕНТЕ адреса (`/invite#<token>`) — фрагмент не уходит на сервер, не
 * попадает в access-лог, Referer и серверную историю (R-3). Страница читает его один раз в
 * память компонента и сразу стирает из адресной строки (R-48). В localStorage/sessionStorage он
 * не попадает никогда (R-49): перезагрузка = «открой ссылку заново», и об этом сказано на экране.
 * До ухода со страницы токен ещё лежит в памяти vue-router (`route.hash` / `route.fullPath`
 * текущей записи) — в storage это не попадает, приемлемо (15 M2).
 *
 * Сессия админки (если она открыта в соседней вкладке) здесь не используется: preview и accept
 * ходят без bearer (R-48). Но accept ВЫДАЁТ новую сессию и кладёт её в общий localStorage — при
 * живой сессии владельца это молча перезаписало бы её во всех вкладках (15 H1). Поэтому при
 * живой сессии форма не рендерится: сначала «Выйти и продолжить» или приватное окно.
 */
const router = useRouter()

type Stage = 'loading' | 'invalid' | 'form' | 'done'
const stage = ref<Stage>('loading')
const token = ref('')
const preview = ref<InvitePreviewOut | null>(null)
/** true — токена в адресе не было вовсе (перезагрузка или обрезанная ссылка). */
const noToken = ref(false)

const displayName = ref('')
const login = ref('')
const password = ref('')
const password2 = ref('')
const showPw = ref(false)
const consent = ref(false)
const busy = ref(false)
const serverError = ref('')
const loginError = ref('')

/** Логин фиксирован у re-enroll-инвайта (R-31): поле показываем, но не даём менять. */
const loginLocked = computed(() => !!preview.value?.login)

/** 15 H1: живая сессия в этом браузере. Пока она есть, вместо формы — предложение выйти.
 *  На стадии `done` сессия уже НОВАЯ (acceptSession) — это не блок. */
const sessionBlocks = computed(() => stage.value === 'form' && auth.isAuthed)
const sessionName = computed(() => auth.me?.display_name ?? '')

function leaveSession(): void {
  // logout отзывает токен на сервере (beacon) и чистит localStorage → форма появится сама.
  auth.logout()
}

async function boot(): Promise<void> {
  const raw = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : ''
  // Фрагмент стираем ДО любого запроса: даже если preview упадёт, токена в адресе уже нет.
  // Состояние vue-router (`{position, back, forward, current}`) сохраняем, только `current`
  // подменяем на адрес без фрагмента: `replaceState(null)` ломал бы обработку «назад» (15 M2).
  if (window.location.hash) {
    const state = (window.history.state ?? {}) as Record<string, unknown>
    window.history.replaceState({ ...state, current: '/invite' }, '', '/invite')
  }
  if (!raw) {
    noToken.value = true
    stage.value = 'invalid'
    return
  }
  noToken.value = false
  token.value = raw
  stage.value = 'loading'
  try {
    preview.value = await previewInvite(raw)
    if (preview.value.login) login.value = preview.value.login
    stage.value = 'form'
  } catch {
    // R-8: любой невалидный токен — один и тот же 404. Различать нечего.
    stage.value = 'invalid'
  }
}

// Вторая ссылка, вставленная в ту же вкладку, меняет только фрагмент — страница не
// перезагружается и onMounted не повторяется. Слушаем hashchange, иначе человек с новой
// ссылкой упрётся в «недействительна» от старой.
onMounted(() => {
  void boot()
  // Имя для блока «ты уже в панели как …»: `me` на этой странице гард не грузит. Если токен
  // протух, глобальный 401-хендлер снимет сессию — и форма откроется сама.
  if (auth.isAuthed) void auth.ensureMe()
  window.addEventListener('hashchange', boot)
})
onUnmounted(() => window.removeEventListener('hashchange', boot))

// ── Валидация по правилам бэка (R-14, R-16), чтобы 422 не был первым сигналом.
// Зеркало констант бэка: LOGIN_MAX_LEN=32, PASSWORD_MIN/MAX=12/128, DISPLAY_NAME_MAX_LEN=60
// (`services/admin_account_service.py`, `core/security.py`).
const LOGIN_RE = /^[a-z0-9_.-]{3,32}$/

const loginNorm = computed(() => login.value.trim().toLowerCase())
const loginHint = computed(() => {
  if (loginLocked.value) return ''
  const v = loginNorm.value
  if (!v) return ''
  if (!LOGIN_RE.test(v)) return '3–32 символа: латиница, цифры, точка, дефис, подчёркивание.'
  if (/^\d+$/.test(v)) return 'Логин не может состоять из одних цифр.'
  return ''
})
const pwHint = computed(() => {
  const p = password.value
  if (!p) return ''
  if (p.length < 12) return `Ещё ${12 - p.length}: минимум 12 символов, без правил про спецсимволы.`
  if (p.length > 128) return 'Слишком длинный: максимум 128 символов.'
  if (loginNorm.value && p.toLowerCase().includes(loginNorm.value))
    return 'Пароль не должен содержать логин.'
  if (displayName.value.trim() && p.toLowerCase() === displayName.value.trim().toLowerCase())
    return 'Пароль не должен совпадать с именем.'
  return ''
})
const pw2Hint = computed(() =>
  password2.value && password2.value !== password.value ? 'Пароли не совпадают.' : '',
)

const canSubmit = computed(
  () =>
    !!displayName.value.trim() &&
    !!loginNorm.value &&
    !loginHint.value &&
    password.value.length >= 12 &&
    !pwHint.value &&
    password2.value === password.value &&
    consent.value &&
    !busy.value,
)

/** 422 бэка приходит как «password: Value error, Пароль короче 12 символов.» (core/errors.py):
 *  префикс с именем поля человеку не нужен (15 L9). */
function humanize422(msg: string): string {
  return msg.replace(/^\w+: Value error, /, '')
}

async function submit(): Promise<void> {
  if (!canSubmit.value || sessionBlocks.value) return
  busy.value = true
  serverError.value = ''
  loginError.value = ''
  try {
    const res = await acceptInvite({
      token: token.value,
      login: loginNorm.value,
      display_name: displayName.value.trim(),
      password: password.value,
      consent: true,
    })
    if (!res.access_token) throw new Error('Сервер не выдал сессию')
    // Токен своё отработал — не держим его в памяти дольше необходимого.
    token.value = ''
    password.value = ''
    password2.value = ''
    stage.value = 'done'
    // R-51: сессия принята → немедленно на регистрацию ключа. Гард не пустит никуда больше.
    // Именно `router.replace`, НЕ push: с push запись `/invite#<token>` осталась бы в
    // `history.state.back` следующей записи. Не менять.
    auth.acceptSession(res.access_token, res.must_enroll_passkey !== false)
    void router.replace('/enroll-passkey')
  } catch (e) {
    if (e instanceof ApiError && e.code === 'login_taken') {
      loginError.value = 'Этот логин уже занят, выбери другой.'
    } else if (e instanceof ApiError && e.code === 'login_mismatch') {
      // Re-enroll: логин закреплён за учёткой, менять его нельзя (BE-B 09, отступление 4).
      loginError.value = 'Эта ссылка для уже существующей учётки, логин у неё свой. Впиши его.'
    } else if (e instanceof ApiError && e.code === 'invite_invalid') {
      stage.value = 'invalid'
    } else if (e instanceof ApiError && e.status === 429) {
      serverError.value = 'Слишком много попыток. Подожди несколько минут и попробуй снова.'
    } else if (e instanceof ApiError) {
      serverError.value = e.status === 422 ? humanize422(e.message) : e.message
    } else {
      serverError.value = 'Не получилось создать учётку. Проверь связь и попробуй ещё раз.'
    }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="wrap">
    <div class="card panel">
      <div class="brand">SWAP · CRM</div>

      <div v-if="stage === 'loading'" class="row center"><div class="spinner" /></div>

      <template v-else-if="stage === 'invalid'">
        <h1 class="h">Ссылка недействительна</h1>
        <p class="lead">
          Ссылка недействительна: истекла или уже использована. Попроси того, кто её прислал,
          создать новую.
        </p>
        <p v-if="noToken" class="note">
          После обновления страницы открой ссылку из сообщения заново: она работает только при
          первом открытии и нигде не сохраняется.
        </p>
      </template>

      <template v-else-if="sessionBlocks">
        <h1 class="h">Ты уже в панели{{ sessionName ? ` как ${sessionName}` : '' }}</h1>
        <p class="lead">
          Принять приглашение можно только без открытой сессии: иначе новая учётка заменила бы
          твою во всех вкладках CRM. Выйди из панели здесь или открой ссылку в приватном окне.
        </p>
        <p v-if="preview?.label" class="note">Приглашение для {{ preview.label }}.</p>
        <button class="btn rose full" type="button" @click="leaveSession">Выйти и продолжить</button>
        <p class="note">Ссылка при этом не сгорает: форма откроется сразу после выхода.</p>
      </template>

      <template v-else-if="stage === 'form'">
        <h1 class="h">Приглашение{{ preview?.label ? ` для ${preview.label}` : '' }}</h1>
        <p class="lead">
          Это админ-панель SWAP. Вход сюда отдельный от приложения: логин и пароль плюс ключ для
          входа с телефона или компьютера.
        </p>
        <p v-if="preview?.expires_at" class="note">
          Ссылка действует до {{ fmtDate(preview.expires_at) }} и сработает один раз. Не обновляй
          страницу до конца: придётся открывать ссылку заново.
        </p>

        <form class="form" @submit.prevent="submit">
          <div class="field">
            <label for="dn">Как тебя называть</label>
            <input
              id="dn"
              v-model="displayName"
              type="text"
              maxlength="60"
              autocomplete="name"
              placeholder="Аня"
            />
            <span class="hint">Имя увидят в журнале действий, в одной строке с твоими решениями.</span>
          </div>

          <div class="field">
            <label for="lg">Логин</label>
            <input
              id="lg"
              v-model="login"
              type="text"
              autocomplete="username"
              autocapitalize="none"
              autocorrect="off"
              spellcheck="false"
              maxlength="32"
              :readonly="loginLocked"
              :aria-invalid="!!(loginHint || loginError)"
              aria-describedby="lg-hint"
              placeholder="anya"
            />
            <span v-if="loginError" id="lg-hint" class="hint bad">{{ loginError }}</span>
            <span v-else-if="loginHint" id="lg-hint" class="hint bad">{{ loginHint }}</span>
            <span v-else-if="loginLocked" id="lg-hint" class="hint">
              Логин закреплён за твоей учёткой: меняется только пароль и ключ.
            </span>
            <span v-else id="lg-hint" class="hint">Латиница и цифры, строчными. Это не телефон.</span>
          </div>

          <div class="field">
            <div class="lbl-row">
              <label for="pw">Пароль</label>
              <button type="button" class="linkish" :aria-pressed="showPw" @click="showPw = !showPw">
                {{ showPw ? 'Скрыть' : 'Показать' }}
              </button>
            </div>
            <input
              id="pw"
              v-model="password"
              :type="showPw ? 'text' : 'password'"
              autocomplete="new-password"
              maxlength="128"
              :aria-invalid="!!pwHint"
              aria-describedby="pw-hint"
            />
            <span id="pw-hint" class="hint" :class="{ bad: pwHint }">
              {{ pwHint || 'От 12 символов. Фраза из нескольких слов подойдёт лучше, чем набор знаков.' }}
            </span>
          </div>

          <div class="field">
            <label for="pw2">Пароль ещё раз</label>
            <input
              id="pw2"
              v-model="password2"
              :type="showPw ? 'text' : 'password'"
              autocomplete="new-password"
              maxlength="128"
              :aria-invalid="!!pw2Hint"
              aria-describedby="pw2-hint"
            />
            <span v-if="pw2Hint" id="pw2-hint" class="hint bad">{{ pw2Hint }}</span>
          </div>

          <!-- Legal 03 п.1: явное согласие действием; чекбокс НЕ преддефолтный. Версию текста
               фиксирует бэк в admin_accounts.consent_version. Формулировка гендерно-нейтральная
               (15 L3): «ознакомлена» → «мне известно»; состав данных, цели и обязательства те же. -->
          <label class="consent">
            <input v-model="consent" type="checkbox" />
            <span>
              Принимая приглашение, я: (1) даю согласие на обработку моих персональных данных
              (имя, логин, IP и время входов, действия в системе) SWAP в целях администрирования
              доступа к CRM и учёта операторских действий; (2) подтверждаю, что мне известно о
              том, что в CRM я буду видеть персональные данные пользователей SWAP (телефоны,
              геометки, фото), и обязуюсь не разглашать их и не использовать вне выполнения
              возложенных задач.
            </span>
          </label>

          <p v-if="serverError" class="hint bad block" role="alert">{{ serverError }}</p>

          <button class="btn rose full" type="submit" :disabled="!canSubmit">
            {{ busy ? 'Создаём учётку…' : 'Создать учётку' }}
          </button>
          <p class="note">Следующим шагом браузер попросит завести ключ входа: это обязательно.</p>
        </form>
      </template>

      <template v-else>
        <h1 class="h">Учётка создана</h1>
        <p class="lead">Переходим к ключу входа…</p>
      </template>
    </div>
  </div>
</template>

<style scoped>
.wrap {
  min-height: 100vh;
  display: grid;
  place-items: start center;
  padding: var(--s-5) var(--s-4) var(--s-7);
}
.panel {
  width: 100%;
  max-width: 460px;
  padding: 28px 28px var(--s-5);
  margin-top: clamp(0px, 6vh, 56px);
}
.brand {
  font-family: var(--font-display);
  font-weight: 800;
  font-size: var(--t-h1);
  color: var(--primary-deep);
  letter-spacing: -0.03em;
  margin-bottom: var(--s-4);
}
.h {
  font-size: var(--t-h1);
  margin-bottom: var(--s-2);
  text-wrap: balance;
}
.lead {
  line-height: 1.5;
  margin-bottom: 10px;
  max-width: 60ch;
}
.note {
  font-size: var(--t-cap);
  line-height: 1.45;
  color: var(--muted);
  margin: 10px 0 0;
}
.form {
  margin-top: var(--s-5);
}
.center {
  justify-content: center;
  padding: var(--s-5) 0;
}
.lbl-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.lbl-row label {
  font-weight: 600;
  font-size: var(--t-sm);
}
/* «Показать»: текстовая кнопка, но с высотой (15 H5). Отрицательный правый отступ
   компенсирует паддинг, чтобы текст остался по правому краю поля. */
.linkish {
  display: inline-flex;
  align-items: center;
  min-height: 32px;
  padding: 0 var(--s-2);
  margin-right: calc(-1 * var(--s-2));
  background: none;
  border: none;
  color: var(--primary-deep);
  font-size: var(--t-cap);
  font-weight: 600;
}
input[readonly] {
  background: var(--surface-sunk);
  color: var(--muted);
}
.hint.bad {
  color: var(--danger);
}
.hint.block {
  display: block;
  margin: 0 0 var(--s-3);
}
.consent {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 10px;
  align-items: start;
  margin: var(--s-1) 0 var(--s-4);
  font-size: var(--t-sm);
  line-height: 1.5;
  color: var(--ink);
}
.consent input {
  width: 18px;
  height: 18px;
  margin-top: 2px;
  accent-color: var(--primary-deep);
}
.full {
  width: 100%;
  min-height: 46px;
}
@media (max-width: 720px) {
  .linkish {
    min-height: 44px;
  }
}
</style>
