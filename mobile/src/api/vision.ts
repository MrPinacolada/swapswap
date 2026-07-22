import { apiForm } from './client';
import type { PhotoFile } from './items';

/** D-67 photo auto-detect result. A bare suggestion — each field independently nullable. */
export interface VisionDetection {
  group_key: string | null;
  title: string | null;
}

/**
 * D-67: stateless photo auto-detect → {group_key, title}. Best-effort and side-effect-free — the
 * caller applies EACH field only to an empty, user-untouched input (fill-only-if-empty) and swallows
 * every rejection. The server itself fails-to-empty (no trans-border consent / bad photo / kill-
 * switch → null fields; only the anti-abuse day quota rejects with 429), so a caught error is just
 * «no suggestion», visually identical to the feature being off.
 */
export function detectVision(photo: PhotoFile, flow: 'feed' | 'wardrobe'): Promise<VisionDetection> {
  const form = new FormData();
  form.append('flow', flow);
  // RN FormData accepts a {uri,name,type} file object; TS only knows Blob (same shape as items.ts).
  form.append('photo', { uri: photo.uri, name: photo.name, type: photo.type } as unknown as Blob);
  return apiForm<VisionDetection>('/vision/detect', form);
}
