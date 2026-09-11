/* eslint-disable @typescript-eslint/no-require-imports -- `require` здесь и есть предмет теста:
   загрузчик обязан тянуть нативный модуль лениво, и проверить это можно только так же лениво,
   перезагружая его между случаями с разными моками. */
/**
 * Сборка БЕЗ нативной части `expo-camera` — линия 0.1.0.
 *
 * Проверяется не «камера не работает» (это очевидно), а то, что приложение вообще ЗАПУСКАЕТСЯ.
 * `expo-camera` дёргает нативный модуль В МОМЕНТ ИМПОРТА, и ровно так 2026-08-31 добавление
 * `expo-notifications` убило дев-клиент владельца: `Uncaught Error` на старте вместо отсутствия
 * фичи. Здесь цена ошибки выше: пакет приехал только в 0.1.1, а OTA публикуется ОБЕИМ линиям из
 * одного бандла — то есть сборка без модуля получит этот код гарантированно, не «в теории».
 *
 * Мок бросает ровно то, что бросает живое устройство без модуля.
 */

describe('nativeCamera', () => {
  afterEach(() => {
    jest.resetModules();
    jest.dontMock('expo-camera');
  });

  it('сборка без нативной части: загрузчик не бросает, модуль null, флаг false', () => {
    jest.resetModules();
    jest.doMock('expo-camera', () => {
      throw new Error("Cannot find native module 'ExpoCamera'");
    });

    // Сам require загрузчика не имеет права бросить — это и есть проверяемое свойство.
    const mod = require('../nativeCamera') as typeof import('../nativeCamera');

    expect(mod.nativeCamera).toBeNull();
    expect(mod.nativeCameraAvailable).toBe(false);
  });

  it('сборка с нативной частью: модуль отдаётся как есть, флаг true', () => {
    jest.resetModules();
    const fake = { CameraView: function CameraView() {} };
    jest.doMock('expo-camera', () => fake);

    const mod = require('../nativeCamera') as typeof import('../nativeCamera');

    expect(mod.nativeCamera).toBe(fake);
    expect(mod.nativeCameraAvailable).toBe(true);
  });
});
