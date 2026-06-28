import { create } from 'zustand';

import { getLegalDocuments } from '../api/legal';

/** Fallback when the legal API is unreachable at the consent gate. The backend rejects a
 * stale value with `consent_version_mismatch`; we prefer the live version (see `loadVersion`). */
const FALLBACK_VERSION = '1.0'; // TODO: drop once the legal API is reliably reachable pre-login.

/** The five consent flags the user toggled on the gate, submitted to POST /users/me/consent
 * after login (B-08). `age18` / `tos` are required-to-proceed; `geo_pd` / `trans_border` are
 * optional (D-28); `phone_pd` stays visible for transparency but is audit-only (phone = contract
 * basis ст.6 ч.1 п.5). ALL five start unchecked — ст.9 152-ФЗ requires an explicit affirmative
 * action for every consent purpose; the «по желанию» tag marks the two optional ones, and the
 * CTA gates only on age18 + tos. */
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
}

/** All five docs share one version in the alpha; take it from the first document. */
function pickVersion(docs: { version: string }[]): string {
  return docs[0]?.version ?? FALLBACK_VERSION;
}

export const useConsent = create<ConsentState>((set) => ({
  flags: initialConsent,
  version: FALLBACK_VERSION,
  setFlag: (key, value) => set((s) => ({ flags: { ...s.flags, [key]: value } })),
  loadVersion: async () => {
    try {
      const docs = await getLegalDocuments();
      set({ version: pickVersion(docs) });
    } catch {
      // keep FALLBACK_VERSION; the server validates the version on verify() regardless
    }
  },
}));
