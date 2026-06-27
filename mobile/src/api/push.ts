import { api } from './client';

/** The three token sources we register (D-10): RuStore Push (primary, RF-resident), FCM
 * data-only (fallback), and APNs/iOS (future). Mirrors backend PushRegisterIn.platform. */
export type PushPlatform = 'rustore' | 'fcm' | 'ios';

/** Idempotent upsert of a device token (204). Best-effort: callers swallow failures so a
 * push-registration hiccup never blocks the app. PD-free — only the opaque device token. */
export function registerPushToken(deviceToken: string, platform: PushPlatform): Promise<void> {
  return api<void>('/push/register', {
    method: 'POST',
    body: JSON.stringify({ device_token: deviceToken, platform }),
  });
}
