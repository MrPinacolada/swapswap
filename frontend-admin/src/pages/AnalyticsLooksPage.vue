<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listDailyLooks } from '../api/analytics'
import {
  ANALYTICS_SUBNAV,
  AsyncBlock,
  EmptyState,
  FilterBar,
  PageHeader,
  Pager,
  SubNav,
  useBlock,
} from '../components/ui'
import { fmtDate } from '../lib/format'
import type { DailyLookRow } from '../types'

/**
 * Разбор образов дня (owner 2026-09-04). Экран заводился под конкретный разговор: владелец
 * смотрит кадр, говорит «тут не по погоде», и по строке под ним должно быть видно, что пошло не
 * так.
 *
 * ГЛАВНОЕ ПРАВИЛО ЭТОЙ СТРАНИЦЫ: подпись — историческая. Она пришла из снимка, снятого в момент
 * показа, и НЕ пересчитывается по сегодняшней погоде. Соблазн «а давайте покажем актуальный
 * бадж» надо гасить: тогда владелец разбирал бы не ту выдачу, которую видел человек, и половина
 * замечаний уходила бы в никуда.
 *
 * Снимка может не быть — образ показан до появления колонок, ни разу не открыт или открыт без
 * погоды. Тогда карточка честно говорит «подписи не было», а не подставляет правдоподобную.
 */
const LIMIT = 30
const days = ref(14)
const page = ref(1)
const seed = ref(false)
const expanded = ref<number | null>(null)

const looks = useBlock(() => listDailyLooks(days.value, page.value, LIMIT, seed.value))
onMounted(() => void looks.load())

function apply(): void {
  page.value = 1
  void looks.load()
}
function goTo(p: number): void {
  page.value = Math.max(1, p)
  expanded.value = null
  void looks.load()
}
function toggle(id: number): void {
  expanded.value = expanded.value === id ? null : id
}

/** Значок чипа по тону — тот же набор, что в мобильном `LookViewer.BADGE_ICON`. */
const ICON: Record<string, string> = { ok: '', cold: '❄', hot: '☀', wet: '☂' }

function flags(r: DailyLookRow): string[] {
  const out: string[] = []
  if (r.off_weather) out.push('собран мимо погоды')
  if (r.hidden_at) out.push(`скрыт ${fmtDate(r.hidden_at)}`)
  if (r.saved) out.push('сохранён в лукбук')
  if (r.tryon_failed_slot) out.push(`кадр без слота ${r.tryon_failed_slot}`)
  return out
}
</script>

