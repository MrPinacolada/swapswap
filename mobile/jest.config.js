/**
 * Минимальный jest ТОЛЬКО для чистых TS-функций (src/lib и им подобных) — ревью-неблокер
 * 2026-07-24 (tester coverage-gap #9). НЕ jest-expo: RN-компоненты здесь не рендерятся,
 * поэтому нативный пресет (и его тяжёлый transform-граф) не нужен. Появится нужда тестировать
 * компоненты — мигрировать на jest-expo, этот конфиг заменить, тесты останутся валидными.
 * Тайпчек тестов делает ts-jest (override с jest-типами); app-tsc их не видит (tsconfig exclude).
 */
module.exports = {
  testEnvironment: 'node',
  testMatch: ['<rootDir>/src/**/__tests__/**/*.test.ts'],
  transform: {
    '^.+\\.ts$': ['ts-jest', { tsconfig: { strict: true, types: ['jest', 'node'] } }],
  },
  // EXPO_PUBLIC_* инлайнится Metro в проде; в jest читается как обычный env — не задан → флаги off.
};
