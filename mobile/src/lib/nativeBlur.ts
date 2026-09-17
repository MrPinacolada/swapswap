/**
 * Единственная точка входа в нативную часть `expo-blur` (T-17, сборка 0.1.2).
 *
 * Тот же класс ловушки, что у `pushNative.ts` и `nativeCamera.ts`: пакет приехал в сборку 0.1.2,
 * а OTA публикуется ВСЕМ живым линиям из одного бандла, то есть этот же JS обязан работать в
 * 0.1.1 и 0.1.0, где нативной части нет.
 *
 * ⚠️ ОТЛИЧИЕ ОТ КАМЕРЫ И ПУШЕЙ, из-за которого здесь не хватило бы одного `require` в try/catch.
 * `expo-blur` при импорте НЕ бросает: `requireNativeViewManager('ExpoBlur', 'ExpoBlurView')`
 * отдаёт компонент лениво, а `requireNativeModule` внутри него завёрнут в try/catch (проверено в
 * `expo-modules-core/src/NativeViewManagerAdapter.native.tsx`). «Модуля нет» всплывает только при
 * РЕНДЕРЕ `<BlurView>`: `Invariant Violation: requireNativeComponent: "ExpoBlurView" was not
 * found in the UIManager` уже внутри дерева экрана, то есть ErrorBoundary и перезагрузка вместо
 * стекла. Поэтому наличие модуля спрашиваем у ядра ЯВНО (`requireOptionalNativeModule`), а не
 * выводим из того, что импорт прошёл.
 *
 * Правило то же: `expo-blur` импортируется ТОЛЬКО здесь и ТОЛЬКО через `require`; все остальные
 * берут `nativeBlur` и обязаны проверять на `null`. Нет модуля — остаётся полупрозрачная заливка,
 * которая и сейчас изображает стекло (`FloatingTabBar.tsx`, `TryOnBadge.tsx`).
 *
 * ⚠️ Имя пакета обязано остаться строковым литералом `'expo-blur'`: по нему матчится `jest.mock`
 * в тестах. Вынесешь в переменную — мок перестанет применяться молча.
 */
import { requireOptionalNativeModule } from 'expo-modules-core';

/** Тип настоящего модуля. `import(...)` в ТИПОВОЙ позиции стирается компилятором и нативную часть
 *  не грузит — статического импорта здесь нет и быть не должно. */
export type NativeBlur = typeof import('expo-blur');

function loadNativeBlur(): NativeBlur | null {
  try {
    // Имя модуля — то, под которым он зарегистрирован в ядре (`ExpoBlur`), не имя npm-пакета.
    if (requireOptionalNativeModule('ExpoBlur') == null) return null;
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    return require('expo-blur') as NativeBlur;
  } catch {
    // Сборка без нативной части (линии 0.1.0 / 0.1.1) или ядро без реестра модулей.
    return null;
  }
}

const loaded = loadNativeBlur();

/** Нативный модуль или `null`. Проверять перед каждым обращением — см. шапку файла. */
export const nativeBlur: NativeBlur | null = loaded;

/** Есть ли в ЭТОЙ сборке настоящее размытие. Ветвление «стекло или заливка» смотрит сюда. */
export const nativeBlurAvailable: boolean = loaded !== null;
