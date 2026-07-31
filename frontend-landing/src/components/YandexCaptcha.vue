<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

/**
 * Яндекс SmartCaptcha на форме заявки. Порт обкатанной интеграции из соседнего проекта
 * владельца (koych-me), минус Google-фолбэк: у SWAP аудитория только РФ.
 *
 * Скрипт грузится ЛЕНИВО, при монтировании этого компонента — то есть когда открыли модалку,
 * а не на каждой странице лендинга: сторонний скрипт не должен висеть на главной у всех.
 *
 * Загрузка гоняется наперегонки с собственным таймаутом. Причина не теоретическая: когда домен
 * Яндекса недоступен, браузерный onerror срабатывает только после полного TCP-таймаута (~20 с),
 * и всё это время форма стоит без капчи и без объяснений. Не успели — говорим наружу `error`,
 * форма показывает заглушку и отправляется без токена (сервер про это знает и режет квоту).
 */
interface SmartCaptchaWidget {
  render(
    container: HTMLElement,
    params: { sitekey: string; hl?: string; callback?: (token: string) => void },
  ): number
  subscribe?(id: number, event: string, cb: () => void): void
  destroy?(id: number): void
  reset?(id: number): void
}
declare global {
  interface Window {
    smartCaptcha?: SmartCaptchaWidget
  }
}

const props = withDefaults(defineProps<{ sitekey: string; timeoutMs?: number }>(), {
  timeoutMs: 4000,
})
const emit = defineEmits<{ error: []; ready: [] }>()
const token = defineModel<string>({ default: '' })

const container = ref<HTMLElement | null>(null)
let widgetId: number | undefined

const SCRIPT_SRC = 'https://smartcaptcha.yandexcloud.net/captcha.js'

function loadScript(): Promise<void> {
  if (window.smartCaptcha) return Promise.resolve()
  return new Promise<void>((resolve, reject) => {
    let settled = false
    const timer = setTimeout(() => {
      if (settled) return
      settled = true
      reject(new Error('captcha.js load timeout'))
    }, props.timeoutMs)
    const ok = (): void => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      resolve()
    }
    const fail = (): void => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      reject(new Error('captcha.js load failed'))
    }
    // Дедуп: модалку могли открыть и закрыть несколько раз — второй <script> не нужен.
    const existing = document.querySelector<HTMLScriptElement>(`script[src="${SCRIPT_SRC}"]`)
    if (existing) {
      if (window.smartCaptcha) return ok()
      existing.addEventListener('load', ok, { once: true })
      existing.addEventListener('error', fail, { once: true })
      return
    }
    const s = document.createElement('script')
    s.src = SCRIPT_SRC
    s.defer = true
    s.onload = ok
    s.onerror = fail
    document.head.appendChild(s)
  })
}

async function mountWidget() {
  try {
    await loadScript()
  } catch {
    emit('error')
    return
  }
  const sc = window.smartCaptcha
  if (!sc || !container.value) {
    emit('error')
    return
  }
  widgetId = sc.render(container.value, {
    sitekey: props.sitekey,
    hl: 'ru',
    callback: (t: string) => {
      token.value = t
    },
  })
  // Токен одноразовый и живёт ~5 минут: по истечении сбрасываем, иначе форма отправит протухший.
  sc.subscribe?.(widgetId, 'token-expired', () => {
    token.value = ''
  })
  emit('ready')
}

onMounted(() => {
  void mountWidget()
})

onBeforeUnmount(() => {
  if (window.smartCaptcha && widgetId !== undefined) {
    window.smartCaptcha.destroy?.(widgetId)
  }
})

/** Сброс после отказа сервера — токен одноразовый, второй раз тот же не примут. */
defineExpose({
  reset() {
    token.value = ''
    if (window.smartCaptcha && widgetId !== undefined) window.smartCaptcha.reset?.(widgetId)
  },
})
</script>

<template>
  <div ref="container" class="captcha" />
</template>

<style scoped>
/* Высота держится заранее: виджет приезжает асинхронно и без неё сдвигает кнопку под пальцем. */
.captcha {
  min-height: 102px;
}
</style>
