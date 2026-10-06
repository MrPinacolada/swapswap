<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import InstallSteps from './InstallSteps.vue'
import QrGetCode from './QrGetCode.vue'
import { useLegalModal } from '../lib/useLegalModal'
import { APK_URL, APK_VERSION, APK_BUILD_DATE, APK_SHA256, APK_READY, isUpdateVisit } from '../lib/apk'
import { reachDownloadGoal, reachInstallView } from '../lib/analytics'
import { STORES, ANY_STORE_READY, storeHref } from '../lib/stores'

const { open } = useLegalModal()

// Read once on setup: when the user arrives from the in-app "new version" prompt
// (`?from=update`), we lead with the update banner. No router — just the query.
// Баннер живёт в APK-панели: сторы обновляют себя сами (ux-гейт 2026-07-19).
const fromUpdate = ref(isUpdateVisit())

// Живой стор → APK перестаёт быть половиной секции и уходит в тихую полосу под ней.
// ИСКЛЮЧЕНИЕ — заход из аппа по баннеру «вышло обновление» (?from=update): такой человек
// пришёл ровно за файлом, и разжаловать панель значит сломать ему путь обновления. Читается
// один раз на setup: обе величины после монтирования не меняются.
const storeFirst = ANY_STORE_READY && !fromUpdate.value

// Мёртвый бейдж «Скоро в …» того же веса, что живой, обесценивает живой: рядом с настоящей
// кнопкой человек тратит долю секунды на «а это тоже кликается, почему тусклое?» — ровно там,
// где вся задача экрана в одном недвусмысленном тапе (ux-гейт 2026-08-31). При стор-first
// кнопками остаются только живые сторы, остальные уходят строкой микрокопии.
// Константы модуля, а не computed: STORES собирается из env на сборке и не меняется.
const badges = storeFirst ? STORES.filter((s) => s.url !== '') : STORES
const soonNames = STORES.filter((s) => s.url === '').map((s) => s.name).join(' и ')

// Микроконверсия под платный трафик (`install_view`): «долистал до кнопок установки». Зачем
// вообще — в analytics.ts рядом с целью.
//
// ЗАДЕРЖКА, а не голое пересечение: секция пролетает в вьюпорте у любого, кто гонит страницу
// вниз к футеру, и без выдержки целью стал бы скролл, а не интерес.
//
// `rootMargin`, а не `threshold`: секция выше экрана телефона, и порог «видно 40% секции»
// не наступил бы там НИКОГДА — цель молча не срабатывала бы ровно на том трафике, ради
// которого заведена. Сжатый снизу root даёт «верх секции поднялся выше 3/4 экрана».
const root = ref<HTMLElement | null>(null)
let io: IntersectionObserver | null = null
let dwell = 0

onMounted(() => {
  if (!('IntersectionObserver' in window) || !root.value) return
  io = new IntersectionObserver(
    ([e]) => {
      if (!e.isIntersecting) return window.clearTimeout(dwell)
      dwell = window.setTimeout(() => {
        io?.disconnect()
        reachInstallView()
      }, 1000)
    },
    { rootMargin: '0px 0px -25% 0px' },
  )
  io.observe(root.value)
})

onBeforeUnmount(() => {
  io?.disconnect()
  window.clearTimeout(dwell)
})
</script>

