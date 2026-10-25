<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import SwapMark from './SwapMark.vue'
import ArtImage from './ArtImage.vue'
import { animateMark, useSectionMotion } from '../../lib/zineMotion'
import { useLegalModal } from '../../lib/useLegalModal'
import { isMobileLike } from '../../lib/device'
import { APK_READY, APK_URL } from '../../lib/apk'
import { reachDownloadGoal, reachInstallView } from '../../lib/analytics'
import { APP_STORE_READY, appStoreUrl, GOOGLE_PLAY_READY, playUrl } from '../../lib/stores'
import qrCta from '../../assets/qr-get-cta.svg?raw'

/**
 * Финальный экран главной, #download (концепт 2026-09-26): ночная сцена, кнопки сторов, QR.
 *
 * #download — адрес, на который ведут /get, /open, реферальная страница и «Скачать» в шапке на
 * десктопе. Поэтому здесь же то, что жило в финальной CTA прежней главной и без чего эти входы
 * становятся тупиком:
 *  - нет ссылки на стор → честное «Скоро в …», а не мёртвая ссылка (QS-L25); пока Google Play не
 *    прописан, главной кнопкой Android остаётся прямой APK;
 *  - тихая строка «Android без Google Play» с прямым APK: /get роняет сюда телефоны без
 *    Google-сервисов;
 *  - цель `install_view` (Директ учится на ней второй целью): секция поднялась выше 3/4 экрана и
 *    простояла секунду — как в InstallSection прежней главной.
 * QR только на десктопе: сканировать собственный экран телефону нечем.
 */
const { open } = useLegalModal()
const playHref = playUrl('cta')
const appStoreHref = appStoreUrl('cta')
const showQr = !isMobileLike()

const root = ref<HTMLElement | null>(null)
const markCmp = ref<InstanceType<typeof SwapMark> | null>(null)

useSectionMotion(root, () => {
  const mark = markCmp.value?.$el as HTMLElement | undefined
  return mark ? animateMark(mark) : []
})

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
  <section id="download" ref="root" class="cta">
    <ArtImage name="cta-night" alt="Героиня SWAP ночью у окна с телефоном" position="78% 50%" class="cta__img" />
    <div class="cta__shade" aria-hidden="true"></div>
    <div class="cta__edge" aria-hidden="true"></div>
    <div class="cta__inner">
      <div class="cta__copy">
        <SwapMark ref="markCmp" class="cta__mark" />
        <h2 class="cta__title">Оставь в шкафу только <span>любимое</span></h2>

        <div class="cta__actions">
          <a
            v-if="GOOGLE_PLAY_READY"
            :href="playHref"
            class="cta__btn"
            rel="noopener"
            @click="reachDownloadGoal('download_google_play', $event)"
          >Скачать в Google Play</a>
          <a
            v-else-if="APK_READY"
            :href="APK_URL"
            class="cta__btn"
            @click="reachDownloadGoal('download_apk')"
          >Скачать для Android</a>
          <span v-else class="cta__btn is-soon" aria-disabled="true">Скоро в Google Play</span>

          <a
            v-if="APP_STORE_READY"
            :href="appStoreHref"
            class="cta__btn"
            rel="noopener"
            @click="reachDownloadGoal('download_app_store', $event)"
          >Скачать в App Store</a>
          <span v-else class="cta__btn is-soon" aria-disabled="true">Скоро в App Store</span>
        </div>

        <p v-if="GOOGLE_PLAY_READY && APK_READY" class="cta__alt">
          Android без Google Play -
          <a :href="APK_URL" @click="reachDownloadGoal('download_apk')">скачай APK напрямую</a>
        </p>

        <div v-if="showQr" class="cta__qr">
          <!-- eslint-disable-next-line vue/no-v-html — статичный SVG из src/assets, модули под currentColor -->
          <div class="cta__qr-plate" role="img" aria-label="QR-код: открой камеру телефона, чтобы скачать приложение" v-html="qrCta" />
          <p class="cta__qr-hint">Наведи камеру телефона на код</p>
        </div>

        <p class="cta__micro">
          Бесплатно, есть платные функции · Android и iPhone · 18+. Устанавливая, ты соглашаешься с
          <button type="button" class="cta__legal" @click="open('privacy')">Политикой конфиденциальности</button>
          и
          <button type="button" class="cta__legal" @click="open('tos')">Пользовательским соглашением</button>.
        </p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.cta { scroll-margin-top: 92px; position: relative; background: var(--night); color: var(--on-deep); overflow: hidden; }
