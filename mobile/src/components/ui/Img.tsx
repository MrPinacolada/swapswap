import { Image } from 'expo-image';
import type { ComponentProps } from 'react';

type ImgStyle = ComponentProps<typeof Image>['style'];
type ContentFit = ComponentProps<typeof Image>['contentFit'];
type ContentPosition = ComponentProps<typeof Image>['contentPosition'];

interface Props {
  uri: string | null | undefined;
  style?: ImgStyle;
  contentFit?: ContentFit;
  /** D-66 Ателье: у cutout-плиток вещь «стоит» на земле → 'bottom center'. Default — center. */
  contentPosition?: ContentPosition;
  /** Optional blurhash/thumbhash placeholder (backend-provided — Phase 2). */
  blurhash?: string | null;
  /** Stable key so expo-image recycles the view in lists/decks instead of remounting. */
  recyclingKey?: string;
  /** D-64 perf: "high" для фото верхней карточки деки — качается раньше соседей по очереди. */
  priority?: 'low' | 'normal' | 'high';
  /** Что на картинке — словами. Нужно там, где изображение НЕСЁТ смысл, а не украшает: без него
   *  скринридер молчит, и человек теряет ровно то, ради чего картинка стоит (примеры «так / не
   *  так» в инструкции к фото модели). Пусто — картинка декоративная и прячется от озвучки. */
  accessibilityLabel?: string;
  /** Кадр реально отрисован. Нужен там, где до появления картинки нельзя снимать лоадер:
   *  ссылка приходит раньше пикселей, и без этого сигнала экран показывает ПРЕДЫДУЩЕЕ фото. */
  onLoad?: () => void;
}

/**
 * B-14: the app's image primitive over `expo-image`. Memory + disk cache (survives relaunch),
 * fast native decode, recyclable views, and a soft fade-in — the Tinder-grade replacement for RN
 * `Image` on the photo-heavy surfaces (feed, saved). `prefetchImages` warms the SAME disk cache
 * ahead of display, so a swipe / tap-through never waits on the network.
 */
export function Img({
  uri,
  style,
  contentFit = 'cover',
  contentPosition,
  blurhash,
  recyclingKey,
  priority,
  onLoad,
  accessibilityLabel,
}: Props) {
  // Presigned-ссылки (аватары/чат/примерка) меняют query-подпись при каждой выдаче — без
  // стабильного cacheKey диск-кэш считает их «новыми» и перекачивает. Ключ = URL без query:
  // объектные ключи S3 неизменяемые (opaque UUID), так что кэшировать по пути безопасно.
  // Для публичных URL без query поведение не меняется (ключ совпадает с uri).
  return (
    <Image
      source={uri ? { uri, cacheKey: uri.split('?')[0] } : null}
      style={style}
      contentFit={contentFit}
      contentPosition={contentPosition}
      cachePolicy="memory-disk"
      transition={180}
      recyclingKey={recyclingKey}
      priority={priority}
      placeholder={blurhash ? { blurhash } : null}
      onLoad={onLoad ? () => onLoad() : undefined}
      // Без подписи картинка объявляется декоративной и прячется от озвучки: иначе скринридер
      // читает «изображение» на каждом кадре ленты и делает её непроходимой.
      accessible={accessibilityLabel != null}
      accessibilityLabel={accessibilityLabel}
      accessibilityRole={accessibilityLabel != null ? 'image' : undefined}
    />
  );
}

/** Warm the memory+disk cache for a batch of URLs (de-duped, falsy-filtered). Fire-and-forget. */
export function prefetchImages(uris: (string | null | undefined)[]): void {
  const list = uris.filter((u): u is string => Boolean(u));
  if (list.length) void Image.prefetch(list, { cachePolicy: 'memory-disk' });
}