<template>
  <section id="install" ref="root" class="section">
    <div class="container">
      <div class="install" :class="{ 'install--stores': storeFirst }">
        <div class="install__pitch reveal">
          <!-- Копия — гейт content-marketer 2026-07-19 (сторы-first, humanizer-ru). -->
          <h2>Скачивай там, <span class="q">где удобнее</span></h2>
          <!-- При живом сторе прежний лид («Выбирай: Google Play, App Store или прямой APK»)
               предлагал развилку из трёх путей, из которых реально доступен один, а App Store
               подавал как готовый — и тут же опровергал себя тусклой кнопкой «Скоро». Для
               нетехнической аудитории обещание, опровергнутое на том же экране, бьёт по
               доверию сильнее, чем молчание про iOS (ux-гейт 2026-08-31, п.6).
               ⚠️ Формулировку ниже надо провести через content-marketer. -->
          <p class="lead">
            <template v-if="storeFirst">
              Один тап в магазине - и приложение дальше обновляется само
            </template>
            <template v-else>
              Выбирай: Google Play, App Store или прямой APK для Android.
              Это одно и то же приложение - скачивать безопасно
            </template>
          </p>

          <!-- TODO(brand): заменить на официальные store-бейджи из брендбуков Google/Apple,
               когда владелец даст ссылки (пересобирать официальный арт нельзя — ux-гейт п.4). -->
          <div class="stores">
            <template v-for="s in badges" :key="s.id">
              <!-- `s.url` остаётся признаком «стор живой», а href у Google Play собирается с
                   `referrer=` (P1, code-fixes.md §1.2): бейджи рендерятся циклом, и прямая
                   ссылка здесь была бы четвёртой неразмеченной копией. -->
              <a
                v-if="s.url"
                :href="storeHref(s)"
                class="store-btn"
                rel="noopener"
                @click="reachDownloadGoal(s.goal, $event)"
              >
                <span class="store-btn__icon" aria-hidden="true">
                  <!-- Apple glyph: Font Awesome Free brands (CC BY 4.0, fontawesome.com) -->
                  <svg v-if="s.id === 'app-store'" viewBox="0 0 384 512" width="22" height="22" focusable="false">
                    <path fill="currentColor" d="M318.7 268.7c-.2-36.7 16.4-64.4 50-84.8-18.8-26.9-47.2-41.7-84.7-44.6-35.5-2.8-74.3 20.7-88.5 20.7-15 0-49.4-19.7-76.4-19.7C63.3 141.2 4 184.8 4 273.5q0 39.3 14.4 81.2c12.8 36.7 59 126.7 107.2 125.2 25.2-.6 43-17.9 75.8-17.9 31.8 0 48.3 17.9 76.4 17.9 48.6-.7 90.4-82.5 102.6-119.3-65.2-30.7-61.7-90-61.7-91.9zm-56.6-164.2c27.3-32.4 24.8-61.9 24-72.5-24.1 1.4-52 16.4-67.9 34.9-17.5 19.8-27.8 44.3-25.6 71.9 26.1 2 49.9-11.4 69.5-34.3z"/>
                  </svg>
                  <svg v-else viewBox="0 0 16 16" width="20" height="20" focusable="false">
                    <path fill="currentColor" d="M3 1.4v13.2c0 .3.35.5.6.33l10.15-6.6a.4.4 0 0 0 0-.66L3.6 1.07a.4.4 0 0 0-.6.33z"/>
                  </svg>
                </span>
                <span class="store-btn__label">
                  <span class="store-btn__pre">Скачать в</span>
                  <span class="store-btn__name">{{ s.name }}</span>
                </span>
              </a>
              <!-- QS-L25: нет ссылки → честный disabled «Скоро в …», а не мёртвый линк. -->
              <span v-else class="store-btn store-btn--soon" aria-disabled="true">
                <span class="store-btn__icon" aria-hidden="true">
                  <svg v-if="s.id === 'app-store'" viewBox="0 0 384 512" width="22" height="22" focusable="false">
                    <path fill="currentColor" d="M318.7 268.7c-.2-36.7 16.4-64.4 50-84.8-18.8-26.9-47.2-41.7-84.7-44.6-35.5-2.8-74.3 20.7-88.5 20.7-15 0-49.4-19.7-76.4-19.7C63.3 141.2 4 184.8 4 273.5q0 39.3 14.4 81.2c12.8 36.7 59 126.7 107.2 125.2 25.2-.6 43-17.9 75.8-17.9 31.8 0 48.3 17.9 76.4 17.9 48.6-.7 90.4-82.5 102.6-119.3-65.2-30.7-61.7-90-61.7-91.9zm-56.6-164.2c27.3-32.4 24.8-61.9 24-72.5-24.1 1.4-52 16.4-67.9 34.9-17.5 19.8-27.8 44.3-25.6 71.9 26.1 2 49.9-11.4 69.5-34.3z"/>
                  </svg>
                  <svg v-else viewBox="0 0 16 16" width="20" height="20" focusable="false">
                    <path fill="currentColor" d="M3 1.4v13.2c0 .3.35.5.6.33l10.15-6.6a.4.4 0 0 0 0-.66L3.6 1.07a.4.4 0 0 0-.6.33z"/>
                  </svg>
                </span>
                <span class="store-btn__label">
                  <span class="store-btn__pre">Скоро в</span>
                  <span class="store-btn__name">{{ s.name }}</span>
                </span>
              </span>
            </template>
          </div>

          <!-- Строка вместо бейджа-близнеца: статус iOS не помогает конверсии Android-посетителя,
               ради которого весь экран, но и врать «скоро» молчанием не нужно. -->
          <p v-if="storeFirst && soonNames" class="install__soon">Скоро - и в {{ soonNames }}</p>

          <!-- QR «с компа на телефон» (ux-гейт 2026-08-12): десктопный юзер иначе упирается в
               пересылку ссылки самому себе. Скан → /get, ОС определяет сам телефон. На
               мобильных не рендерится (внутри компонента isMobileLike). -->
          <QrGetCode placement="install" class="install__qr">
            <p class="install__qr-lead">Со своего компьютера?</p>
            <p class="install__qr-hint">Наведи камеру телефона на код - без пересылки ссылки себе</p>
          </QrGetCode>

          <!-- Мостик-якорь (ux-гейт Q1): пока ни один стор не жив, а APK готов — секция не должна
               читаться как «всё недоступно»; единственный рабочий путь называется явно. -->
          <p v-if="!ANY_STORE_READY && APK_READY" class="install__bridge">
            Сторы на модерации - рабочий способ прямо сейчас: <a href="#apk">APK напрямую →</a>
          </p>

          <p class="install__consent">
            Скачивая приложение, вы соглашаетесь с
            <button type="button" class="install__legal" @click="open('privacy')">Политикой конфиденциальности</button>
            и
            <button type="button" class="install__legal" @click="open('tos')">Пользовательским соглашением</button>.
          </p>

          <!-- Перенесено из Safety-блока (ux-гейт 2026-07-19): раскрытие пермишнов и 152-ФЗ
               уместно ровно перед установкой, а не среди продуктовых фич. -->
          <p class="install__perm">
            <svg class="install__perm-ic" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
              <path d="M12 2 4 5v6c0 5 3.4 8.3 8 11 4.6-2.7 8-6 8-11V5l-8-3Z" fill="none"
                stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
              <path d="m9 12 2 2 4-4.5" fill="none" stroke="currentColor" stroke-width="1.8"
                stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            <span>Приложение просит только камеру, фото и геолокацию - без них не собрать карточку вещи. Контакты и переписку не трогаем. Данные хранятся в России, 152-ФЗ.</span>
          </p>
        </div>

        <!-- Запасной путь. При живом сторе — свёрнутая дисклозура (ux-гейт 2026-08-31): для
             95% трафика инструкция по установке файла к их пути не относится, и хэш с четырьмя
             шагами превращается из заботы в шум. Принцип «инструкция — центральный элемент,
             не сноска» (PRODUCT.md) при этом не отменяется, а сужается: доверие концентрируется
             там, где риск остался, — то есть внутри этой дисклозуры, для тех, кто в неё зашёл.
             Пока стора нет — прежняя панель-плита: тогда APK единственный рабочий путь. -->
        <component :is="storeFirst ? 'details' : 'div'" id="apk" class="install__apk reveal">
          <summary v-if="storeFirst" class="install__apk-toggle">
            Android без Google Play? <span>Поставить APK напрямую</span>
          </summary>

          <div v-if="fromUpdate" class="update" role="status">
            <span class="update__glyph" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="20" height="20" focusable="false">
                <path
                  d="M20 11a8 8 0 1 0-1.6 4.8M20 5v6h-6"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                />
              </svg>
            </span>
            <p class="update__text">
              Вышло обновление. Скачай и установи поверх,
              <strong>твои данные сохранятся.</strong>
            </p>
          </div>

          <!-- Заголовок только в панельном режиме: в дисклозуре его роль уже играет summary. -->
          <h3 v-if="!storeFirst" class="install__apk-h">Напрямую</h3>
          <p class="install__apk-text">
            <template v-if="storeFirst">
              Huawei или прошивка без Google-сервисов? Ставь файлом с этой страницы -
              приложение то же самое.
            </template>
            <template v-else>
              Работает на любом Android, даже без Google-сервисов.
              Скачивается с этой страницы, ставится просто.
            </template>
          </p>

          <a
            v-if="APK_READY"
            :href="APK_URL"
            class="btn btn--ghost install__btn"
            @click="reachDownloadGoal('download_apk')"
          >Скачать APK</a>
          <span
            v-else
            class="btn btn--ghost install__btn install__btn--soon"
            aria-disabled="true"
          >Скоро будет доступно</span>

          <div class="install__meta">
            <span class="install__version">Версия {{ APK_VERSION }} · сборка от {{ APK_BUILD_DATE }}</span>
            <span class="install__version">Подписано ключом</span>
          </div>
          <!-- QS-M11: integrity fingerprint — a user can verify the sideloaded APK before installing. -->
          <p v-if="APK_SHA256" class="install__hash">
            SHA-256: <code>{{ APK_SHA256 }}</code>
          </p>
          <p class="install__micro">Android · ~60 МБ · 18+</p>

          <!-- Owner 2026-07-19: свёрнуто всегда, без state-driven open (ux-гейт предлагал
               раскрывать при 0 живых сторов — владелец решил иначе). -->
          <details v-if="!storeFirst" class="install__how">
            <summary>Как установить APK - 4 шага</summary>
            <div class="install__how-body">
              <InstallSteps />
              <p class="install__xiaomi">
                <strong>У тебя Xiaomi?</strong> Разреши установку из неизвестных источников
                один раз - больше телефон не спросит.
              </p>
            </div>
          </details>
          <!-- В стор-first режиме второго уровня раскрытия нет: сюда доходит только тот, кто
               осознанно открыл «Android без Google Play», и прятать от него шаги ещё раз —
               лишний клик на единственном пути, который у него есть. -->
          <div v-else class="install__how">
            <div class="install__how-body">
              <InstallSteps />
              <p class="install__xiaomi">
                <strong>У тебя Xiaomi?</strong> Разреши установку из неизвестных источников
                один раз - больше телефон не спросит.
              </p>
            </div>
          </div>
        </component>
      </div>
    </div>
  </section>
