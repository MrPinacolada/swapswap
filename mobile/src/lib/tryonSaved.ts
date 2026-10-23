/**
 * Примерка одной вещи фоном (волна 3, `14-wave3-spec.md` шаг 5): общий клиент для 13е в ленте и
 * «Примерить на себе» в карте знака.
 *
 * - Запуск с ключом идемпотентности: повтор того же нажатия (сеть моргнула) ничего не списывает.
 * - Ход — по сокету (`look:tryon_*` с этим `look_id`), опрос — страховка (`poll_after_ms`, только
 *   на переднем плане, не дольше 5 минут).
 * - 402 `no_credits`: экрана покупки 2.0 нет до волны 6. На Android — тост «Купить», который
 *   открывает кассу 1.x (пакет по умолчанию, как в шторке примерки); на iOS кассы нет (3.1.1) —
 *   тост и сообщение от бота.
 */
import { AppState } from 'react-native';

import { ApiClientError } from '../api/client';
import { getTryonSaved, startTryonSaved } from '../api/style';
import { useAccess } from '../store/access';
import { useToast } from '../store/toast';
import type { TryonSaved, TryonSavedState, TryonSurface } from '../types/style';
import { onWsMessage } from '../ws/socket';
import { ACCESS_COPY, fetchBillingConfig, nudgeBot, paymentsAvailable, startPurchase } from './payments';
import { track } from './telemetry';

const WATCH_MS = 5 * 60_000;

export function isDone(state: TryonSavedState): boolean {
  return state !== 'queued' && state !== 'rendering';
}

/** id запуска — не секрет: Math.random достаточно (тот же приём, что у телеметрии). */
export function newReqId(): string {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

export type StartOutcome =
  | { kind: 'started'; run: TryonSaved }
  | { kind: 'busy'; lookId: number | null }
  | { kind: 'no_credits' }
  | { kind: 'error'; message: string; code: string | null };

/** Запуск. Ошибки — исходом, а не исключением: экрану нужен вид, а не стек. */
export async function startSaved(
  target: { product_id: number } | { wardrobe_item_id: number },
  surface: TryonSurface,
  reqId: string = newReqId(),
): Promise<StartOutcome> {
  try {
    const run = await startTryonSaved({ req_id: reqId, target, surface });
    if (run.funding) track('client:tryon_bg_start', { surface, funding: run.funding });
    return { kind: 'started', run };
  } catch (e) {
    if (e instanceof ApiClientError) {
      if (e.code === 'tryon_in_progress') {
        const id = Number((e.details as { look_id?: unknown } | undefined)?.look_id);
        return { kind: 'busy', lookId: Number.isFinite(id) ? id : null };
      }
      if (e.code === 'tryon_no_credits' || e.code === 'no_credits') return { kind: 'no_credits' };
      return { kind: 'error', message: e.message || 'Не получилось примерить.', code: e.code };
    }
    return { kind: 'error', message: 'Не получилось примерить.', code: null };
  }
}

/** Примерки кончились: касса 1.x на Android, бот на iOS. Волна 6 (C1): если доступ продаётся —
 *  тост с действием на экран доступа (`openAccess`): на Android «Pro и пакеты», на iOS «Telegram-бот». */
export async function showNoCredits(openAccess?: () => void): Promise<void> {
  const toast = useToast.getState();
  if (openAccess && useAccess.getState().features?.access_on) {
    toast.show(`Примерки кончились. ${ACCESS_COPY.tryonOut} ›`, {
      variant: 'action',
      durationMs: 6000,
      onPress: openAccess,
    });
    return;
  }
  if (!paymentsAvailable) {
    void nudgeBot('tryon');
    toast.show('Примерки кончились. Подробности пришлём в Telegram.');
    return;
  }
  const cfg = await fetchBillingConfig();
  const packs = cfg?.enabled ? cfg.products.filter((p) => p.wallet === 'tryon') : [];
  const pack = packs[1] ?? packs[0];
  if (!pack) {
    toast.show('Примерки кончились.');
    return;
  }
  toast.show('Примерки кончились. Купить ещё ›', {
    variant: 'action',
    durationMs: 6000,
    onPress: () => {
      startPurchase(pack.key).catch(() =>
        useToast.getState().show('Не получилось открыть оплату.'),
      );
    },
  });
}

/** Следить за запуском до конечного состояния. Возвращает «отписаться». */
export function watchSaved(
  first: TryonSaved,
  onUpdate: (run: TryonSaved) => void,
): () => void {
  if (isDone(first.state)) return () => undefined;
  const lookId = first.look_id;
  const started = Date.now();
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const refresh = () => {
    getTryonSaved(lookId)
      .then((run) => {
        if (stopped) return;
        onUpdate(run);
        if (isDone(run.state)) stop();
      })
      .catch((e: unknown) => {
        // Записи больше нет (стёрли вместе с фото или аккаунтом) — это «не вышло», а не вечное
        // «Примеряю» (гейт tester 21.10, L-11).
        if (stopped || !(e instanceof ApiClientError) || e.status !== 404) return;
        onUpdate({ ...first, state: 'failed', result_url: null });
        stop();
      });
  };
  const arm = () => {
    if (timer) clearTimeout(timer);
    if (stopped || Date.now() - started > WATCH_MS) return;
    timer = setTimeout(() => {
      if (AppState.currentState === 'active') refresh();
      arm();
    }, first.poll_after_ms);
  };
  const offWs = onWsMessage((msg) => {
    if (typeof msg.type === 'string' && msg.type.startsWith('look:tryon_') && Number(msg.look_id) === lookId) {
      refresh();
    }
  });
  const sub = AppState.addEventListener('change', (s) => {
    if (s === 'active') refresh();
  });
  function stop() {
    stopped = true;
    if (timer) clearTimeout(timer);
    offWs();
    sub.remove();
  }
  arm();
  return stop;
}
