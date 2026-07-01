import { Image } from 'expo-image';
import type { ComponentProps } from 'react';

type ImgStyle = ComponentProps<typeof Image>['style'];
type ContentFit = ComponentProps<typeof Image>['contentFit'];

interface Props {
  uri: string | null | undefined;
  style?: ImgStyle;
  contentFit?: ContentFit;
  /** Optional blurhash/thumbhash placeholder (backend-provided — Phase 2). */
  blurhash?: string | null;
  /** Stable key so expo-image recycles the view in lists/decks instead of remounting. */
  recyclingKey?: string;
}

/**
 * B-14: the app's image primitive over `expo-image`. Memory + disk cache (survives relaunch),
 * fast native decode, recyclable views, and a soft fade-in — the Tinder-grade replacement for RN
 * `Image` on the photo-heavy surfaces (feed, saved). `prefetchImages` warms the SAME disk cache
 * ahead of display, so a swipe / tap-through never waits on the network.
 */
export function Img({ uri, style, contentFit = 'cover', blurhash, recyclingKey }: Props) {
  return (
    <Image
      source={uri ? { uri } : null}
      style={style}
      contentFit={contentFit}
      cachePolicy="memory-disk"
      transition={180}
      recyclingKey={recyclingKey}
      placeholder={blurhash ? { blurhash } : null}
    />
  );
}

/** Warm the memory+disk cache for a batch of URLs (de-duped, falsy-filtered). Fire-and-forget. */
export function prefetchImages(uris: (string | null | undefined)[]): void {
  const list = uris.filter((u): u is string => Boolean(u));
  if (list.length) void Image.prefetch(list, { cachePolicy: 'memory-disk' });
}
