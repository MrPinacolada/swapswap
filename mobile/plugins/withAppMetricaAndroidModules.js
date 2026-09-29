const { withAppBuildGradle } = require('@expo/config-plugins');

/**
 * D-165: AppMetrica нужна только для атрибуции установок из Директа и VK. Артефакт
 * `io.appmetrica.analytics:analytics` по умолчанию тащит модули, которые собирают сверх этого:
 * синхронизацию идентификаторов с другими сервисами Яндекса (id-sync), скриншоты, геолокацию,
 * учёт покупок Google Play и рекламной выручки. Исключаем их на уровне Gradle — способ из справки
 * AppMetrica, модули грузятся по месту и без них ядро работает. Остаются ядро, рекламный
 * идентификатор (`analytics-identifiers`, он же добавляет AD_ID в манифест) и install referrer.
 *
 * На iOS то же урезание сделано патчем podspec плагина (patches/@appmetrica+react-native-analytics):
 * там только AppMetricaCore + AppMetricaCrashes, без AdSupport.
 *
 * Политика ПД (п. 3.14) обещает, что геолокация и учёт покупок выключены: флаги в
 * `src/lib/appMetrica.ts` + отсутствие модулей здесь. Вернуть модуль = поменять политику.
 */
const MARKER = '// SWAP D-165: AppMetrica, только ядро';
const EXCLUDED = [
  'analytics-id-sync',
  'analytics-screenshot',
  'analytics-location',
  'analytics-billing',
  'analytics-ad-revenue',
];

module.exports = function withAppMetricaAndroidModules(config) {
  return withAppBuildGradle(config, (cfg) => {
    const gradle = cfg.modResults;
    if (gradle.contents.includes(MARKER)) return cfg;
    const kotlin = gradle.language === 'kt';
    const lines = EXCLUDED.map((m) =>
      kotlin
        ? `    exclude(group = "io.appmetrica.analytics", module = "${m}")`
        : `    exclude group: 'io.appmetrica.analytics', module: '${m}'`,
    ).join('\n');
    gradle.contents += `\n${MARKER}\nconfigurations.all {\n${lines}\n}\n`;
    return cfg;
  });
};
