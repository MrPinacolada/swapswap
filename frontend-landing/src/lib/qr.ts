/**
 * Генератор QR-кода — байтовый режим, уровень коррекции M, версии 1–10.
 *
 * ПОЧЕМУ СВОЙ, А НЕ БИБЛИОТЕКА. Два QR на лендинге (`QrGetCode.vue`) статичны, и они лежат
 * готовыми SVG-ассетами — ровно чтобы не тащить OSS-зависимость ради двух неизменных ссылок.
 * У реферальной страницы код РАЗНЫЙ на каждую ссылку (`/i/<token>`), заранее его не сгенерить,
 * а новая зависимость на лендинге — это гейт `license-engineer` (HARD RULE #1) ради ~200 строк
 * школьной арифметики. Здесь эти строки и лежат.
 *
 * Границы намеренные: только байтовый режим (URL с токеном), только уровень M (стандартный
 * компромисс «плотность/устойчивость»), только версии 1–10 — это до 213 байт, а наша ссылка
 * ~33 символа. Длиннее — бросаем, а не молча рисуем мусор.
 *
 * Сверено с эталоном: сгенерированные матрицы читаются декодером OpenCV (см. отчёт агента).
 */

// ── GF(256), примитивный полином 0x11D ───────────────────────────────────────────────────────
const EXP = new Uint8Array(512)
const LOG = new Uint8Array(256)
{
  let x = 1
  for (let i = 0; i < 255; i++) {
    EXP[i] = x
    LOG[x] = i
    x <<= 1
    if (x & 0x100) x ^= 0x11d
  }
  for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255]
}

function gfMul(a: number, b: number): number {
  if (a === 0 || b === 0) return 0
  return EXP[LOG[a] + LOG[b]]
}

function polyMul(a: number[], b: number[]): number[] {
  const out = new Array<number>(a.length + b.length - 1).fill(0)
  for (let i = 0; i < a.length; i++)
    for (let j = 0; j < b.length; j++) out[i + j] ^= gfMul(a[i], b[j])
  return out
}

/** Порождающий полином кода Рида — Соломона степени `degree`. */
function generatorPoly(degree: number): number[] {
  let g = [1]
  for (let i = 0; i < degree; i++) g = polyMul(g, [1, EXP[i]])
  return g
}

/** Остаток от деления — он же проверочные байты блока. */
function eccBytes(data: number[], ecLen: number): number[] {
  const gen = generatorPoly(ecLen)
  const res = data.concat(new Array<number>(ecLen).fill(0))
  for (let i = 0; i < data.length; i++) {
    const factor = res[i]
    if (factor === 0) continue
    for (let j = 0; j < gen.length; j++) res[i + j] ^= gfMul(gen[j], factor)
  }
  return res.slice(data.length)
}

// ── Таблицы версий (уровень M) ───────────────────────────────────────────────────────────────
/** [байт коррекции на блок, блоков группы 1, данных в блоке группы 1, блоков группы 2, данных]. */
const EC_TABLE_M: Record<number, [number, number, number, number, number]> = {
  1: [10, 1, 16, 0, 0],
  2: [16, 1, 28, 0, 0],
  3: [26, 1, 44, 0, 0],
  4: [18, 2, 32, 0, 0],
  5: [24, 2, 43, 0, 0],
  6: [16, 4, 27, 0, 0],
  7: [18, 4, 31, 0, 0],
  8: [22, 2, 38, 2, 39],
  9: [22, 3, 36, 2, 37],
  10: [26, 4, 43, 1, 44],
}

/** Центры выравнивающих узоров по версиям (координата 6 — на линии таймингов). */
const ALIGN_CENTERS: Record<number, number[]> = {
  1: [],
  2: [6, 18],
  3: [6, 22],
  4: [6, 26],
  5: [6, 30],
  6: [6, 34],
  7: [6, 22, 38],
  8: [6, 24, 42],
  9: [6, 26, 46],
  10: [6, 28, 50],
}

const MAX_VERSION = 10

