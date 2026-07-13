import { reactive } from 'vue'

import { ApiError } from '../api/client'

// Single transient toast, rendered once in App.vue.
export const toastState = reactive<{ message: string | null; err: boolean; key: number }>({
  message: null,
  err: false,
  key: 0,
})

let timer: ReturnType<typeof setTimeout> | undefined

function show(message: string, err = false): void {
  toastState.message = message
  toastState.err = err
  toastState.key += 1
  clearTimeout(timer)
  timer = setTimeout(() => (toastState.message = null), err ? 4200 : 2800)
}

export const toast = {
  ok: (m: string) => show(m, false),
  warn: (m: string) => show(m, true),
  err: (e: unknown) => show(e instanceof ApiError ? e.message : 'Что-то пошло не так.', true),
}
