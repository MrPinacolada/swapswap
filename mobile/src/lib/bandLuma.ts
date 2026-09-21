/**
 * Средняя яркость НИЖНЕЙ ПОЛОСЫ фото, вытянутая из blurhash'а.
 *
 * ЗАЧЕМ (owner 2026-09-10). Карточка ленты печатает заголовок и чипы поверх самого кадра, белым, и
 * на светлых фото белый текст пропадает — а светлых в ленте половина: вещи снимают на простыне, на
 * подоконнике, на листе бумаги. Одну тему подписи на все карточки поэтому не выбрать: её решают по
 * конкретному кадру, и решать надо ДО того, как фото скачается.
 *
 * ПОЧЕМУ ИЗ BLURHASH. Он уже приезжает вместе с вещью (`FeedItemRead.photo_blurhashes`, D-64;
 * считается на бэке в `backend/app/services/images.py`) — яркость известна ровно тогда, когда
 * рисуется плейсхолдер: без сети, без чтения пикселей, без новой npm-зависимости. А декодер —
 * публичный алгоритм (base83 + косинусный базис, github.com/woltapp/blurhash), написан здесь
 * руками: тянуть пакет ради тридцати строк незачем. Ничего не бросаем: битый хэш → null.
 *
 * ГДЕ ИМЕННО СМОТРИМ (калибровка ux-гейта, doors-card-spec §3). Область — это прямоугольник
 * `x ∈ [xFrom, xTo] × y ∈ [yFrom, yTo]`; по умолчанию низ кадра слева, потому что заголовок лежит
 * там. Одной темы на всю карточку не хватает, и это не дубль вызовов, а разные куски фотографии:
 *
 *   - заголовок и чипы — левые 70% нижней полосы;
 *   - пилюля «Подробнее» — ПРАВЫЕ 30% той же полосы (`xFrom = 0.7`). Кадр «светлая стена слева,
 *     чёрная рубашка справа» разводит их в разные стороны, и общая тема печатала ink-пилюлю
 *     поверх чёрного: «…добнее ›» (симулятор 2026-09-10, кадр 16);
 *   - сегмент-бар и бейдж «Примерить» — верхние 16% (`yFrom = 0, yTo = 0.16`): там фотография
 *     своя, и на светлом кадре белые точки исчезают ровно так же, как белый заголовок.
 *
 * ПОРОГ `THEME_THRESHOLD` = 0.42 (симулятор 2026-09-10, живые фото сида). Яркость перцептивная
 * (Rec.709 в линейном пространстве): белая бумага даёт 1.0, серый #808080 — всего 0.22. Сначала
 * порог стоял на 0.55 по рассуждению «спорную зону 0.45–0.55 отдаём тёмной теме, белый с тенью
 * ошибается мягче». На реальных кадрах это не подтвердилось: стойка светлых рубашек меряется
 * 0.445 и в тёмной теме НЕЧИТАЕМА, а ink на средне-ярком фоне остаётся разборчивым. Асимметрия
 * обратная предполагавшейся — белое по яркому проваливается сильнее, чем тёмное по среднему, —
 * поэтому спорная зона 0.42–0.55 теперь уходит в `light`.
 */

const B83 = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz#$%*+,-.:;=?@[]^_{|}~';
const COLS = 6; // сэмплов по горизонтали
const ROWS = 3; // сэмплов по вертикали внутри полосы
/** Число из base83-подстроки; −1, если попался чужой символ (валидация и разбор в один проход). */
function decode83(hash: string, from: number, to: number): number {
  let value = 0;
  for (let i = from; i < to; i++) {
    const digit = B83.indexOf(hash.charAt(i));
    if (digit < 0) return -1;
    value = value * 83 + digit;
  }
  return value;
}
/** sRGB-байт → линейная величина: усреднять яркость можно только в линейном пространстве. */
const sRGBToLinear = (byte: number, v = byte / 255): number =>
  v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
/** Обратно: линейная величина 0..1 → sRGB-байт. Нужен цвету фолбэка стекла (`blurhashBandColor`). */
const linearToSRGB = (v: number): number => {
  const c = Math.min(Math.max(v, 0), 1);
  return Math.round(255 * (c <= 0.0031308 ? c * 12.92 : 1.055 * Math.pow(c, 1 / 2.4) - 0.055));
};
// signPow(x, 2) из спеки blurhash: знак сохраняем, модуль возводим в квадрат.
const signPow2 = (x: number): number => (x < 0 ? -x * x : x * x);

/** Разобранный хэш: сетка компонент и их коэффициенты в линейном пространстве, плоско:
 *  `(j * numX + i) * 3 + канал`. */
interface DecodedHash {
  numX: number;
  numY: number;
  colors: Float64Array;
}