function dataCodewords(version: number): number {
  const [, b1, d1, b2, d2] = EC_TABLE_M[version]
  return b1 * d1 + b2 * d2
}

/** Бит `i` числа (0 — младший). */
function bit(value: number, i: number): boolean {
  return ((value >>> i) & 1) !== 0
}

// ── Матрица ──────────────────────────────────────────────────────────────────────────────────
type Grid = boolean[][]

function makeGrid(size: number, fill = false): Grid {
  return Array.from({ length: size }, () => new Array<boolean>(size).fill(fill))
}

/**
 * Матрица QR для строки: `true` — тёмный модуль. Без зоны тишины (её рисует потребитель).
 *
 * @throws если строка не помещается в версию 10 уровня M (213 байт UTF-8).
 */
export function qrMatrix(text: string): Grid {
  const bytes = Array.from(new TextEncoder().encode(text))

  // Версия — минимальная, куда влезают данные вместе со служебными полями.
  let version = 0
  for (let v = 1; v <= MAX_VERSION; v++) {
    const countBits = v < 10 ? 8 : 16
    if (bytes.length * 8 + 4 + countBits <= dataCodewords(v) * 8) {
      version = v
      break
    }
  }
  if (version === 0) throw new Error('QR: строка длиннее версии 10 уровня M')

  const size = version * 4 + 17
  const modules = makeGrid(size)
  const reserved = makeGrid(size) // служебные модули — данные их не трогают, маска тоже

  const setFn = (row: number, col: number, dark: boolean): void => {
    if (row < 0 || row >= size || col < 0 || col >= size) return
    modules[row][col] = dark
    reserved[row][col] = true
  }

  // Тайминги — ПЕРВЫМИ: они идут через всю строку и колонку, и поисковые узоры ниже
  // намеренно затирают их края. В обратном порядке тайминги съедают углы поисковых узоров,
  // и код перестаёт детектиться вообще (проверено декодером).
  for (let i = 0; i < size; i++) {
    setFn(6, i, i % 2 === 0)
    setFn(i, 6, i % 2 === 0)
  }

  // Поисковые узоры + разделители (кольцо «расстояние 4» — это и есть разделитель).
  for (const [cr, cc] of [
    [3, 3],
    [3, size - 4],
    [size - 4, 3],
  ]) {
    for (let dr = -4; dr <= 4; dr++)
      for (let dc = -4; dc <= 4; dc++) {
        const dist = Math.max(Math.abs(dr), Math.abs(dc))
        setFn(cr + dr, cc + dc, dist !== 2 && dist !== 4)
      }
  }

  // Выравнивающие узоры — во всех пересечениях центров, кроме занятых поисковыми.
  const centers = ALIGN_CENTERS[version]
  for (let i = 0; i < centers.length; i++)
    for (let j = 0; j < centers.length; j++) {
      const last = centers.length - 1
      if ((i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0)) continue
      for (let dr = -2; dr <= 2; dr++)
        for (let dc = -2; dc <= 2; dc++)
          setFn(centers[i] + dr, centers[j] + dc, Math.max(Math.abs(dr), Math.abs(dc)) !== 1)
    }

  // Резервируем поля формата и версии (значения впишем после выбора маски).
  const reserveFormat = (): void => {
    for (let i = 0; i <= 5; i++) setFn(i, 8, false)
    setFn(7, 8, false)
    setFn(8, 8, false)
    setFn(8, 7, false)
    for (let i = 9; i < 15; i++) setFn(8, 14 - i, false)
    for (let i = 0; i < 8; i++) setFn(8, size - 1 - i, false)
    for (let i = 8; i < 15; i++) setFn(size - 15 + i, 8, false)
    setFn(size - 8, 8, true) // всегда тёмный модуль
  }
  reserveFormat()

  if (version >= 7) {
    let rem = version
    for (let i = 0; i < 12; i++) rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25)
    const bits = (version << 12) | rem
    for (let i = 0; i < 18; i++) {
      const b = bit(bits, i)
      const a = size - 11 + (i % 3)
      const c = Math.floor(i / 3)
      setFn(c, a, b)
      setFn(a, c, b)
    }
  }

  // ── Данные: поток бит → кодовые слова → блоки → перемешивание ──────────────────────────────
  const total = dataCodewords(version)
  const bits: boolean[] = []
  const push = (value: number, len: number): void => {
    for (let i = len - 1; i >= 0; i--) bits.push(bit(value, i))
  }
  push(0b0100, 4) // байтовый режим
  push(bytes.length, version < 10 ? 8 : 16)
  for (const b of bytes) push(b, 8)
  for (let i = 0; i < 4 && bits.length < total * 8; i++) bits.push(false) // терминатор
  while (bits.length % 8 !== 0) bits.push(false)

  const codewords: number[] = []
  for (let i = 0; i < bits.length; i += 8) {
    let byte = 0
    for (let j = 0; j < 8; j++) byte = (byte << 1) | (bits[i + j] ? 1 : 0)
    codewords.push(byte)
  }
  for (let i = 0; codewords.length < total; i++) codewords.push(i % 2 === 0 ? 0xec : 0x11)

  const [ecLen, b1, d1, b2, d2] = EC_TABLE_M[version]
  const dataBlocks: number[][] = []
  const ecBlocks: number[][] = []
  let offset = 0
  for (let i = 0; i < b1 + b2; i++) {
    const len = i < b1 ? d1 : d2
    const block = codewords.slice(offset, offset + len)
    offset += len
    dataBlocks.push(block)
    ecBlocks.push(eccBytes(block, ecLen))
  }

  const stream: number[] = []
  const maxData = Math.max(d1, d2)
  for (let i = 0; i < maxData; i++)
    for (const block of dataBlocks) if (i < block.length) stream.push(block[i])
  for (let i = 0; i < ecLen; i++) for (const block of ecBlocks) stream.push(block[i])

  // Змейка справа налево парами колонок, вверх-вниз; колонка таймингов (6) пропускается.
  let bitIndex = 0
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5
    for (let vert = 0; vert < size; vert++) {
      for (let j = 0; j < 2; j++) {
        const col = right - j
        const upward = ((right + 1) & 2) === 0
        const row = upward ? size - 1 - vert : vert
        if (reserved[row][col] || bitIndex >= stream.length * 8) continue
        modules[row][col] = bit(stream[bitIndex >>> 3], 7 - (bitIndex & 7))
        bitIndex++
      }
    }
  }

  // ── Маска: пробуем все восемь, оставляем с наименьшим штрафом ───────────────────────────────
  const maskFn = (mask: number, row: number, col: number): boolean => {
    switch (mask) {
      case 0:
        return (row + col) % 2 === 0
      case 1:
        return row % 2 === 0
      case 2:
        return col % 3 === 0
      case 3:
        return (row + col) % 3 === 0
      case 4:
        return (Math.floor(row / 2) + Math.floor(col / 3)) % 2 === 0
      case 5:
        return ((row * col) % 2) + ((row * col) % 3) === 0
      case 6:
        return (((row * col) % 2) + ((row * col) % 3)) % 2 === 0
      default:
        return ((((row + col) % 2) + ((row * col) % 3)) % 2) === 0
    }
  }

  const applyMask = (mask: number): void => {
    for (let row = 0; row < size; row++)
      for (let col = 0; col < size; col++)
        if (!reserved[row][col] && maskFn(mask, row, col)) modules[row][col] = !modules[row][col]
  }

  const drawFormat = (mask: number): void => {
    const data = (0b00 << 3) | mask // 00 — уровень коррекции M
    let rem = data
    for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >>> 9) * 0x537)
    const bitsF = ((data << 10) | rem) ^ 0x5412
    for (let i = 0; i <= 5; i++) setFn(i, 8, bit(bitsF, i))
    setFn(7, 8, bit(bitsF, 6))
    setFn(8, 8, bit(bitsF, 7))
    setFn(8, 7, bit(bitsF, 8))
    for (let i = 9; i < 15; i++) setFn(8, 14 - i, bit(bitsF, i))
    for (let i = 0; i < 8; i++) setFn(8, size - 1 - i, bit(bitsF, i))
    for (let i = 8; i < 15; i++) setFn(size - 15 + i, 8, bit(bitsF, i))
    setFn(size - 8, 8, true)
  }

  let bestMask = 0
  let bestPenalty = Infinity
  for (let mask = 0; mask < 8; mask++) {
    applyMask(mask)
    drawFormat(mask)
    const p = penalty(modules, size)
    if (p < bestPenalty) {
      bestPenalty = p
      bestMask = mask
    }
    applyMask(mask) // XOR обратим — возвращаем матрицу в исходное состояние
  }
  applyMask(bestMask)
  drawFormat(bestMask)

  return modules
}

