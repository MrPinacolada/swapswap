import { create } from 'zustand';

import { api } from '../api/client';
import type { Features } from '../types/features';

/**
 * Доступ на 30 дней (SWAP 2.0, волна 6, `24-wave6-spec.md` 2.2, 2.5): блок `features` целиком.
 * Его читают «Сегодня» (плашка конца срока, «доступ закончился»), профиль (строка «Доступ») и
 * экраны доступа (закрыться, когда тариф сменился). Денег и цен здесь нет — годится и для iOS.
 *
 * `awaitingSince` — она ушла платить (браузер ЮKassa на Android, Telegram на iOS): при возврате
 * приложения экран коротко опрашивает сервер, а сокет `access:granted` закрывает ожидание сразу.
 */
interface AccessState {
  features: Features | null;
  awaitingSince: number | null;
  refresh: () => Promise<Features | null>;
  awaitPayment: () => void;
  clearAwait: () => void;
}

export const useAccess = create<AccessState>((set) => ({
  features: null,
  awaitingSince: null,
  refresh: async () => {
    try {
      const features = await api<Features>('/me/entitlements');
      set({ features });
      return features;
    } catch {
      return null; // сеть — оставляем прошлое: «ещё не знаем» лучше, чем соврать
    }
  },
  awaitPayment: () => set({ awaitingSince: Date.now() }),
  clearAwait: () => set({ awaitingSince: null }),
}));

/** Отпечаток доступа: сменился — оплата дошла (тариф, срок, оплаченный вперёд или пакет). */
export function accessStamp(f: Features | null): string {
  if (!f) return '';
  return [f.plan, f.period_end ?? '', f.next_plan ?? '', f.next_period_end ?? '', f.tryon_wallet].join('|');
}
