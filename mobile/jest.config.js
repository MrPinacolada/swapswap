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
  // Настоящий `react-native` сюда не завозим (Flow-синтаксис в index.js, для которого здесь нет
  // трансформера — и не должно быть, это не jest-expo). Заглушка нужна ровно потому, что часть
  // чистых функций живёт в модулях, тянущих `src/theme` ради цветов чипов, а тема просит у RN
  // один `Platform.select`. Что именно она умеет и почему так мало — в самом файле.
  moduleNameMapper: {
    '^react-native$': '<rootDir>/src/test/reactNativeStub.ts',
  },
  // EXPO_PUBLIC_* инлайнится Metro в проде; в jest читается как обычный env — не задан → флаги off.
};
