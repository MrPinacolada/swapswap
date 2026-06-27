/**
 * Push registration entry point (D-10). Best-effort and non-blocking: any failure is swallowed
 * so the app never stalls on a push hiccup.
 *
 * Native wiring (RuStore Push SDK primary, FCM data-only fallback, APNs/iOS later) is owner +
 * device work and is NOT done here — `expo-notifications` / the RuStore SDK are deliberately
 * not dependencies yet (no native push deps, per the Sprint 8 scope). This module owns only the
 * cross-cutting glue: once a real token is fetched, hand it to `registerPushToken`.
 */
import { Platform } from 'react-native';

import { registerPushToken } from '../api/push';
import type { PushPlatform } from '../api/push';

/** Pick the registration channel from the runtime platform. Android registers as `rustore`
 * (primary RF-resident transport); the FCM data-only fallback flips this to `fcm` once that
 * native path exists. iOS registers as `ios` (APNs, future). */
function pushPlatform(): PushPlatform {
  if (Platform.OS === 'ios') return 'ios';
  return 'rustore';
}

/**
 * Fetch a device push token and register it. Returns silently when no native token provider is
 * wired (the alpha case) so callers can fire-and-forget.
 *
 * @example
 *   void registerForPush(); // after the user grants notifications
 */
export async function registerForPush(): Promise<void> {
  try {
    // TODO(push, D-10): fetch the real device token here once the native SDK is wired, e.g.
    //   - RuStore (Android primary):  const token = await RuStorePushClient.getToken();
    //   - FCM (Android fallback):     const token = await messaging().getToken();
    //   - APNs (iOS, future):         const token = await Notifications.getDevicePushTokenAsync();
    // Until then there's no provider, so we have no token to send — bail quietly.
    const deviceToken: string | null = null;
    if (!deviceToken) return;

    await registerPushToken(deviceToken, pushPlatform());
  } catch {
    // Best-effort: a registration failure must never surface to the user or block a flow.
  }
}
