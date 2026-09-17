/* eslint-disable @typescript-eslint/no-require-imports -- `require` здесь и есть предмет теста:
   загрузчик обязан тянуть нативный модуль лениво, и проверить это можно только так же лениво,
   перезагружая его между случаями с разными моками. */
/**
 * Сборка БЕЗ нативной части `expo-blur` — линии 0.1.0 и 0.1.1.
 *
 * Отличие от `nativeCamera.test.ts`: у `expo-blur` импорт без модуля НЕ бросает (компонент
 * отдаётся лениво, падение случается при рендере). Поэтому проверяется не «require не бросил»,
 * а то, что загрузчик спросил ядро (`requireOptionalNativeModule('ExpoBlur')`) и при `null`
 * НЕ отдал модуль наружу — иначе `<BlurView>` уехал бы в дерево экрана и уронил его уже там.
 */

describe('nativeBlur', () => {
  afterEach(() => {
    jest.resetModules();
    jest.dontMock('expo-blur');
    jest.dontMock('expo-modules-core');
  });

  it('сборка без нативной части: импорт проходит, но модуль null и флаг false', () => {
    jest.resetModules();
    jest.doMock('expo-modules-core', () => ({ requireOptionalNativeModule: () => null }));
    const blurRequired = jest.fn(() => ({ BlurView: function BlurView() {} }));
    jest.doMock('expo-blur', blurRequired);

    const mod = require('../nativeBlur') as typeof import('../nativeBlur');

    expect(mod.nativeBlur).toBeNull();
    expect(mod.nativeBlurAvailable).toBe(false);
    // Без модуля пакет даже не трогаем: незачем поднимать компонент, который нельзя рендерить.
    expect(blurRequired).not.toHaveBeenCalled();
  });

  it('ядро без реестра модулей (бросает): загрузчик не бросает, модуль null', () => {
    jest.resetModules();
    jest.doMock('expo-modules-core', () => ({
      requireOptionalNativeModule: () => {
        throw new Error('no modules proxy');
      },
    }));
    jest.doMock('expo-blur', () => ({ BlurView: function BlurView() {} }));

    const mod = require('../nativeBlur') as typeof import('../nativeBlur');

    expect(mod.nativeBlur).toBeNull();
    expect(mod.nativeBlurAvailable).toBe(false);
  });

  it('сборка с нативной частью: модуль отдаётся как есть, флаг true', () => {
    jest.resetModules();
    jest.doMock('expo-modules-core', () => ({ requireOptionalNativeModule: () => ({}) }));
    const fake = { BlurView: function BlurView() {} };
    jest.doMock('expo-blur', () => fake);

    const mod = require('../nativeBlur') as typeof import('../nativeBlur');

    expect(mod.nativeBlur).toBe(fake);
    expect(mod.nativeBlurAvailable).toBe(true);
  });
});