</template>

<style scoped>
.install {
  display: grid;
  gap: clamp(2rem, 5vw, 4rem);
  align-items: start;
}
@media (min-width: 840px) {
  .install { grid-template-columns: 0.98fr 1.02fr; }
}

/* ---- Стор жив: секция становится одной мерной колонкой ----
   Идёт ПОСЛЕ медиа-запроса намеренно: у `.install--stores` и `.install` одна специфичность,
   и двухколоночник перебивается только порядком в исходнике.

   `margin-inline: auto` — не косметика. Двухколоночник был формой «одна история в двух
   половинах», а не «два конкурирующих способа рядом»; когда APK свернулся, во второй
   половине не осталось массы, и колонка повисла у левого края 992-пиксельного бэнда —
   полсекции читались как пустота справа (репорт владельца 2026-08-31). Текст при этом
   остаётся выключен влево: центрировать его — значит повторить финальную CTA-секцию,
   которая идёт следом, и потерять разницу между ними. */
.install--stores {
  grid-template-columns: 1fr;
  gap: clamp(1.4rem, 3vw, 2rem);
  max-width: 58ch;
  margin-inline: auto;
}
.install--stores .install__pitch { max-width: none; }

/* APK теряет плиту и тень: «карточка на --surface» читалась как равный по весу второй путь
   установки — а он нишевый (Android без GMS). Блок остаётся на странице: для Huawei и
   прошивок без Google-сервисов это единственный способ поставить приложение, и по нему же
   приходят обновления к тем, кто ставил файлом. */