/** Разбор blurhash в коэффициенты. null — битый/чужой формат; исключений нет. */
function decodeBlurhash(blurhash: string | null | undefined): DecodedHash | null {
  const hash = blurhash ?? '';
  if (hash.length < 6) return null;
  const flag = decode83(hash, 0, 1);
  if (flag < 0) return null;
  const numX = (flag % 9) + 1;
  const numY = Math.floor(flag / 9) + 1;
  const count = numX * numY;
  // 1 (размер) + 1 (maxAC) + 4 (DC) + 2 на каждый AC. Длина «почти совпала» — это чужой формат.
  if (hash.length !== 4 + 2 * count) return null;
  const quantMaxAc = decode83(hash, 1, 2);
  const dc = decode83(hash, 2, 6);
  if (quantMaxAc < 0 || dc < 0) return null;
  const maxAc = (quantMaxAc + 1) / 166;
  const colors = new Float64Array(count * 3);
  for (let c = 0; c < 3; c++) colors[c] = sRGBToLinear((dc >> (16 - c * 8)) & 255);
  for (let k = 1; k < count; k++) {
    const v = decode83(hash, 4 + k * 2, 6 + k * 2);
    if (v < 0) return null;
    colors[k * 3] = signPow2((Math.floor(v / 361) - 9) / 9) * maxAc;
    colors[k * 3 + 1] = signPow2(((Math.floor(v / 19) % 19) - 9) / 9) * maxAc;
    colors[k * 3 + 2] = signPow2(((v % 19) - 9) / 9) * maxAc;
  }
  return { numX, numY, colors };
}

/**
 * Обход сетки сэмплов COLS×ROWS внутри области x ∈ [xFrom, xTo] × y ∈ [yFrom, yTo]: на каждый
 * сэмпл — линейные r, g, b (не клампнутые). Сетка — центры ячеек, чтобы не липнуть к краям кадра.
 */
function sampleRegion(
  d: DecodedHash,
  yFrom: number,
  xTo: number,
  yTo: number,
  xFrom: number,
  visit: (r: number, g: number, b: number) => void,
): void {
  const top = Math.min(Math.max(yFrom, 0), 1);
  // Нижняя граница: та же защита от вырожденной полосы, что и справа. `yTo` ниже `yFrom` — это
  // опечатка вызова, а не «пустая область»: схлопываем в тонкую полоску у `top`, не в ноль.
  const bottom = Math.min(Math.max(yTo, top + 0.05), 1);
  // Горизонтальные границы — та же защита от вырожденной области, что и по вертикали.
  const left = Math.min(Math.max(xFrom, 0), 1);
  const right = Math.min(Math.max(xTo, left + 0.05), 1);
  const { numX, numY, colors } = d;
  for (let row = 0; row < ROWS; row++) {
    const y = top + ((row + 0.5) / ROWS) * (bottom - top);
    for (let col = 0; col < COLS; col++) {
      const x = left + ((col * 2 + 1) / (COLS * 2)) * (right - left);
      let r = 0, g = 0, b = 0; // копим в линейном пространстве, а не в sRGB
      for (let j = 0; j < numY; j++) {
        const cosY = Math.cos(Math.PI * y * j);
        for (let i = 0; i < numX; i++) {
          const basis = cosY * Math.cos(Math.PI * x * i);
          const at = (j * numX + i) * 3;
          r += (colors[at] ?? 0) * basis;
          g += (colors[at + 1] ?? 0) * basis;
          b += (colors[at + 2] ?? 0) * basis;
        }
      }
      visit(r, g, b);
    }
  }
}

/** Mean relative luminance (0..1, sRGB → linear → Rec.709) of the region x ∈ [xFrom, xTo],
 *  y ∈ [yFrom, yTo] of the image described by `blurhash`. Returns null for a malformed/empty hash.
 *  Pure, allocation-light. */
export function blurhashBandLuma(
  blurhash: string | null | undefined,
  yFrom = 0.62,
  xTo = 0.7,
  yTo = 1,
  xFrom = 0,
): number | null {
  const d = decodeBlurhash(blurhash);
  if (!d) return null;
  let total = 0;
  sampleRegion(d, yFrom, xTo, yTo, xFrom, (r, g, b) => {
    total += Math.min(Math.max(0.2126 * r + 0.7152 * g + 0.0722 * b, 0), 1);
  });
  return total / (COLS * ROWS);
}

/**
 * Средний цвет той же области — sRGB-байты `[r, g, b]`. Усреднение в линейном пространстве, как
 * у яркости; null для битого хэша. Нужен фолбэку стекла карточки (D-0.20, `lib/glassBand`): у
 * вещи без серверной полосы низ фото заменяет заливка его же цветом.
 */
export function blurhashBandColor(
  blurhash: string | null | undefined,
  yFrom = 0.8,
  xTo = 1,
  yTo = 1,
  xFrom = 0,
): [number, number, number] | null {
  const d = decodeBlurhash(blurhash);
  if (!d) return null;
  let r = 0, g = 0, b = 0;
  sampleRegion(d, yFrom, xTo, yTo, xFrom, (sr, sg, sb) => {
    r += Math.min(Math.max(sr, 0), 1);
    g += Math.min(Math.max(sg, 0), 1);
    b += Math.min(Math.max(sb, 0), 1);
  });
  const n = COLS * ROWS;
  return [linearToSRGB(r / n), linearToSRGB(g / n), linearToSRGB(b / n)];
}

/** Порог светлой темы. 0.42 — см. «ПОРОГ» в шапке: измерено по кадрам сида, а не выведено из
 *  рассуждения. Спорная зона 0.42–0.55 уходит в `light`: белое по яркому проваливается сильнее. */
export const THEME_THRESHOLD = 0.42;

/** Band theme for text over the photo's bottom band. Threshold chosen so that typical flat-lays on
 *  white/light paper get the light theme with ink text; dark/colored photos keep white text. */
export type BandTheme = 'dark' | 'light';
export function bandThemeFor(luma: number | null, threshold = THEME_THRESHOLD): BandTheme {
  // null (хэша нет / битый) — это «не знаем», а не «светло»: белый по тёмной подложке безопаснее.
  return luma !== null && luma >= threshold ? 'light' : 'dark';
}
