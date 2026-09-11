/**
 * Единственная точка входа в нативную часть `expo-camera` (T-15).
 *
 * ⚠️ ТОЧНО ТА ЖЕ ЛОВУШКА, ЧТО У ПУШЕЙ (см. `pushNative.ts`, падение 2026-08-31). `expo-camera`
 * дёргает нативный модуль В МОМЕНТ ИМПОРТА: его `index.js` тянет `ExpoCameraManager`, а тот —
 * `requireNativeModule('ExpoCamera')`, который БРОСАЕТ, если нативной части нет. Поэтому обычный
 * `import { CameraView } from 'expo-camera'` в любом файле, который грузится на старте, означал бы
 * не «камера не работает», а мёртвое приложение.
 *
 * Здесь это особенно остро, потому что сборки РАЗНЫЕ и обе живые. Пакет приехал 2026-08-31, и его
 * нативная часть есть в **0.1.1** (проверено разбором `swap-0.1.1.apk`: 274 символа
 * `expo/modules/camera` в `classes3.dex` плюс стек CameraX), но её НЕТ в **0.1.0**, а OTA
 * публикуется на обе линии из одного бандла. То есть один и тот же JS обязан работать там, где
 * модуля нет.
 *
 * Отсюда правило: `expo-camera` импортируется ТОЛЬКО здесь и ТОЛЬКО через `require` в try/catch;
 * всё остальное спрашивает `nativeCamera` и обязано проверять на `null`. Нет модуля — приложение
 * молча остаётся на системной камере, как жило до этого.
 *
 * ⚠️ Имя пакета обязано остаться строковым литералом `'expo-camera'`: по нему матчится
 * `jest.mock` в тестах. Вынесешь в переменную — мок перестанет применяться молча.
 */

/** Тип настоящего модуля. `import(...)` в ТИПОВОЙ позиции стирается компилятором и нативную часть
 *  не грузит — статического импорта здесь нет и быть не должно. */
export type NativeCamera = typeof import('expo-camera');

function loadNativeCamera(): NativeCamera | null {
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    return require('expo-camera') as NativeCamera;
  } catch {
    // Сборка без нативной части (линия 0.1.0). Единственный реалистичный сбой require здесь.
    return null;
  }
}

const loaded = loadNativeCamera();

/** Нативный модуль или `null`. Проверять перед каждым обращением — см. шапку файла. */
export const nativeCamera: NativeCamera | null = loaded;

/** Есть ли в ЭТОЙ сборке своя камера. Ветвление съёмки смотрит сюда. */
export const nativeCameraAvailable: boolean = loaded !== null;
