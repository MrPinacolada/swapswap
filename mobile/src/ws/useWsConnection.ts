import { useEffect } from 'react';

import { ensureFreshAccess, useAuth } from '../store/auth';
import { connectWs, disconnectWs } from './socket';

/**
 * Сокет на всю залогиненную ветку корня (SWAP 2.0, `08-wave1-spec.md` §2.4): вход ждёт
 * `look:tryon_*` раньше, чем появляются вкладки. Разбор событий сделок остаётся в `useRealtime`
 * вкладок с `connect: false`.
 */
export function useWsConnection(enabled: boolean): void {
  const token = useAuth((s) => s.accessToken);
  const live = enabled && token != null;
  useEffect(() => {
    if (!live) return;
    connectWs({
      current: () => useAuth.getState().accessToken,
      ensureFresh: ensureFreshAccess,
    });
    return () => disconnectWs();
  }, [live]);
}
