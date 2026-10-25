<script setup lang="ts">
import { computed, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'

import { plural } from './lib/format'
import { ROUTE } from './router'
import { auth } from './stores/auth'
import { moneyBadge, refreshMoneyBadge } from './stores/money'
import { toastState } from './stores/toast'

const route = useRoute()
const router = useRouter()
// D-86: у сессии посевного аккаунта своя обвязка и НЕТ бокового меню — уйти из неё случайным
// кликом по «Модерации» нельзя by design: там был бы посевной токен вместо админского.
const isSeedSession = computed(() => route.name === ROUTE.seedSession)
// D-139: страница инвайта и обязательная регистрация ключа живут без оболочки: у первой нет
// сессии, у второй сессия годится только для одного действия (R-48, R-51). По `name`, не по
// `path` (15 M1): `/invite/` со слешем — тот же маршрут.
const isBare = computed(
  () => route.name === ROUTE.login || route.name === ROUTE.invite || route.name === ROUTE.enroll,
)
const showShell = computed(
  () => auth.isAuthed && !auth.mustEnrollPasskey && !isBare.value && !isSeedSession.value,
)

// QS-M17 (B-65): a mid-session 401 (12h token expiry) calls auth.logout() from the api client, which
// nulls the token but triggers no navigation — router.beforeEach only fires on a route change, so the
// shell just unmounts and leaves the moderator on a chrome-less dead-end. Drive the redirect here.
// /enroll-passkey has its own watcher (15 M7): it is bare, but a dead session there needs /login too.
watch(
  () => auth.isAuthed,
  (authed) => {
    if (!authed && !isBare.value && !isSeedSession.value) void router.push('/login')
  },
)

// 15 M8: 403 `passkey_enrollment_required` mid-session поднимает `mustEnroll` в store; сюда —
// навигация (store не импортирует router). Иначе именная учётка без ключа, которую гард пропустил
// при сетевой ошибке `me`, сидела бы в панели, где каждый блок в ошибке.
watch(
  () => auth.mustEnrollPasskey,
  (must) => {
    if (must && auth.isAuthed && route.name !== ROUTE.enroll && !isSeedSession.value) {
      void router.replace('/enroll-passkey')
    }
  },
)

// Бейдж «часы ждут заполнения» на пункте «Деньги» (04-ux §4.1): один запрос при появлении
// оболочки, дальше — по событиям из вкладки «Часы». Ошибка — молча ноль.
watch(
  showShell,
  (on) => {
    if (on && !moneyBadge.loaded) void refreshMoneyBadge()
  },
  { immediate: true },
)

function logout(): void {
  auth.logout()
  void router.push('/login')
}
</script>

<template>
  <div v-if="showShell" class="shell">
    <nav class="sidebar">
      <div class="brand">SWAP · CRM</div>
      <RouterLink class="nav-link" to="/events">Эвенты</RouterLink>
      <!-- «Деньги» вторым пунктом: на телефоне меню — одна прокручиваемая строка, и раздел,
           куда заходят «вписать строку сразу после ивента», должен быть под рукой (04-ux §1.5). -->
      <RouterLink class="nav-link" to="/money">
        Деньги
        <span
          v-if="moneyBadge.pendingHours > 0"
          class="nav-badge"
          :title="`Часы: ${plural(moneyBadge.pendingHours, 'строка ждёт', 'строки ждут', 'строк ждут')} «передано за 14 дней»`"
        >
          {{ moneyBadge.pendingHours }}
        </span>
      </RouterLink>
      <!-- Волна 7 (4.2): разделы Даром прячутся при выключенном Даром (гард уводит и прямой адрес). -->
      <template v-if="!auth.daromOff">
        <RouterLink class="nav-link" to="/moderation">Модерация вещей</RouterLink>
        <RouterLink class="nav-link" to="/neuro-audit">Вердикты нейронки</RouterLink>
        <RouterLink class="nav-link" to="/deals">Споры</RouterLink>
      </template>
      <!-- D-175/D-176: посты в Telegram-канал. Подсвечен на всех подстраницах раздела. -->
      <RouterLink
        class="nav-link"
        :class="{ 'router-link-active': route.path.startsWith('/autopost') }"
        to="/autopost"
      >
        Автопостинг
      </RouterLink>
      <!-- §17: мода в образе дня, рядом с автопостингом. -->
      <RouterLink class="nav-link" to="/fashion">Мода</RouterLink>
      <RouterLink class="nav-link" to="/users">Люди</RouterLink>
      <RouterLink class="nav-link" to="/user-reports">Жалобы</RouterLink>
      <RouterLink class="nav-link" to="/feedback">Обратная связь</RouterLink>
      <RouterLink v-if="!auth.daromOff" class="nav-link" to="/pickup-requests">Заявки на вывоз</RouterLink>
      <!-- «Твой мудборд»: анкеты с лендинга /mood. Подсвечен и на карточке анкеты. -->
      <RouterLink
        class="nav-link"
        :class="{ 'router-link-active': route.path.startsWith('/moodboard') }"
        to="/moodboard"
      >
        Мудборд
      </RouterLink>
      <!-- D-151 / D-166: промокоды на баллы, одноразовые и для листовок (только владелец). Пункт
           подсвечен на обеих вкладках раздела. -->
      <RouterLink
        v-if="auth.isSuperadmin && !auth.daromOff"
        class="nav-link"
        :class="{ 'router-link-active': route.path.startsWith('/promo-') }"
        to="/promo-codes"
      >
        Промокоды
      </RouterLink>
      <!-- D-0.36: магазины-партнёры (SWAP Shop) и очередь узлов категорий. -->
      <RouterLink class="nav-link" to="/shop/stores">Магазины</RouterLink>
      <RouterLink v-if="!auth.daromOff" class="nav-link" to="/seed-accounts">Посевные аккаунты</RouterLink>
      <RouterLink class="nav-link" to="/analytics">Аналитика</RouterLink>
      <RouterLink class="nav-link" to="/notify-targets">Уведомления</RouterLink>
      <RouterLink class="nav-link" to="/passkeys">Ключи входа</RouterLink>
      <RouterLink v-if="auth.isSuperadmin" class="nav-link" to="/admins">Админы</RouterLink>
      <div class="nav-spacer" />
      <div v-if="auth.me?.display_name && !auth.isSuperadmin" class="who" :title="auth.me.login ?? ''">
        {{ auth.me.display_name }}
      </div>
      <button type="button" class="nav-link logout" @click="logout">Выйти</button>
    </nav>
    <main class="main"><RouterView /></main>
  </div>
  <RouterView v-else />

  <div v-if="toastState.message" :key="toastState.key" class="toast" :class="{ err: toastState.err }">
    {{ toastState.message }}
  </div>
</template>

<style scoped>
.logout {
  background: none;
  border: none;
  text-align: left;
  font: inherit;
}
.nav-badge {
  min-width: 22px;
  height: 22px;
  padding: 0 7px;
  display: inline-grid;
  place-items: center;
  border-radius: var(--r-pill);
  background: var(--warn);
  color: #fff;
  font-size: var(--t-cap);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  line-height: 1;
}
.who {
  padding: 6px 12px 2px;
  font-size: var(--t-cap);
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@media (max-width: 720px) {
  .who {
    display: none;
  }
}
</style>