<template>
  <PageHeader title="Образы дня" subtitle="Что человек видел под кадром в тот день — снимок, не пересчёт.">
    <template #actions><SubNav :items="ANALYTICS_SUBNAV" /></template>
  </PageHeader>

  <div class="page-body">
    <p class="lede">
      Плашка под кадром — то, что человек прочитал в тот день. Она снята в момент показа и не
      пересчитывается по сегодняшней погоде. «Подписи не было» значит, что образ не открывали либо
      погоды в тот момент не было.
    </p>

    <FilterBar submit-label="Показать" :busy="looks.loading" @submit="apply">
      <label class="fld narrow">
        Дней
        <input v-model.number="days" type="number" min="1" max="180" />
      </label>
      <label class="chk">
        <input v-model="seed" type="checkbox" />
        с посевными
      </label>
    </FilterBar>

    <AsyncBlock :block="looks" skeleton="table">
      <template v-if="looks.data">
        <EmptyState
          v-if="!looks.data.length"
          :text="page > 1 ? 'Дальше пусто.' : 'Образов за этот период нет.'"
          :hint="page > 1 ? 'Вернись на страницу назад.' : 'Увеличь окно в днях или включи посевные аккаунты.'"
        />
        <div v-else class="grid">
          <article v-for="r in looks.data" :key="r.id" class="look">
            <div class="frame">
              <img v-if="r.frame_url" :src="r.frame_url" :alt="`Образ ${r.id}`" loading="lazy" />
              <!-- Кадр на своём фото человека не показываем: по согласию (Цель 7) результат примерки
                   виден только ему. Разбор «не по погоде» держится на подписи, баллах и составе. -->
              <div v-else-if="r.frame_hidden" class="noframe">кадр на своём фото · скрыт</div>
              <div v-else class="noframe">кадр не отрисован</div>
            </div>

            <div class="body">
              <div class="head">
                <span class="lid">look {{ r.id }}</span>
                <span class="muted">{{ r.daily_on }}</span>
              </div>

              <p v-if="r.caption" class="chip">
                <span v-if="r.badge_tone && ICON[r.badge_tone]">{{ ICON[r.badge_tone] }} </span>
                {{ r.caption }}
              </p>
              <p v-else class="chip none">подписи не было</p>
              <p v-if="r.off_weather_line" class="off">{{ r.off_weather_line }}</p>

              <p class="meta">
                user {{ r.user_id }} · {{ r.user_name || '—' }} · {{ r.city || 'город не указан' }}
              </p>
              <p v-if="flags(r).length" class="meta flags">{{ flags(r).join(' · ') }}</p>

              <button class="btn small ghost" type="button" :aria-expanded="expanded === r.id" @click="toggle(r.id)">
                {{ expanded === r.id ? 'скрыть состав' : `состав, ${r.items.length}` }}
              </button>

              <ul v-if="expanded === r.id" class="items">
                <li v-for="it in r.items" :key="it.wardrobe_item_id" class="item">
                  <img v-if="it.photo_url" :src="it.photo_url" :alt="it.title || ''" loading="lazy" />
                  <div class="what">
                    <span class="ttl">{{ it.title || '—' }}</span>
                    <span class="sub">
                      {{ it.slot }} · wi{{ it.wardrobe_item_id }} · {{ it.group_key || '—' }}
                      <template v-if="it.category_key"> · {{ it.category_key }}</template>
                      · тепло {{ it.warmth || 'неизвестно' }}
                    </span>
                  </div>
                  <!-- Балл на момент показа. Порог отбора 30, порог комфорта 62 — ниже второго вещь
                       уже тянет образ в предупреждение, и именно она обычно и есть ответ на вопрос
                       «почему тут не по погоде». -->
                  <span v-if="it.score != null" class="score" :class="{ warn: it.score < 62, bad: it.score < 30 }">
                    {{ it.score.toFixed(0) }}
                  </span>
                  <span v-else class="score muted">—</span>
                </li>
                <li v-if="r.shown_at" class="cond">
                  в тот момент: {{ r.feels_like_c }}° ощущалось, {{ r.condition || '—' }}, опорная
                  {{ r.t_ref }}° · снято {{ fmtDate(r.shown_at) }}
                </li>
              </ul>
            </div>
          </article>
        </div>
        <Pager :page="page" :has-next="looks.data.length >= LIMIT" :disabled="looks.loading" @change="goTo" />
      </template>
    </AsyncBlock>
  </div>
</template>

<style scoped>
.grid {
  display: grid;
  gap: var(--s-4);
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
}
/* Своя карточка образа (не глобальный .card: у неё кадр во всю ширину и нулевой паддинг). */
.look {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.frame {
  aspect-ratio: 3 / 4;
  background: var(--surface-sunk);
}
.frame img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.noframe {
  display: grid;
  place-items: center;
  height: 100%;
  color: var(--muted);
  font-size: var(--t-sm);
}
.body {
  padding: var(--s-3) 14px 14px;
  display: flex;
  flex-direction: column;
  gap: var(--s-2);
}
.head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--s-2);
}
.lid {
  font-weight: 700;
  font-size: var(--t-body);
}
/* Плашка нарисована как в приложении: тёмный пилюльный чип сразу под кадром. Это единственная
   строка карточки, которую человек действительно читал, поэтому она и стоит первой. */
.chip {
  margin: 0;
  align-self: flex-start;
  background: var(--ink);
  color: var(--on-deep);
  border-radius: var(--r-pill);
  padding: 5px var(--s-3);
  font-size: var(--t-sm);
}
.chip.none {
  background: var(--surface-sunk);
  color: var(--muted);
}
.off {
  margin: 0;
  font-size: var(--t-cap);
  color: var(--accent-deep);
}
.meta {
  margin: 0;
  font-size: var(--t-cap);
  color: var(--muted);
}
.flags {
  color: var(--accent-deep);
}
.items {
  list-style: none;
  margin: var(--s-1) 0 0;
  padding: 10px 0 0;
  border-top: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: var(--s-2);
}
.item {
  display: flex;
  align-items: center;
  gap: var(--s-2);
}
.item img {
  width: 34px;
  height: 44px;
  object-fit: cover;
  border-radius: var(--r-sm);
  background: var(--surface-sunk);
}
.what {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
}
.ttl {
  font-size: var(--t-sm);
}
.sub {
  font-size: 11px;
  color: var(--muted);
}
.score {
  font-variant-numeric: tabular-nums;
  font-size: var(--t-sm);
  color: var(--ok);
}
.score.warn {
  color: var(--warn);
}
.score.bad {
  color: var(--bad);
  font-weight: 600;
}
.cond {
  font-size: 11px;
  color: var(--muted);
}
</style>
