const { withAndroidManifest, withDangerousMod, AndroidConfig } = require('@expo/config-plugins');
const fs = require('fs');
const path = require('path');

/**
 * withPushNativeGuards — две вещи, которых штатный плагин `expo-notifications` не делает, а без
 * них пуш-сборка либо нарушает согласие, либо собирается заведомо нерабочей (D-129).
 *
 * ── 1. FIREBASE AUTO-INIT ВЫКЛЮЧЕН ────────────────────────────────────────────────────────────
 * `expo-notifications` тянет на Android `firebase-messaging`, а тот — `firebase-installations`.
 * При автоинициализации Firebase создаёт FID (Firebase Installation ID) и отправляет его в Google
 * ПРИ ПЕРВОМ ЖЕ ЗАПУСКЕ приложения: до праймера, до системного диалога, до галки
 * `push_transborder`. То есть трансграничная передача случилась бы РАНЬШЕ согласия, которым мы её
 * оправдываем — а уведомление в РКН по ней сознательно не подаётся (D-129 п.2), значит согласие и
 * обезличенный payload — это ВСЯ оставшаяся защита.
 *
 * Мета-данные ниже переводят инициализацию в ручной режим: `getToken()` (то есть наш
 * `getDevicePushTokenAsync`) продолжает работать по явному вызову — это документированный
 * сценарий Firebase, а не трюк. Аналитику гасим второй строкой: `firebase-analytics` в дерево не
 * приезжает и приезжать не должен, но мета-данные стоят ноль и закрывают вопрос на будущее.
 *
 * ⚠️ ЧЕСТНАЯ ГРАНИЦА ЭТОГО ГАРДА (ревью 31.08.2026). `firebase_messaging_auto_init_enabled`
 * документирован для FCM; за FID отвечает ОТДЕЛЬНЫЙ компонент `firebase-installations`, и то,
 * что этот флаг покрывает и его, из документации однозначно не следует. Полностью FID закрыл бы
 * `firebase_data_collection_default_enabled=false` — но он гасит и получение токена до явного
 * рантайм-включения, которого у нас нет, то есть токенов не было бы НИ У КОГО и молча. Поэтому
 * флаг оставлен как есть, а утверждение проверяется на ПЕРВОЙ живой сборке сетевым снифером —
 * до праймера трафика на `firebaseinstallations.googleapis.com` быть не должно. Верить этому
 * комментарию вместо замера нельзя.
 *
 * ── 2. СБОРКА ПАДАЕТ ГРОМКО, ЕСЛИ НЕТ google-services.json ────────────────────────────────────
 * Без этого файла Android-сборка соберётся, установится и не получит НИ ОДНОГО токена — молча.
 * Отладка такой сборки стоит дня, а обнаруживается она на живых людях. Поэтому проверка стоит в
 * prebuild-моде (то есть при `expo prebuild` / `eas build`), а не в теле плагина: `expo config`,
 * `expo export` и preflight обязаны оставаться зелёными без секретов на диске.
 *
 * Файл в git не кладём (`.gitignore`): содержимое не секрет криптографически, но при неограниченном
 * API-ключе абьюзится, а хранить его локально стоит ноль — владелец собирает `eas build --local`.
 * Для облачной сборки поддержан EAS-секрет типа file: `GOOGLE_SERVICES_JSON` содержит ПУТЬ к
 * файлу, и мы копируем его в корень проекта до того, как за него возьмётся штатный мод
 * `googleServicesFile`. Статический app.json сам так не умеет (там нет доступа к env).
 *
 * iOS в этом плагине НЕ участвует: Firebase на iOS нет вообще, APNs идёт напрямую с нашего бэка
 * (D-129 п.1). `GoogleService-Info.plist` проекту не нужен и НЕ подключается — подключить его
 * значило бы втащить в iOS-сборку Firebase, который там не делает ничего.
 */

const GOOGLE_SERVICES_BASENAME = 'google-services.json';
const ENV_PATH_VAR = 'GOOGLE_SERVICES_JSON';

const MISSING_MESSAGE = [
  '',
  '╭──────────────────────────────────────────────────────────────────────────────╮',
  `│ Android-сборка остановлена: нет ${GOOGLE_SERVICES_BASENAME}.`,
  '│',
  '│ Без него приложение соберётся, но НЕ получит ни одного push-токена, и узнать',
  '│ об этом можно будет только по тишине у живых пользователей.',
  '│',
  '│ Что сделать (один раз):',
  '│  1. Firebase Console → проект SWAP → Android-приложение с package ru.swap.app;',
  `│  2. скачать ${GOOGLE_SERVICES_BASENAME} и положить в mobile/ (он в .gitignore,`,
  '│     коммитить его не нужно и не надо);',
  `│  3. для облачной сборки — EAS-секрет типа file с именем ${ENV_PATH_VAR}.`,
  '│',
  '│ Проверить, что ключ из файла не заблокирован: в Google Cloud у него должны быть',
  '│ разрешены FCM Registration API и Firebase Installations API, иначе устройство',
  '│ не получит токен и ошибка снова будет молчаливой.',
  '╰──────────────────────────────────────────────────────────────────────────────╯',
  '',
].join('\n');

/** Скопировать файл из EAS-секрета в корень проекта, если его там ещё нет. Тихо и без throw: это
 *  удобство для облачной сборки, а не проверка — проверка ниже, в prebuild-моде. */
function materializeFromEnv(projectRoot) {
  // Литералом, а не process.env[ENV_PATH_VAR]: Metro инлайнит переменные окружения по
  // статическому имени, и динамический доступ ломается молча (правило expo/no-dynamic-env-var).
  const from = process.env.GOOGLE_SERVICES_JSON;
  if (!from) return;
  const to = path.join(projectRoot, GOOGLE_SERVICES_BASENAME);
  try {
    if (fs.existsSync(to) || !fs.existsSync(from) || path.resolve(from) === path.resolve(to)) return;
    fs.copyFileSync(from, to);
  } catch {
    // не скопировалось — сборка упадёт ниже с внятным текстом, а не тихо
  }
}

function withFirebaseAutoInitDisabled(config) {
  return withAndroidManifest(config, (cfg) => {
    const app = AndroidConfig.Manifest.getMainApplicationOrThrow(cfg.modResults);
    AndroidConfig.Manifest.addMetaDataItemToMainApplication(
      app,
      'firebase_messaging_auto_init_enabled',
      'false',
      'value',
    );
    AndroidConfig.Manifest.addMetaDataItemToMainApplication(
      app,
      'firebase_analytics_collection_enabled',
      'false',
      'value',
    );
    return cfg;
  });
}

function withGoogleServicesAssertion(config) {
  return withDangerousMod(config, [
    'android',
    (cfg) => {
      const projectRoot = cfg.modRequest.projectRoot;
      materializeFromEnv(projectRoot);
      const configured = cfg.android && cfg.android.googleServicesFile;
      const target = path.resolve(projectRoot, configured || GOOGLE_SERVICES_BASENAME);
      if (!fs.existsSync(target)) {
        throw new Error(MISSING_MESSAGE);
      }
      return cfg;
    },
  ]);
}

module.exports = function withPushNativeGuards(config) {
  // Материализация — ещё и в теле плагина: мод «android» может выполниться ПОСЛЕ штатного
  // копирования google-services, а тело гарантированно раньше всех модов.
  materializeFromEnv(process.cwd());
  return withGoogleServicesAssertion(withFirebaseAutoInitDisabled(config));
};
