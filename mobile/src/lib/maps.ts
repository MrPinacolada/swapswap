import { TurboModuleRegistry } from 'react-native';

/**
 * B-55: Yandex MapKit wiring (D-43). MapKit is a NATIVE SDK — it exists only in a dev-client / EAS
 * build, never in Expo Go.
 *
 * ⚠️ The `react-native-yamap-plus` barrel EAGERLY calls `TurboModuleRegistry.getEnforcing()` in its
 * Search/Suggest modules at IMPORT time, which THROWS in Expo Go (native module absent) and crashes
 * the app on boot. So the package must NEVER be `import`ed statically from any module that loads at
 * startup — every consumer requires it lazily behind `MAPS_ENABLED`.
 *
 * `MAPS_ENABLED` gates on TWO things: (1) a MapKit key is configured, AND (2) the native module is
 * actually present — probed with `get` (NON-throwing, unlike `getEnforcing`). Probing the module,
 * not just the key, means setting a key while still running in Expo Go can't flip maps on and crash
 * — Expo Go has no `RTNSearchModule`, so maps stay off there regardless of the key.
 *
 * The key is client-side (embedded in the app, restricted by app signature in the Yandex cabinet),
 * so it lives in EXPO_PUBLIC_* — but still out of git (set it in .env / EAS secrets), never inline.
 */
export const YANDEX_MAPKIT_KEY = process.env.EXPO_PUBLIC_YANDEX_MAPKIT_KEY ?? '';

// `RTNSearchModule` is the TurboModule the yamap barrel getEnforcing's on import — present only when
// the native SDK is linked (dev-client), null in Expo Go. `get` returns null instead of throwing.
const YAMAP_NATIVE_AVAILABLE = TurboModuleRegistry.get('RTNSearchModule') != null;

/** True only in a real build (dev-client/EAS) with a key — the single gate for loading map UI. */
export const MAPS_ENABLED = YANDEX_MAPKIT_KEY.length > 0 && YAMAP_NATIVE_AVAILABLE;

let initialised = false;

/** Initialise MapKit once. Safe to call when disabled (returns before touching the package). */
export function initYandexMaps(): void {
  if (initialised || !MAPS_ENABLED) return;
  initialised = true;
  try {
    // Lazy require — see the ⚠️ note above; importing eagerly would crash Expo Go at boot.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { YamapInstance } = require('react-native-yamap-plus');
    YamapInstance.init(YANDEX_MAPKIT_KEY);
  } catch {
    // Belt-and-suspenders: a bad key / missing module must never crash startup.
  }
}
