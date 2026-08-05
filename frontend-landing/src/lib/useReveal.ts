import { onBeforeUnmount, onMounted } from 'vue'

/**
 * Вход секций по скроллу для `.reveal`.
 *
 * Жил внутри HomePage, вынесен, когда появилась вторая страница с секциями (/zaberem). Это не
 * косметика: базовый стиль `.reveal` в base.css прячет элемент (`opacity: 0`) и рассчитывает,
 * что кто-то навесит `.is-in`. Страница без этого наблюдателя ушла бы в прод пустой — ровно тот
 * класс багов, из-за которого reveal-анимации требуют видимого дефолта.
 *
 * `prefers-reduced-motion` и отсутствие IntersectionObserver обрабатываются здесь же: элементы
 * получают `.is-in` сразу, без наблюдения.
 */
export function useReveal(): void {
  let io: IntersectionObserver | null = null

  onMounted(() => {
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const els = Array.from(document.querySelectorAll<HTMLElement>('.reveal'))
    if (reduce || !('IntersectionObserver' in window)) {
      els.forEach((el) => el.classList.add('is-in'))
      return
    }
    io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.isIntersecting) {
            const el = e.target as HTMLElement
            // Соседи в одном контейнере въезжают лесенкой; потолок в 240мс держит хвост
            // длинного списка от того, чтобы доезжать через полсекунды после первого.
            el.style.transitionDelay = `${Math.min(Number(el.dataset.i ?? 0) * 60, 240)}ms`
            el.classList.add('is-in')
            io?.unobserve(el)
          }
        }
      },
      { rootMargin: '0px 0px -10% 0px', threshold: 0.08 },
    )
    els.forEach((el) => {
      const sibs = Array.from(el.parentElement?.querySelectorAll(':scope > .reveal') ?? [])
      el.dataset.i = String(sibs.indexOf(el))
      io!.observe(el)
    })
  })

  onBeforeUnmount(() => io?.disconnect())
}
