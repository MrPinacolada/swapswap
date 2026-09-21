/**
 * Связка онбординга v2 (D-0.29) с сервером: `POST /users/me/onboarding/complete` и его повтор.
 *
 * Отдельный модуль по той же причине, что и `feedModeSync`: `store/onboarding` не может
 * импортировать `api/users` (стор читают тесты без RN, а API-клиент тянет AppState), а
 * `store/profile` не может импортировать `onboarding` (тот читает AsyncStorage на загрузке
 * модуля). Мостик ставится один раз из App.tsx, только под флагом: с выключенным `SHOP_FEED`
 * порт не ставится, и завершение живёт только на диске, как прежний `markSeen`.
 *
 * Правило: человека не запираем. Локальная отметка ставится сразу, POST уходит следом; упал —
 * отметка остаётся на диске, и каждое следующее чтение профиля (`/users/me` на старте и фокусе)
 * повторяет запрос, пока сервер не скажет `onboarding_required = false`. Сказал — отметка
 * снимается, и дальше показ решает только сервер.
 */
import { completeOnboarding } from '../api/users';
import { SHOP_FEED } from '../lib/shopFeed';
import { installOnboardingCompleter, useOnboarding } from './onboarding';
import { useProfile } from './profile';

let installed = false;

export function installOnboardingSync(): void {
  if (!SHOP_FEED || installed) return;
  installed = true;
  installOnboardingCompleter(() =>
    // Ответ — свежий профиль с `onboarding_required = false`: кладём его в стор, чтобы гейт
    // и подсказки читали то же, что и сервер, не дожидаясь следующего `/users/me`.
    completeOnboarding().then((me) => useProfile.getState().applyUser(me)),
  );
  const reconcile = (): void => {
    const profile = useProfile.getState();
    if (!profile.loaded || profile.userId == null) return;
    const { v2DoneUserId, confirmV2, retryPendingV2 } = useOnboarding.getState();
    if (v2DoneUserId !== profile.userId) return;
    if (profile.onboardingRequired === false) confirmV2(profile.userId);
    else retryPendingV2();
  };
  reconcile();
  // Каждая запись профиля (`applyUser` на старте и фокусе, редкие локальные отметки) — повод
  // повторить неподтверждённый POST. Без ожидания это два чтения и выход; один запрос в полёте
  // держит сам стор.
  useProfile.subscribe(reconcile);
}
