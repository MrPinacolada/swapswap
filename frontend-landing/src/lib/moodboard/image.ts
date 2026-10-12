/**
 * Сжатие фото на телефоне перед загрузкой: длинная сторона до 1600, JPEG.
 *
 * Зачем на клиенте, если бэк всё равно ужмёт: снимок с камеры весит 4–12 МБ, и гонять его по
 * мобильной сети ради того, чтобы сервер выбросил 90 % пикселей, значит минуту ожидания на
 * каждом слоте. Перекодирование через canvas заодно сбрасывает EXIF вместе с GPS ещё до
 * отправки (бэк чистит его ещё раз, спека §5).
 *
 * Поворот. `<img>` и `drawImage` в актуальных браузерах применяют ориентацию из EXIF сами
 * (`image-orientation: from-image` по умолчанию: Chrome 81+, Safari 13.1+, Firefox 77+), поэтому
 * пиксели на холсте уже стоят как надо, и снимок не ляжет на бок.
 */
export const MAX_SIDE = 1600
const QUALITY = 0.86

export class ImageDecodeError extends Error {
  constructor() {
    super('decode')
    this.name = 'ImageDecodeError'
  }
}

function loadImage(file: Blob): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const img = new Image()
    img.decoding = 'async'
    img.onload = () => {
      URL.revokeObjectURL(url)
      resolve(img)
    }
    img.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new ImageDecodeError())
    }
    img.src = url
  })
}

export async function compressImage(file: Blob): Promise<{ blob: Blob; width: number; height: number }> {
  const img = await loadImage(file)
  const w0 = img.naturalWidth
  const h0 = img.naturalHeight
  if (!w0 || !h0) throw new ImageDecodeError()
  const scale = Math.min(1, MAX_SIDE / Math.max(w0, h0))
  const width = Math.max(1, Math.round(w0 * scale))
  const height = Math.max(1, Math.round(h0 * scale))
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new ImageDecodeError()
  // PNG с прозрачностью: без подложки прозрачное станет чёрным в JPEG.
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, width, height)
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(img, 0, 0, width, height)
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/jpeg', QUALITY))
  // Отпускаем память холста сразу: на старых iPhone лимит на все холсты страницы невелик.
  canvas.width = 0
  canvas.height = 0
  if (!blob) throw new ImageDecodeError()
  return { blob, width, height }
}

/**
 * Подгрузить картинку заранее (следующая доска направления), если сеть не экономная: на
 * «экономии трафика» и 2G человек платит за то, что может и не увидеть. Ждём простоя, чтобы не
 * отнимать канал у текущей доски.
 */
export function preloadImage(src: string): void {
  const conn = (navigator as Navigator & { connection?: { saveData?: boolean; effectiveType?: string } })
    .connection
  if (conn?.saveData || /2g/.test(conn?.effectiveType ?? '')) return
  const run = () => {
    const img = new Image()
    img.decoding = 'async'
    img.src = src
  }
  // Вызов через `window.`: оторванный от window requestIdleCallback в Chrome бросает Illegal
  // invocation. В Safari его нет, там таймер.
  if ('requestIdleCallback' in window) window.requestIdleCallback(run)
  else setTimeout(run, 400)
}