.install--stores .install__apk {
  background: none;
  box-shadow: none;
  border-radius: 0;
  border-top: 1px solid var(--line);
  padding: clamp(1rem, 2.5vw, 1.3rem) 0 0;
}
.install--stores .install__apk-text { font-size: var(--step--1); }

/* Дисклозура APK: строка уровня микрокопии, а не третья кнопка. */
.install__apk-toggle { cursor: pointer; font-size: var(--step--1); color: var(--muted); line-height: 1.5; }
.install__apk-toggle span {
  color: var(--primary-deep); /* на бумаге 5.73:1 */
  font-weight: 600;
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, var(--primary-deep) 35%, transparent);
  text-underline-offset: 3px;
  transition: text-decoration-color var(--dur-1) var(--ease-out);
}
.install__apk-toggle:hover span { text-decoration-color: var(--primary-deep); }
.install__apk[open] .install__apk-toggle { margin-bottom: 1.1rem; }

/* Строка вместо мёртвого бейджа-близнеца рядом с живым стором. */
.install__soon { margin-top: 0.85rem; font-size: var(--step--1); color: var(--muted); }

.install__pitch { max-width: 46ch; }
.install__pitch h2 { font-size: var(--step-3); }
.q { color: var(--accent-deep); }
.install__pitch .lead { margin-top: 0.9rem; }

