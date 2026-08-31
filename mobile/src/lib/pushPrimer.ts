/**
 * Единственная дверь к праймеру уведомлений для экранов (D-129).
 *
 * Зачем прослойка вместо прямого `usePushPrimer.getState().consider(...)`: решение зависит от
 * ТЕКУЩЕГО разрешения ОС, а оно читается асинхронно. Без этой функции каждый вызывающий экран
 * заводил бы свой `await getPushPermission()` — и первый же забывший получил бы шторку, которая
 * обещает спросить у того, кто уже разрешил (или у того, кому ОС больше никогда не покажет диалог).
 *
 * Полностью best-effort: ни один вызывающий не ждёт результата и ни один не показывает ошибку.
 */
import { getPushPermission } from './registerForPush';
import { decidePrimer, usePushPrimer, type PrimerRole, type PrimerTrigger } from '../store/push';

export async function askPushPrimer(
  trigger: PrimerTrigger,
  role: PrimerRole,
  opts: { hasLiveDeal?: boolean } = {},
): Promise<boolean> {
  try {
    const permission = await getPushPermission();
    return usePushPrimer.getState().consider(trigger, role, {
      permission,
      now: Date.now(),
      hasLiveDeal: opts.hasLiveDeal,
    });
  } catch {
    return false;
  }
}

/**
 * Стоит ли вообще предлагать второй шанс — БЕЗ показа. Нужен там, где нудж не должен всплывать
 * сам, а обязан дождаться тапа человека (мягкая подсказка вместо шторки поверх экрана).
 */
export async function canOfferSecondChance(hasLiveDeal: boolean): Promise<boolean> {
  try {
    if (!hasLiveDeal) return false;
    const permission = await getPushPermission();
    if (permission !== 'undetermined') return false; // грант уже есть либо ОС больше не спросит
    const { record } = usePushPrimer.getState();
    if (!record) return false;
    return decidePrimer(record, 'second_chance', {
      permission,
      now: Date.now(),
      hasLiveDeal: true,
    });
  } catch {
    return false;
  }
}
