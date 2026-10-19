import { create } from 'zustand';

import { getConsentVersion, getLegalDocuments } from '../api/legal';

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

/** Версия согласий, которую отправим на сервер.
 *
 * ⚠️ ВЕРСИИ ДОКУМЕНТОВ БОЛЬШЕ НЕ ОДИНАКОВЫ, хотя раньше здесь было написано обратное («all five
 * docs share one version in the alpha»). С 2026-08-25 `pd-consent` — 1.1, `oferta` — 1.2, а
 * остальные три на 1.0. Берём мы первый документ выдачи, а порядок там алфавитный
 * (`legal_service._load` собирает через `sorted(glob)`), то есть фактически это версия
 * `community-rules.md` — документа, который к 152-ФЗ-согласию отношения не имеет.
 *
 * Пока сервер держит `consent_version = "1.0"`, совпадение случайно, но работает. Любой бамп с
 * ЛЮБОЙ стороны запирает вход всем: сервер сравнивает строго и отвечает 422 «Обновите приложение»,
 * а обновление не помогает — версия читается отсюда, из документов, а не из сборки. Это едва не
 * уехало в прод 27.08; со стороны бэкенда связка теперь заперта тестом
 * (`test_the_version_the_client_will_send_matches_the_one_the_server_expects`).
 *
 * Правильное решение — отдавать `settings.consent_version` отдельным полем и читать его, а не
 * угадывать по первому документу. Сделано в волне 1 SWAP 2.0: `GET /legal/consent-version`
 * (`loadVersion` ниже), угадывание осталось запасным путём для сервера без этой ручки. */
function pickVersion(docs: { version: string }[]): string {
  return docs[0]?.version ?? FALLBACK_VERSION;
}

export const useConsent = create<ConsentState>((set) => ({
  flags: initialConsent,
  version: FALLBACK_VERSION,
  setFlag: (key, value) => set((s) => ({ flags: { ...s.flags, [key]: value } })),
  reset: () => set({ flags: initialConsent }),
  loadVersion: async () => {
    // SWAP 2.0, волна 1 (§1.3): сначала отдельная ручка версии. Угадывание по первому документу
    // ниже — только запасной путь, пока на сервере нет ручки (OTA на старые линии может
    // приехать раньше бэка): иначе бамп версии в день релиза запер бы вход.
    try {
      const { version } = await getConsentVersion();
      set({ version });
      return;
    } catch {
      // нет ручки (старый сервер) — угадываем, как раньше
    }
    try {
      const docs = await getLegalDocuments();
      set({ version: pickVersion(docs) });
    } catch {
      // keep FALLBACK_VERSION; the server validates the version on verify() regardless
    }
  },
}));