/* ---- Store badges: чёрные, в конвенции официальных бейджей сторов ---- */
.stores { margin-top: 1.6rem; display: flex; flex-wrap: wrap; gap: 0.7rem; }
.store-btn {
  display: inline-flex;
  align-items: center;
  gap: 0.7rem;
  padding: 0.6rem 1.15rem 0.6rem 0.95rem;
  min-height: 56px;
  border-radius: var(--r-md);
  background: var(--btn-bg);
  color: var(--surface);
  text-decoration: none;
  transition: background var(--dur-1) var(--ease-out), transform var(--dur-1) var(--ease-out);
}
.store-btn:hover { background: var(--btn-bg-hover); transform: translateY(-1px); }
.store-btn__icon { display: grid; place-items: center; }
.store-btn__label { display: grid; line-height: 1.15; text-align: left; }
.store-btn__pre { font-size: 0.72rem; font-weight: 500; opacity: 0.85; }
.store-btn__name { font-size: var(--step-0); font-weight: 700; letter-spacing: -0.01em; }
/* QS-L25: disabled-состояние объясняет себя само («Скоро в …»), клики не ловит. */
.store-btn--soon { opacity: 0.55; pointer-events: none; }

.install__bridge {
  margin-top: 1rem;
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--ink);
}
.install__bridge a { color: var(--accent-deep); text-underline-offset: 3px; }

.install__consent {
  margin-top: 1.2rem;
  max-width: 44ch;
  font-size: var(--step--1);
  line-height: 1.5;
  color: var(--muted); /* #6b5e64 on --bg = 5.27:1 (AA) */
}
.install__legal {
  appearance: none;
  border: 0;
  background: none;
  padding: 0;
  font: inherit;
  color: var(--primary-deep); /* on --bg = 5.73:1 */
  font-weight: 600;
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, var(--primary-deep) 35%, transparent);
  text-underline-offset: 3px;
  cursor: pointer;
  transition: text-decoration-color var(--dur-1) var(--ease-out);
}
.install__legal:hover { text-decoration-color: var(--primary-deep); }