.cta__img { position: absolute; inset: 0; }
/* Слева тень под текст, справа героиня открыта (макет). */
.cta__shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(90deg, rgba(18, 13, 18, 0.88) 0%, rgba(18, 13, 18, 0.55) 42%, rgba(18, 13, 18, 0) 68%);
}
.cta__edge {
  position: absolute;
  top: -1px;
  left: 0;
  right: 0;
  height: 26px;
  background: var(--bg);
  z-index: 3;
  clip-path: polygon(
    0 0, 100% 0, 100% 40%, 96% 70%, 91% 35%, 86% 75%, 81% 40%, 76% 80%, 71% 35%, 66% 70%, 61% 30%,
    56% 75%, 51% 40%, 46% 85%, 41% 35%, 36% 70%, 31% 40%, 26% 80%, 21% 30%, 16% 70%, 11% 45%,
    6% 80%, 0 40%
  );
}
.cta__inner {
  position: relative;
  z-index: 2;
  max-width: 1320px;
  margin: 0 auto;
  min-height: clamp(600px, 56vw, 860px);
  display: flex;
  align-items: center;
  padding: clamp(88px, 10vw, 128px) var(--gutter);
}
.cta__copy { max-width: 560px; min-width: 0; }
.cta__mark { font-size: clamp(52px, 7vw, 112px); color: var(--on-deep); --mark-b: var(--accent); }
.cta__title {
  margin-top: 36px;
  color: var(--on-deep);
  font-size: clamp(30px, 3.4vw, 46px);
  line-height: 1.08;
  letter-spacing: -0.015em;
  max-width: 16ch;
}
.cta__title span { color: var(--accent); }
.cta__actions { margin-top: 30px; display: flex; flex-wrap: wrap; gap: 12px; }
.cta__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 56px;
  padding: 0 28px;
  border-radius: var(--r-btn);
  background: var(--on-deep);
  color: var(--ink);
  text-decoration: none;
  font-weight: 600;
  font-size: 17px;
  transition: background var(--dur-1) var(--ease-out), transform var(--dur-1) var(--ease-out);
}
a.cta__btn:hover { background: #fff; color: var(--ink); transform: translateY(-2px); }
.cta__btn.is-soon { opacity: 0.55; pointer-events: none; }
.cta__alt { margin-top: 14px; font-size: 14px; color: var(--on-deep-muted); }
.cta__alt a { color: var(--on-deep); font-weight: 600; }
.cta__qr { margin-top: 32px; display: flex; align-items: center; gap: 18px; }
/* QR не читался с телефона (owner 2026-09-26): 92 px на 41 модуль = 2,2 px на модуль, да ещё
   поворот −3° размазывал модули между пикселями. Теперь код 140 px (≈3,4 px на модуль), плашка
   ровная, края модулей чёткие; комиксовость — жёсткой тенью, как у панелей, а не наклоном.
   Тихая зона: 2 модуля внутри SVG + 12 px поля плашки ≈ 5,5 модуля при норме 4. */
.cta__qr-plate {
  flex: none;
  width: 164px;
  background: var(--surface);
  color: var(--ink);
  padding: 12px;
  border-radius: 12px;
  box-shadow: 6px 6px 0 var(--accent);
  line-height: 0;
}
.cta__qr-plate :deep(svg) { display: block; width: 100%; height: auto; shape-rendering: crispEdges; }
.cta__qr-hint { font-family: var(--font-hand); font-size: 22px; line-height: 1.25; color: var(--on-deep-accent); max-width: 14ch; }
.cta__micro { margin-top: 30px; font-size: 14px; line-height: 1.5; color: var(--on-deep-muted); max-width: 46ch; }
.cta__legal {
  appearance: none;
  border: 0;
  background: none;
  padding: 0;
  font: inherit;
  color: var(--on-deep);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}
/* На телефоне текст стоит поверх героини целиком, и горизонтальная тень макета оставляла правую
   половину строк на светлых окнах. Тень переворачивается в вертикальную и плотнеет к кнопкам. */
@media (max-width: 700px) {
  .cta__shade {
    background: linear-gradient(180deg, rgba(18, 13, 18, 0.62) 0%, rgba(18, 13, 18, 0.78) 45%, rgba(18, 13, 18, 0.9) 100%);
  }
}
</style>
