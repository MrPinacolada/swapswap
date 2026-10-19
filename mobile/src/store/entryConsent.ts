import { Platform } from 'react-native';
import { create } from 'zustand';

import type { EntryConsentIn } from '../types/auth';

/**
 * SWAP 2.0, волна 1 (§1.1): две галки экрана номера. Живут между экраном номера и экраном кода:
 * сервер пишет их при успешном verify (`VerifyIn.consent`), той же транзакцией, что и
 * пользователя. Стор в памяти приложения, а не в аккаунте, поэтому сбрасывается на выходе из
 * сессии (`store/auth.ts`): иначе следующий человек на этом телефоне получил бы чужие галки.
 */
interface EntryConsentState {
  /** «Согласна на обработку персональных данных». */
  pd: boolean;
  /** «Принимаю условия и политику, мне есть 18». */
  terms: boolean;
  set: (key: 'pd' | 'terms', value: boolean) => void;
  reset: () => void;
}

export const useEntryConsent = create<EntryConsentState>((set) => ({
  pd: false,
  terms: false,
  set: (key, value) => set({ [key]: value } as Pick<EntryConsentState, 'pd' | 'terms'>),
  reset: () => set({ pd: false, terms: false }),
}));

export function entryPlatform(): EntryConsentIn['platform'] {
  return Platform.OS === 'android' ? 'android' : 'ios';
}

/** Тело `consent` для `/auth/verify`: только когда обе галки стоят, иначе ничего не шлём — сервер
 * тогда оставит гейт согласия после входа. Хэши документов считает сервер. */
export function entryConsentPayload(version: string): EntryConsentIn | undefined {
  const { pd, terms } = useEntryConsent.getState();
  if (!pd || !terms) return undefined;
  return { version, pd, terms, platform: entryPlatform() };
}
