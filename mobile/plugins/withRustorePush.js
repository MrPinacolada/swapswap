/**
 * withRustorePush — SCAFFOLD Expo config plugin for RuStore Push (D-10).
 *
 * ⚠️ NOT WIRED YET. This file is the integration point for the RuStore Push SDK and the FCM
 * data-only fallback. It is deliberately NOT referenced from app.json `plugins`, because the
 * RuStore Maven artifact and google-services plumbing don't exist in the project yet and adding
 * the plugin to the build before the native deps are in place would break `npx expo prebuild`
 * and EAS Build. Wire it ONLY when:
 *   1. the RuStore Push SDK dependency is added, and
 *   2. `npx expo config` / `npx expo prebuild --no-install` stay green with it enabled.
 *
 * What a real implementation injects (Android):
 *   - the RuStore Maven repository (so Gradle can resolve the SDK),
 *   - the POST_NOTIFICATIONS runtime permission (Android 13+),
 *   - google-services.json placement + the Google Services Gradle plugin (FCM fallback),
 *   - the RuStore project/app id (from an env var or app config `extra`, NOT hard-coded).
 *
 * 152-ФЗ note: RuStore is the RF-resident primary transport; FCM is data-only fallback with a
 * PD-free payload ({event_type, entity_id}). The visible text is rendered locally from
 * src/lib/pushCopy.ts. Keep google-services.json OUT of git (see .gitignore).
 *
 * Docs to follow when implementing:
 *   - Expo config plugins:  https://docs.expo.dev/config-plugins/plugins-and-mods/
 *   - RuStore Push SDK:     https://www.rustore.ru/help/sdk/push-notifications
 */

const {
  AndroidConfig,
  withAndroidManifest,
  withProjectBuildGradle,
  withAppBuildGradle,
} = require('@expo/config-plugins');

/** RuStore SDK + google-services live on this Maven repo. */
const RUSTORE_MAVEN_URL = 'https://artifactory-external.vkpartner.ru/artifactory/maven';

/** Add the RuStore Maven repo to the root build.gradle so Gradle can resolve the SDK. */
function withRustoreMavenRepo(config) {
  return withProjectBuildGradle(config, (cfg) => {
    if (cfg.modResults.language !== 'groovy') {
      throw new Error('withRustorePush: expected a groovy root build.gradle.');
    }
    const marker = RUSTORE_MAVEN_URL;
    if (!cfg.modResults.contents.includes(marker)) {
      // Insert into allprojects { repositories { ... } }. A production version should parse the
      // block rather than string-replace; this scaffold marks the spot.
      cfg.modResults.contents = cfg.modResults.contents.replace(
        /allprojects\s*\{\s*repositories\s*\{/,
        (match) => `${match}\n        maven { url '${RUSTORE_MAVEN_URL}' }`,
      );
    }
    return cfg;
  });
}

/** Apply the Google Services Gradle plugin in app/build.gradle (FCM data-only fallback). */
function withGoogleServicesGradle(config) {
  return withAppBuildGradle(config, (cfg) => {
    const line = "apply plugin: 'com.google.gms.google-services'";
    if (!cfg.modResults.contents.includes(line)) {
      cfg.modResults.contents += `\n${line}\n`;
    }
    return cfg;
  });
}

/** Declare POST_NOTIFICATIONS (Android 13+ runtime notification permission). */
function withPostNotifications(config) {
  return withAndroidManifest(config, (cfg) => {
    AndroidConfig.Permissions.ensurePermissions(cfg.modResults, [
      'android.permission.POST_NOTIFICATIONS',
    ]);
    return cfg;
  });
}

/**
 * @param {import('@expo/config-plugins').ExpoConfig} config
 * @returns {import('@expo/config-plugins').ExpoConfig}
 */
function withRustorePush(config) {
  config = withRustoreMavenRepo(config);
  config = withGoogleServicesGradle(config);
  config = withPostNotifications(config);
  return config;
}

module.exports = withRustorePush;
