import manifest from '../assets/art/art.json'

/**
 * Иллюстрации главной: манифест пишет tools/make_art.py, файлы лежат рядом в src/assets/art/.
 *
 * Через import.meta.glob, а не по импорту на файл: у каждой картинки по 5–9 вариантов
 * (AVIF/WebP на каждую ширину, JPEG-фолбэк, мобильный кроп), и ручной список разъехался бы с
 * манифестом на первой же перегенерации. Vite хэширует каждый файл, и nginx отдаёт /assets/
 * с кэшем на год.
 */
export type ArtName = keyof typeof manifest

interface ArtEntry {
  w: number
  h: number
  widths: number[]
  jpg: number
  sizes: string
  lqip: string
  color: string
  mobile?: { media: string; w: number; h: number }
}

export interface ArtSources {
  w: number
  h: number
  sizes: string
  avif: string
  webp: string
  jpg: string
  lqip: string
  color: string
  mobile: { media: string; avif: string; webp: string } | null
}

const ART = manifest as Record<ArtName, ArtEntry>

const files = import.meta.glob<string>('../assets/art/*.{avif,webp,jpg}', {
  eager: true,
  query: '?url',
  import: 'default',
})

function url(file: string): string {
  const u = files[`../assets/art/${file}`]
  // Громко, а не пустой картинкой: файл пропадает только если манифест и папка разъехались.
  if (!u) throw new Error(`art: нет ${file}, перегенерируй tools/make_art.py`)
  return u
}

export function artSources(name: ArtName): ArtSources {
  const a = ART[name]
  const set = (ext: string) => a.widths.map((w) => `${url(`${name}-${w}.${ext}`)} ${w}w`).join(', ')
  return {
    w: a.w,
    h: a.h,
    sizes: a.sizes,
    avif: set('avif'),
    webp: set('webp'),
    jpg: url(`${name}-${a.jpg}.jpg`),
    lqip: a.lqip,
    color: a.color,
    mobile: a.mobile
      ? { media: a.mobile.media, avif: url(`${name}-m.avif`), webp: url(`${name}-m.webp`) }
      : null,
  }
}
