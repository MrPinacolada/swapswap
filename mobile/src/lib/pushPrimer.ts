/**
 * Единственная дверь к праймеру уведомлений для экранов (D-129).
 *
 * Зачем прослойка вместо прямого `usePushPrimer.getState().consider(...)`: решение зависит от
 * ТЕКУЩЕГО разрешения ОС, а оно читается асинхронно. Без этой функции каждый вызывающий экран
 * заводил бы свой `await getPushPermission()` — и первый же забывший получил бы шторку, которая
 * обещает спросить у того, кто уже разрешил (или у того, кому ОС больше никогда не покажет
 * диалог).
 *
 * Согласия среди условий больше нет (D-129, владелец 31.08): оно одно на все трансграничные цели
 * и берётся на экране согласий при регистрации.
 *
 * Полностью best-effort: ни один вызывающий не ждёт результата и ни один не показывает ошибку.
 */
import { getPushPermission } from './registerForPush';
import { pushNativeAvailable } from './pushNative';
import { usePushPrimer, type PrimerTrigger } from '../store/push';
import { useShopPushAsk } from '../store/shopPushAsk';
import type { ShopProductCard } from '../types/shop';

/**
 * Разрешение ОС. `null` — спрашивать не у кого: нативной части нет.
 */
async function readPushState(): Promise<{
  permission: Awaited<ReturnType<typeof getPushPermission>>;
} | null> {
  // Нативной части нет — системный диалог показать НЕЧЕМ, и спрашивать не о чем. Без этой
  // проверки шторка выходила на сборке 0.1.0 (где модуля нет), тап «Разрешить» не поднимал
  // никакого диалога, а исход писался как «отказано в системе» — терминально. Человек, ничего не
  // отказывавший, лишался пушей навсегда, включая момент, когда обновится на рабочую сборку.
  // Это D-10a во второй раз: там праймер тоже обещал то, чего сборка не умела.
  if (!pushNativeAvailable) return null;
  return { permission: await getPushPermission() };
}

export async function askPushPrimer(trigger: PrimerTrigger): Promise<boolean> {
  try {
    const state = await readPushState();
    if (!state) return false;
    return usePushPrimer.getState().consider(trigger, state);
  } catch {
    return false;
  }
}

/**
 * Сердечко в ленте Shop: считаем его (номер в сессии нужен и дуэли) и решаем, ложится ли в колоду
 * карточка-просьба
 * (`lib/shopPushAsk.ts`). Синхронно, на прочитанном заранее разрешении: карточка должна оказаться
 * в колоде в тот же кадр, что и смена верхней карточки, а не всплыть поверх неё (владелец 05.10).
 *
 * `index` — место просьбы в колоде, сколько товаров перед ней. Экран кладёт её за следующую
 * карточку: та уже выглядывает из стопки, и подменять её на глазах нельзя.
 */
export function noteShopHeart(
  product: ShopProductCard,
  index: number,
  allowed = true,
): { hearts: number; asked: boolean } {
  const ask = useShopPushAsk.getState();
  const now = Date.now();
  const hearts = ask.noteHeart(now);
  // Потолок вставок за сессию выбран — сердечко считаем, просьбу не ставим (шаг лестницы не
  // двигается: показа не было).
  if (!allowed) return { hearts, asked: false };
  return { hearts, asked: useShopPushAsk.getState().consider(product, hearts, index, now) };
}
