import { create } from 'zustand';

import { getLegalDocuments } from '../api/legal';

/** Fallback when the legal API is unreachable at the consent gate. The backend rejects a
 * stale value with `consent_version_mismatch`; we prefer the live version (see `loadVersion`). */
const FALLBACK_VERSION = '1.0'; // TODO: drop once the legal API is reliably reachable pre-login.

/** The five consent flags the user toggled on the gate, submitted to POST /users/me/consent
 * after login (B-08). `age18` is required-to-proceed; `geo_pd` / `trans_border` are optional
 * (D-28); `phone_pd` stays visible for transparency but is audit-only (phone = contract basis
 * ст.6 ч.1 п.5). `tos` больше не галка — условия принимаются на экране входа, и гейт шлёт
 * `tos: true` константой (см. ConsentScreen.submit); поле осталось в форме запроса, потому что
 * бэк по-прежнему требует его в теле. Остальные стартуют невыбранными — ст.9 152-ФЗ требует
 * явного действия под каждую цель; «по желанию» помечает две необязательные. */
export interface ConsentFlags {
  phone_pd: boolean;
  geo_pd: boolean;
  trans_border: boolean;
  age18: boolean;
  tos: boolean;
}

export const initialConsent: ConsentFlags = {
  phone_pd: false,
  geo_pd: false,
  trans_border: false,
  age18: false,
  tos: false,
};

interface ConsentState {
  flags: ConsentFlags;
  /** Current legal version, resolved from the legal API (falls back to FALLBACK_VERSION). */
  version: string;
  setFlag: (key: keyof ConsentFlags, value: boolean) => void;
  /** Pull the live legal version; called from the consent screen mount handler, not an effect body. */
  loadVersion: () => Promise<void>;
  /** Забыть проставленные галки. Дёргает auth-стор на выходе из сессии: стор живёт в памяти
   * приложения, а не в аккаунте, и без сброса СЛЕДУЮЩИЙ человек на этом устройстве открывал бы
   * гейт с уже отмеченными целями — то есть «согласие» за него поставил бы предыдущий владелец
   * телефона. Ст.9 152-ФЗ требует утвердительного действия под каждую цель от того, чьи это
   * данные (owner поймал на симуляторе 2026-08-06). */
  reset: () => void;
}

/** All five docs share one version in the alpha; take it from the first document. */
function pickVersion(docs: { version: string }[]): string {
  return docs[0]?.version ?? FALLBACK_VERSION;
}

export const useConsent = create<ConsentState>((set) => ({
  flags: initialConsent,
  version: FALLBACK_VERSION,
  setFlag: (key, value) => set((s) => ({ flags: { ...s.flags, [key]: value } })),
  reset: () => set({ flags: initialConsent }),
  loadVersion: async () => {
    try {
      const docs = await getLegalDocuments();
      set({ version: pickVersion(docs) });
    } catch {
      // keep FALLBACK_VERSION; the server validates the version on verify() regardless
    }
  },
}));
