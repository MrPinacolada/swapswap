/**
 * Единственная точка входа в `expo-video` (SWAP 2.0, видео первого образа, `08-wave1-spec.md` §2.5).
 *
 * Та же ловушка, что у `nativeBlur.ts`: пакет приезжает со сборкой 2.0, а OTA уходит всем живым
 * линиям одним бандлом. Импорт `expo-video` без нативной части не бросает, падение всплывает только
 * при рендере `VideoView`, поэтому наличие модуля спрашиваем у ядра явно. Нет модуля — раскрытие
 * остаётся на фото.
 *
 * ⚠️ Имя пакета — строковый литерал `'expo-video'`: по нему матчится `jest.mock`.
 */
import { requireOptionalNativeModule } from 'expo-modules-core';

export type NativeVideo = typeof import('expo-video');

function loadNativeVideo(): NativeVideo | null {
  try {
    if (requireOptionalNativeModule('ExpoVideo') == null) return null;
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    return require('expo-video') as NativeVideo;
  } catch {
    return null;
  }
}

export const nativeVideo: NativeVideo | null = loadNativeVideo();
