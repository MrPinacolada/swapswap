/**
 * Push registration entry point (D-10). Best-effort and non-blocking: any failure is swallowed
 * so the app never stalls on a push hiccup.
 *
 * Native wiring (RuStore Push SDK primary, FCM data-only fallback, APNs/iOS later) is owner +
 * device work and is NOT done here — `expo-notifications` / the RuStore SDK are deliberately
 * not dependencies yet (no native push deps, per the Sprint 8 scope). This module owns only the
 * cross-cutting glue: once a real token is fetched, hand it to `registerPushToken`.
 */
import { PermissionsAndroid, Platform } from 'react-native';

import { registerPushToken } from '../api/push';
import type { PushPlatform } from '../api/push';

/**
 * B-30: warm up the OS notification permission when the user taps «Разрешить» on the primer.
 * Android 13+ shows the POST_NOTIFICATIONS dialog (RN core — no native push dep pulled in); on
 * older Android it's auto-granted. iOS permission needs expo-notifications and lands together with
 * the push SDK (D-10, Sprint 8). Delivery still waits on the push backend — this only pre-grants so
 * Sprint 8 is friction-free. Best-effort: a permission hiccup never surfaces to the user.
 */
export async function requestPushPermission(): Promise<void> {
  try {
    const perm = PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS;
    if (Platform.OS === 'android' && perm) {
      await PermissionsAndroid.request(perm);
    }
    // iOS: no-op until expo-notifications ships with the push SDK (D-10, Sprint 8).
  } catch {
    // swallow — a notification-permission failure must never block a flow
  }
}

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
