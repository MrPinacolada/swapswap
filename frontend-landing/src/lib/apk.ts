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

/** QS-M11 (B-65): SHA-256 of the signed APK (hex), shown so a user can verify a sideloaded download
 *  wasn't tampered with in transit (Android only enforces signature continuity on later updates, not
 *  a pinned identity on the first install). Empty until the owner sets VITE_APK_SHA256 → block hides. */
export const APK_SHA256: string =
  (import.meta.env.VITE_APK_SHA256 as string | undefined)?.trim() || ''

/** QS-L25 (B-65): a real APK URL is configured. When false the download CTAs render disabled with an
 *  explanation instead of silently scrolling to top on the '#' fallback (a deploy-config misfire). */
export const APK_READY: boolean = APK_URL !== '#'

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
