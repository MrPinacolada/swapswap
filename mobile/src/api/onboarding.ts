import type {
  OnboardingAlternative,
  Birth,
  Fit,
  OnboardingState,
  OnboardingStatePatch,
  OnboardingTryon,
  OnboardingDeckCard,
  PhotoCheck,
  PhotoMarks,
} from '../types/onboarding';
import { api, apiForm } from './client';

/** Онбординг 2.0 (волна 1, §2): все ручки за флагом 2.0 на бэке. */
export function getOnboardingState(): Promise<OnboardingState> {
  // Вход 3 (SPEC-3): сервер переводит свежий вход на шаги мудборда, начатый прежний оставляет.
  return api<OnboardingState>('/onboarding/state?flow=3');
}

/** Отметки «Твоё фото» (вход 3): раздельные согласия со строкой журнала. 409 — лицо без фото. */
export function postPhotoMarks(body: PhotoMarks): Promise<void> {
  return api<void>('/onboarding/photo-marks', { method: 'POST', body: JSON.stringify(body) });
}

export function putOnboardingState(body: OnboardingStatePatch): Promise<void> {
  return api<void>('/onboarding/state', { method: 'PUT', body: JSON.stringify(body) });
}

export function getOnboardingAlternatives(): Promise<OnboardingAlternative[]> {
  return api<OnboardingAlternative[]>('/onboarding/alternatives');
}

export function getOnboardingDeck(): Promise<OnboardingDeckCard[]> {
  return api<OnboardingDeckCard[]>('/onboarding/deck');
}

/** Фото в полный рост с проверкой. Ожидание до 20 с: проверка у модели идёт 2–5 с, плюс загрузка. */
export function postOnboardingPhoto(photo: { uri: string; name: string; type: string }): Promise<PhotoCheck> {
  const form = new FormData();
  form.append('photo', photo as unknown as Blob);
  return apiForm<PhotoCheck>('/onboarding/photo', form, false, 20_000);
}

export function acceptOnboardingPhoto(checkId: string): Promise<PhotoCheck> {
  return api<PhotoCheck>('/onboarding/photo/accept', {
    method: 'POST',
    body: JSON.stringify({ check_id: checkId }),
  });
}

export function startOnboardingTryon(): Promise<OnboardingTryon> {
  return api<OnboardingTryon>('/onboarding/tryon', { method: 'POST' });
}

export function completeOnboarding(): Promise<void> {
  return api<void>('/onboarding/complete', { method: 'POST' });
}

/** Каждый ответ «Пока примеряю» сохраняется сразу — только присланные поля. */
export function patchFit(body: Partial<Fit>): Promise<Fit> {
  return api<Fit>('/users/me/fit', { method: 'PATCH', body: JSON.stringify(body) });
}

export function putBirth(
  body: { day: number; month: number; year?: number | null } | { sun_sign: string },
): Promise<Birth> {
  return api<Birth>('/users/me/birth', { method: 'PUT', body: JSON.stringify(body) });
}

export function deleteBirth(): Promise<void> {
  return api<void>('/users/me/birth', { method: 'DELETE' });
}