/** Штраф за «плохую» картинку (ISO/IEC 18004, четыре правила). Меньше — лучше. */
function penalty(m: Grid, size: number): number {
  let score = 0

  // Правило 1: длинные одноцветные серии по строкам и колонкам.
  for (let a = 0; a < size; a++) {
    for (const horizontal of [true, false]) {
      let run = 1
      for (let b = 1; b < size; b++) {
        const prev = horizontal ? m[a][b - 1] : m[b - 1][a]
        const cur = horizontal ? m[a][b] : m[b][a]
        if (cur === prev) {
          run++
          if (run === 5) score += 3
          else if (run > 5) score += 1
        } else run = 1
      }
    }
  }

  // Правило 2: одноцветные блоки 2×2.
  for (let row = 0; row < size - 1; row++)
    for (let col = 0; col < size - 1; col++) {
      const v = m[row][col]
      if (v === m[row][col + 1] && v === m[row + 1][col] && v === m[row + 1][col + 1]) score += 3
    }

  // Правило 3: узор 1:1:3:1:1 с полем — путается с поисковым.
  const P1 = [true, false, true, true, true, false, true, false, false, false, false]
  const P2 = [false, false, false, false, true, false, true, true, true, false, true]
  const matches = (get: (i: number) => boolean, start: number, pattern: boolean[]): boolean => {
    for (let i = 0; i < pattern.length; i++) if (get(start + i) !== pattern[i]) return false
    return true
  }
  for (let a = 0; a < size; a++) {
    for (const horizontal of [true, false]) {
      const get = (i: number): boolean => (horizontal ? m[a][i] : m[i][a])
      for (let start = 0; start + 11 <= size; start++) {
        if (matches(get, start, P1)) score += 40
        if (matches(get, start, P2)) score += 40
      }
    }
  }

  // Правило 4: перекос доли тёмных модулей от 50%.
  let dark = 0
  for (let row = 0; row < size; row++) for (let col = 0; col < size; col++) if (m[row][col]) dark++
  const totalModules = size * size
  const k = Math.floor((Math.abs(dark * 2 - totalModules) * 10) / totalModules)
  score += k * 10

  return score
}

/**
 * SVG-разметка QR-кода. Модули красятся `currentColor`, фон прозрачный — ровно как у статичных
 * ассетов в `QrGetCode.vue`: и цвет модулей, и светлая подложка зоны тишины приходят из CSS
 * (токены), а не хардкодятся в файле.
 */
export function qrSvg(text: string, quietZone = 4): string {
  const m = qrMatrix(text)
  const size = m.length
  const dim = size + quietZone * 2
  const parts: string[] = []
  // Одна серия тёмных модулей в строке — один прямоугольник: разметка втрое короче, чем
  // «прямоугольник на модуль», и не тормозит парсер на большом коде.
  for (let row = 0; row < size; row++) {
    let col = 0
    while (col < size) {
      if (!m[row][col]) {
        col++
        continue
      }
      let end = col
      while (end < size && m[row][end]) end++
      parts.push(
        `<rect x="${col + quietZone}" y="${row + quietZone}" width="${end - col}" height="1"/>`,
      )
      col = end
    }
  }
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${dim} ${dim}" ` +
    `shape-rendering="crispEdges" role="presentation" focusable="false">` +
    `<g fill="currentColor">${parts.join('')}</g>` +
    `</svg>`
  )
}
