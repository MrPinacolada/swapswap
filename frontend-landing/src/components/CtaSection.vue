<script setup lang="ts">
import MarkerText from './MarkerText.vue'
import QrGetCode from './QrGetCode.vue'
import { useLegalModal } from '../lib/useLegalModal'
import { APK_URL, APK_READY } from '../lib/apk'
import { reachDownloadGoal } from '../lib/analytics'
import { APP_STORE_URL, APP_STORE_READY, GOOGLE_PLAY_READY, playUrl } from '../lib/stores'

const { open } = useLegalModal()

// Play-ссылка с меткой источника установки (P1, code-fixes.md §1.2). Считается один раз на
// setup: мост `swap.utm` наполняется в main.ts ДО монтирования и за жизнь страницы не меняется.
const playHref = playUrl('cta')
</script>

<template>
  <section id="download" class="cta">
    <div class="container cta__inner reveal">
      <p class="cta__kicker">Казань · по районам</p>
      <h2 class="cta__big">Твой шкаф<br />скажет <MarkerText>спасибо</MarkerText></h2>
      <!-- Копия под заголовком — owner 2026-07-30, дословно. Пара «Отдай / Забери» снята
           (owner): она дословно повторяла H1 в hero. -->
      <p class="cta__lead">
        Бесплатный обмен одеждой в Казани. Дай вторую жизнь одежде, которая просто висит в шкафу.
        Отдавай, забирай, знакомься — кто-то рядом уже ищет то, что у тебя пылится и не носится.
      </p>

      <!-- Две платформы рядом: Android — живой путь (чёрная primary), iOS — обводка.
           QS-L25: нет ссылки → честный disabled «Скоро в App Store», а не мёртвый линк. -->
      <div class="cta__actions">
        <a
          v-if="GOOGLE_PLAY_READY"
          :href="playHref"
          class="btn btn--primary cta__btn"
          rel="noopener"
          @click="reachDownloadGoal('download_google_play')"
        >Скачать в Google Play</a>
        <!-- Пока стора нет — главной кнопкой остаётся прямой APK (так лендинг жил всю альфу). -->
        <a
          v-else-if="APK_READY"
          :href="APK_URL"
          class="btn btn--primary cta__btn"
          @click="reachDownloadGoal('download_apk')"
        >Скачать APK</a>
        <span v-else class="btn btn--primary cta__btn cta__btn--soon" aria-disabled="true">Скоро будет доступно</span>

        <a
          v-if="APP_STORE_READY"
          :href="APP_STORE_URL"
          class="btn cta__btn cta__btn--ios"
          rel="noopener"
          @click="reachDownloadGoal('download_app_store')"
        >
          <svg class="cta__apple" viewBox="0 0 384 512" width="20" height="20" aria-hidden="true" focusable="false">
            <!-- Apple glyph: Font Awesome Free brands (CC BY 4.0, fontawesome.com) -->
            <path fill="currentColor" d="M318.7 268.7c-.2-36.7 16.4-64.4 50-84.8-18.8-26.9-47.2-41.7-84.7-44.6-35.5-2.8-74.3 20.7-88.5 20.7-15 0-49.4-19.7-76.4-19.7C63.3 141.2 4 184.8 4 273.5q0 39.3 14.4 81.2c12.8 36.7 59 126.7 107.2 125.2 25.2-.6 43-17.9 75.8-17.9 31.8 0 48.3 17.9 76.4 17.9 48.6-.7 90.4-82.5 102.6-119.3-65.2-30.7-61.7-90-61.7-91.9zm-56.6-164.2c27.3-32.4 24.8-61.9 24-72.5-24.1 1.4-52 16.4-67.9 34.9-17.5 19.8-27.8 44.3-25.6 71.9 26.1 2 49.9-11.4 69.5-34.3z"/>
          </svg>
          Скачать в App Store
        </a>
        <span v-else class="btn cta__btn cta__btn--ios cta__btn--soon" aria-disabled="true">
          <svg class="cta__apple" viewBox="0 0 384 512" width="20" height="20" aria-hidden="true" focusable="false">
            <path fill="currentColor" d="M318.7 268.7c-.2-36.7 16.4-64.4 50-84.8-18.8-26.9-47.2-41.7-84.7-44.6-35.5-2.8-74.3 20.7-88.5 20.7-15 0-49.4-19.7-76.4-19.7C63.3 141.2 4 184.8 4 273.5q0 39.3 14.4 81.2c12.8 36.7 59 126.7 107.2 125.2 25.2-.6 43-17.9 75.8-17.9 31.8 0 48.3 17.9 76.4 17.9 48.6-.7 90.4-82.5 102.6-119.3-65.2-30.7-61.7-90-61.7-91.9zm-56.6-164.2c27.3-32.4 24.8-61.9 24-72.5-24.1 1.4-52 16.4-67.9 34.9-17.5 19.8-27.8 44.3-25.6 71.9 26.1 2 49.9-11.4 69.5-34.3z"/>
          </svg>
          Скоро в App Store
        </span>
      </div>

      <!-- Спасательный люк для Android без Google-сервисов. Не косметика: /get уводит ЛЮБОЙ
           Android-телефон именно сюда (#download), и на Huawei/прошивке без GMS кнопка Google
           Play — тупик. Строка тихая, потому что путь нишевый. -->
      <p v-if="GOOGLE_PLAY_READY && APK_READY" class="cta__alt">
        Android без Google Play —
        <a :href="APK_URL" @click="reachDownloadGoal('download_apk')">скачай APK напрямую</a>
      </p>

      <!-- QR «с компа на телефон» (ux-гейт 2026-08-12): hero-CTA и хедер ведут ИМЕННО сюда
           (#download), так что десктопный юзер приземляется здесь — дубль QR тут важнее, чем
           кажется. Компакт-вариант, на мобильных не рендерится. -->
      <QrGetCode placement="cta" class="cta__qr">
        <p class="cta__qr-hint">Или наведи камеру телефона на код</p>
      </QrGetCode>

      <p class="cta__micro">
        <template v-if="GOOGLE_PLAY_READY">Android — Google Play</template><template v-else>Android — APK ~60 МБ</template><template v-if="APP_STORE_READY"> · iPhone — App Store</template> · 18+.
        Устанавливая, ты соглашаешься с
        <button type="button" class="cta__legal" @click="open('privacy')">Политикой конфиденциальности</button>
        и
        <button type="button" class="cta__legal" @click="open('tos')">Пользовательским соглашением</button>.
      </p>
    </div>
  </section>
</template>

<style scoped>
.cta { padding-block: clamp(3.5rem, 9vw, 7rem); overflow: clip; }
.cta__inner { text-align: center; display: grid; justify-items: center; }
.cta__kicker {
  font-family: var(--font-body);
  font-weight: 600;
  font-size: var(--step--1);
  color: var(--primary);
  text-transform: uppercase;
  letter-spacing: 0.06em;
}
.cta__big {
  font-family: var(--font-display);
  font-weight: 800;
  text-transform: uppercase;
  font-size: clamp(2.6rem, 1rem + 8vw, 6.5rem);
  line-height: 0.95;
  letter-spacing: -0.035em;
  margin-top: 1.1rem;
}
.cta__lead {
  margin-top: 1.4rem;
  max-width: 46ch;
  color: var(--muted);
  font-size: var(--step-1);
  text-wrap: pretty;
}

.cta__actions {
  margin-top: 2rem;
  width: 100%;
  max-width: 34rem;
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 0.8rem;
}
/* flex: 1 1 auto + min-width → на широком равная пара, на узком стопка во всю ширину. */
.cta__btn { flex: 1 1 auto; min-width: 15rem; padding-inline: 1.5rem; }
.cta__btn--ios {
  background: transparent;
  color: var(--ink); /* ink на бумаге = AAA */
  box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--ink) 22%, transparent);
}
.cta__btn--ios:hover {
  background: color-mix(in srgb, var(--ink) 5%, transparent);
  box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--ink) 42%, transparent);
}
.cta__apple { flex: none; margin-top: -0.12em; /* оптическая посадка яблока по базовой линии */ }
/* QS-L25: no APK/store configured → disabled «soon» state, never an inert '#' link. */
.cta__btn--soon { opacity: 0.55; pointer-events: none; }
/* Тихий люк под кнопками: подсказка уровня микрокопии, не третья кнопка. */
.cta__alt { margin-top: 0.9rem; font-size: var(--step--1); color: var(--muted); }
.cta__alt a {
  color: var(--primary-deep); /* на бумаге 5.73:1 */
  font-weight: 600;
  text-underline-offset: 3px;
}

.cta__qr { margin-top: 1.6rem; }
.cta__qr-hint { font-size: var(--step--1); color: var(--muted); }

.cta__micro { margin-top: 1rem; font-size: var(--step--1); color: var(--muted); max-width: 46ch; line-height: 1.5; }
.cta__micro a { color: var(--primary-deep); }
.cta__legal {
  appearance: none;
  border: 0;
  background: none;
  padding: 0;
  font: inherit;
  color: var(--primary-deep);
  font-weight: 600;
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, var(--primary-deep) 35%, transparent);
  text-underline-offset: 3px;
  cursor: pointer;
  transition: text-decoration-color var(--dur-1) var(--ease-out);
}
.cta__legal:hover { text-decoration-color: var(--primary-deep); }
</style>
