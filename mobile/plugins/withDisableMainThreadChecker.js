const { withDangerousMod } = require('@expo/config-plugins');
const fs = require('fs');
const path = require('path');

/**
 * B-55: the Yandex map renderer (MoltenVK) touches a CAMetalLayer off the main thread, which the
 * Main Thread Checker turns into a hard crash on the iOS simulator (debug builds only). This plugin
 * disables the Main Thread Checker in the generated Xcode scheme — but ONLY when the local env flag
 * SWAP_DISABLE_MAIN_THREAD_CHECKER is set (from mobile/.env, gitignored). So it affects the owner's
 * local debug builds and nothing else: CI, other devs, and release builds are untouched (release
 * has no Main Thread Checker at all). Debug-only diagnostic → safe to drop for local testing.
 */
const ENV_FLAG = 'SWAP_DISABLE_MAIN_THREAD_CHECKER';

module.exports = function withDisableMainThreadChecker(config) {
  return withDangerousMod(config, [
    'ios',
    (cfg) => {
      if (!process.env[ENV_FLAG]) return cfg; // opt-in via the owner's local env only
      try {
        const iosRoot = cfg.modRequest.platformProjectRoot;
        const proj = fs.readdirSync(iosRoot).find((f) => f.endsWith('.xcodeproj'));
        if (!proj) return cfg;
        const schemesDir = path.join(iosRoot, proj, 'xcshareddata', 'xcschemes');
        for (const file of fs.readdirSync(schemesDir)) {
          if (!file.endsWith('.xcscheme')) continue;
          const p = path.join(schemesDir, file);
          let xml = fs.readFileSync(p, 'utf8');
          if (/enableMainThreadChecker\s*=/.test(xml)) {
            xml = xml.replace(/enableMainThreadChecker\s*=\s*"YES"/g, 'enableMainThreadChecker = "NO"');
          } else {
            // Attribute absent → Xcode defaults it ON. Add it (NO) to the LaunchAction opening tag.
            xml = xml.replace(/(<LaunchAction\b)/, '$1\n      enableMainThreadChecker = "NO"');
          }
          fs.writeFileSync(p, xml);
        }
      } catch {
        // scheme dir missing/unreadable at this point → nothing to disable
      }
      return cfg;
    },
  ]);
};
