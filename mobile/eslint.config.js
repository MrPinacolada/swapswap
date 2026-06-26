// Flat config (ESLint 9) — Expo's recommended ruleset.
const expoConfig = require('eslint-config-expo/flat');

module.exports = [
  ...expoConfig,
  {
    ignores: ['dist/*', 'node_modules/*', '.expo/*', 'assets/*'],
  },
];
