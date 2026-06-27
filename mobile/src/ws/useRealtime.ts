import { useEffect } from 'react';

import { useAuth } from '../store/auth';
import { useDeals } from '../store/deals';
import { useFavoritesSignal } from '../store/favorites';
import { useToast } from '../store/toast';
import type { TrustProfile } from '../types/deal';
import { connectWs, disconnectWs, onWsMessage } from './socket';

/** Connect the WS while signed in and route server events into the stores.
 * Mounted once inside the tabs (which only render when signed in). */
export function useRealtime(): void {
  const token = useAuth((s) => s.accessToken);
  const onRequested = useDeals((s) => s.onRequested);
  const bumpFavorites = useFavoritesSignal((s) => s.bump);
  const showToast = useToast((s) => s.show);

  useEffect(() => {
    if (!token) return;
    connectWs(token);
    const off = onWsMessage((msg) => {
      switch (msg.type) {
        case 'deal:requested':
          // someone tapped «Хочу забрать» on my item → surface the accept-card (D-18)
          onRequested({
            deal_id: Number(msg.deal_id),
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
        default:
          break;
      }
    });
    return () => {
      off();
      disconnectWs();
    };
  }, [token, onRequested, bumpFavorites, showToast]);
}
