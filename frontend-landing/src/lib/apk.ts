// APK distribution config, read from Vite env so the owner wires the signed-APK
// URL and version/build at deploy without touching code. The landing is APK-only
// at alpha (no app-store badges), so the download buttons point straight here.

/** Direct URL of the signed APK. Fallback '#' keeps the page building before the
 *  owner has a build to host (the button stays inert rather than 404-ing). */
export const APK_URL: string =
  (import.meta.env.VITE_APK_URL as string | undefined)?.trim() || '#'

/** Display version, e.g. «1.0». */
export const APK_VERSION: string =
  (import.meta.env.VITE_APK_VERSION as string | undefined)?.trim() || '1.0'

/** Display build date string. «—» reads as "not set yet" rather than a broken date. */
export const APK_BUILD_DATE: string =
  (import.meta.env.VITE_APK_BUILD_DATE as string | undefined)?.trim() || '—'

/** True when the page was opened from an in-app "new version" prompt
 *  (`?from=update`). Read once from the URL, no router needed. */
export function isUpdateVisit(): boolean {
  if (typeof window === 'undefined') return false
  try {
    return new URLSearchParams(window.location.search).get('from') === 'update'
  } catch {
    return false
  }
}
