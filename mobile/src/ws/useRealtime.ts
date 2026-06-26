import { useEffect } from 'react';

import { useAuth } from '../store/auth';
import { useNotifications } from '../store/notifications';
import { connectWs, disconnectWs, onWsMessage } from './socket';

/** Connect the WS while signed in and route server events into the notifications store.
 * Mounted once inside the tabs (which only render when signed in). */
export function useRealtime(): void {
  const token = useAuth((s) => s.accessToken);
  const onInterest = useNotifications((s) => s.onInterest);

  useEffect(() => {
    if (!token) return;
    connectWs(token);
    const off = onWsMessage((msg) => {
      if (msg.type === 'interest:created') {
        onInterest(Number(msg.item_id), Number(msg.count));
      }
    });
    return () => {
      off();
      disconnectWs();
    };
  }, [token, onInterest]);
}
