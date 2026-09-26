/**
 * Касса глазами приложения — `client:paywall` (D-160, owner 2026-09-26, амендмент D-60).
 *
 * Раздел CRM «Платные функции» видит по серверу всё, кроме того, что знает только клиент: что
 * человек упёрся в ноль и увидел экран «Примерки закончились» (на Android — касса с пакетами,
 * на iOS — без неё), какой пакет тронул и закрыл ли шторку, так и не нажав «Оплатить». Само
 * нажатие «Оплатить» пишет сервер (`tryon_purchase_initiated`) — здесь оно не дублируется.
 *
 * Правила, ради которых это отдельный модуль, а не три `track` по шторкам:
 *  - «показан» — один раз на открытие шторки: баланс проверяется и на входе, и после последней
 *    примерки, и в ответе сервера, и без этого одна встреча со стеной считалась бы дважды;
 *  - `cassa` — были ли на экране пакеты: при выключенной кассе (BILLING_ENABLED) Android видит
 *    «Новые примерки появятся позже», и назвать это «кассой» значит соврать в отчёте;
 *  - «закрыли, не оплатив» — только если касса с пакетами была и «Оплатить» не нажимали.
 *
 * ПД не несёт: ни баланса, ни id вещи. Платформу сервер берёт из батча.
 */
import { track } from './telemetry';

export type PaywallWallet = 'tryon' | 'look';
/** open_zero — открыла шторку, а баланс ноль; after_last — потратила последнюю;
 *  api_402 — сервер ответил «примерок нет». */
export type PaywallTrigger = 'open_zero' | 'after_last' | 'api_402';

type Send = (type: string, props: Record<string, string | number | boolean>) => void;

export interface PaywallSession {
  /** Новое открытие шторки. */
  reset(): void;
  shown(trigger: PaywallTrigger, cassa: boolean): void;
  packSelected(pack: string): void;
  /** Нажали «Оплатить» — закрытие после этого не «ушла без оплаты». */
  payTapped(): void;
  closed(): void;
}

export function paywallSession(wallet: PaywallWallet, send: Send = track): PaywallSession {
  let shown = false;
  let cassa = false;
  let paid = false;
  const emit = (props: Record<string, string | number | boolean>) =>
    send('client:paywall', { wallet, ...props });
  return {
    reset() {
      shown = false;
      cassa = false;
      paid = false;
    },
    shown(trigger, withCassa) {
      if (shown) return;
      shown = true;
      cassa = withCassa;
      emit({ event: 'shown', trigger, cassa: withCassa });
    },
    packSelected(pack) {
      if (!cassa) return;
      emit({ event: 'pack_selected', pack });
    },
    payTapped() {
      paid = true;
    },
    closed() {
      if (!shown || !cassa || paid) return;
      emit({ event: 'closed' });
      shown = false; // повторный onDismiss того же открытия не считается второй раз
    },
  };
}
