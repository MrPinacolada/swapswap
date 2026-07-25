import { api } from './client';

/** Mirrors backend models/enums.FeedbackKind. */
export type FeedbackKind = 'BUG' | 'WISH' | 'OTHER';

/** D-72: «Написать нам» — submit a bug/wish. 201 → {id}. 429 feedback_quota_exceeded on flood;
 * 422 on empty/too-long text (surfaced as ApiClientError). app_version/platform are diagnostic. */
export function submitFeedback(input: {
  kind: FeedbackKind;
  text: string;
  appVersion?: string;
  platform?: 'IOS' | 'ANDROID';
}): Promise<{ id: number }> {
  return api<{ id: number }>('/feedback', {
    method: 'POST',
    body: JSON.stringify({
      kind: input.kind,
      text: input.text,
      app_version: input.appVersion,
      platform: input.platform,
    }),
  });
}