/* Плашка пермишнов (перенос из Safety) — тот же тихий вид, что была там. */
.install__qr { margin-top: 1.6rem; }
.install__qr-lead { font-weight: 700; }
.install__qr-hint { margin-top: 0.25rem; font-size: var(--step--1); color: var(--muted); max-width: 28ch; }

.install__perm {
  margin-top: 1.1rem;
  display: flex;
  gap: 0.6rem;
  align-items: flex-start;
  padding: clamp(0.85rem, 2vw, 1.05rem) clamp(0.95rem, 2vw, 1.2rem);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
  border-radius: var(--r-md);
  font-size: var(--step--1);
  color: var(--muted);
  max-width: 56ch;
}
.install__perm-ic { flex: none; margin-top: 0.1em; color: var(--primary); }

/* ---- APK-панель: запасной путь на --surface, тише сторовых бейджей ---- */
.install__apk {
  background: var(--surface);
  border-radius: var(--r-lg);
  box-shadow: var(--shadow-card);
  padding: clamp(1.3rem, 3vw, 1.9rem);
}
.install__apk-h { font-size: var(--step-1); font-weight: 700; }
.install__apk-text { margin-top: 0.5rem; font-size: var(--step-0); color: var(--muted); max-width: 44ch; }

.install__btn { margin-top: 1.1rem; padding-inline: 1.6rem; }
/* QS-L25: no APK configured → the CTA reads as a disabled «soon» chip, never an inert link. */
.install__btn--soon { opacity: 0.55; pointer-events: none; }

.install__meta { margin-top: 0.85rem; display: flex; flex-wrap: wrap; gap: 0.5rem; }
/* Version/key pills — reuse the modal's version-pill affordance. --primary-deep on --surface-sunk ≈ 5.6:1. */
.install__version {
  display: inline-flex;
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--primary-deep);
  background: var(--surface-sunk);
  padding: 0.3em 0.8em;
  border-radius: var(--r-pill);
}
/* QS-M11: the integrity fingerprint — monospace, wraps, quiet. */
.install__hash {
  margin-top: 0.6rem;
  max-width: 44ch;
  font-size: var(--step--2, 0.78rem);
  color: var(--muted);
  word-break: break-all;
}
.install__hash code { font-family: monospace; }
.install__micro { margin-top: 0.7rem; font-size: var(--step--1); color: var(--muted); }

.install__how { margin-top: 1.2rem; border-top: 1px solid var(--line); padding-top: 1rem; }
.install__how summary {
  cursor: pointer;
  font-weight: 700;
  font-size: var(--step-0);
  color: var(--ink);
}
.install__how summary:hover { color: var(--primary-deep); }
.install__how-body { margin-top: 1.1rem; display: grid; gap: 1.1rem; }
.install__xiaomi {
  padding: 0.9rem 1.1rem;
  border-radius: var(--r-md);
  background: var(--surface-sunk);
  font-size: var(--step--1);
}

/* Update banner — a quiet trust strip, not a loud alert. Green carries the
   brand's "second-life / renewal" semantic; the «данные сохранятся» line is
   the load-bearing trust copy, so it gets weight. */
.update {
  margin-bottom: 1.2rem;
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 0.75rem;
  align-items: start;
  padding: 0.85rem 1rem;
  border-radius: var(--r-md);
  background: var(--bg);
  box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--give) 32%, var(--line));
}
.update__glyph {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: var(--r-pill);
  background: color-mix(in srgb, var(--give) 14%, var(--surface));
  color: var(--give-deep); /* #2f5e4e on tinted surface ≈ 6.5:1 */
}
.update__text {
  font-size: var(--step--1);
  line-height: 1.5;
  color: var(--ink);
  align-self: center;
}
.update__text strong { font-weight: 700; color: var(--give-deep); }
</style>
