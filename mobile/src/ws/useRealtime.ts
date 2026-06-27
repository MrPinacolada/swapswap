import { useEffect } from 'react';

import { useAuth } from '../store/auth';
import { useChatBridge } from '../store/chat';
import { useDeals } from '../store/deals';
import { useFavoritesSignal } from '../store/favorites';
import { usePoints } from '../store/points';
import { useToast } from '../store/toast';
import type { ChatMessage, TrustProfile } from '../types/deal';

import { connectWs, disconnectWs, onWsMessage } from './socket';

/** Connect the WS while signed in and route server events into the stores.
 * Mounted once inside the tabs (which only render when signed in). */
export function useRealtime(): void {
  const token = useAuth((s) => s.accessToken);
  const onRequested = useDeals((s) => s.onRequested);
  const bumpFavorites = useFavoritesSignal((s) => s.bump);
  const pushMessage = useChatBridge((s) => s.pushMessage);
  const pushStatus = useChatBridge((s) => s.pushStatus);
  const pushReminder = useChatBridge((s) => s.pushReminder);
  const showToast = useToast((s) => s.show);
  const refreshPoints = usePoints((s) => s.refresh);

  useEffect(() => {
    if (!token) return;
    connectWs(token);
    const off = onWsMessage((msg) => {
      const dealId = Number(msg.deal_id);
      switch (msg.type) {
        case 'deal:requested':
          // someone tapped «Хочу забрать» on my item → surface the accept-card (D-18)
          onRequested({
            deal_id: dealId,
            item_id: Number(msg.item_id),
            item_title: String(msg.item_title ?? ''),
            requester: msg.requester as TrustProfile,
          });
          break;
        case 'item:available':
          // a deal I wasn't part of fell through → the item is back; refresh my favorites
          bumpFavorites();
          showToast('Вещь снова доступна — успей забрать.');
          break;
        case 'deal:accepted':
          showToast('Тебя выбрали! Договоритесь о встрече.');
          break;
        case 'deal:declined':
          showToast('Эту вещь пока не отдают. Загляни в ленту за другими.');
          break;
        case 'deal:giver_confirmed':
          // Маша подтвердила «Я отдала» → arm the receiver's «Я забрала»
          pushStatus(dealId, 'GIVER_CONFIRMED');
          break;
        case 'deal:completed':
          pushStatus(dealId, 'COMPLETED');
          void refreshPoints();
          showToast('Сделка завершена.');
          break;
        case 'deal:disputed':
          pushStatus(dealId, 'DISPUTED');
          showToast('Открыт спор по сделке. С ним разберётся модератор.');
          break;
        case 'deal:cancelled':
          // T4a/T4b/T5/cascade → the deal ended; reflect it + refresh held points
          pushStatus(dealId, 'CANCELLED');
          void refreshPoints();
          break;
        case 'deal:reminder':
          // T+4/24/48/71ч nudge to confirm receipt (D-26)
          pushReminder(dealId, String(msg.text ?? ''));
          break;
        case 'deal:message':
          pushMessage(dealId, msg.message as ChatMessage);
          break;
        default:
          break;
      }
    });
    return () => {
      off();
      disconnectWs();
    };
  }, [
    token,
    onRequested,
    bumpFavorites,
    pushMessage,
    pushStatus,
    pushReminder,
    showToast,
    refreshPoints,
  ]);
}
