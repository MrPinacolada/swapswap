// Minimal Markdown -> typed block list. Intentionally tiny: headings,
// paragraphs, unordered bullets, and inline **bold**. No HTML is produced
// here; the component renders these nodes through Vue text interpolation, so
// nothing from the document body is ever injected as raw markup (XSS-safe even
// though the source is our own trusted backend). No markdown library added.

export interface InlineText {
  text: string
  bold: boolean
}

export type MarkdownBlock =
  | { kind: 'heading'; level: 2 | 3 | 4; spans: InlineText[] }
  | { kind: 'paragraph'; spans: InlineText[] }
  | { kind: 'list'; items: InlineText[][] }

/** Split a single line into bold / plain spans on `**...**`. */
function parseInline(line: string): InlineText[] {
  const spans: InlineText[] = []
  const re = /\*\*([^*]+)\*\*/g
  let last = 0
  let m: RegExpExecArray | null
  while ((m = re.exec(line)) !== null) {
    if (m.index > last) spans.push({ text: line.slice(last, m.index), bold: false })
    spans.push({ text: m[1], bold: true })
    last = m.index + m[0].length
  }
  if (last < line.length) spans.push({ text: line.slice(last), bold: false })
  return spans.length ? spans : [{ text: line, bold: false }]
}

const HEADING = /^(#{2,4})\s+(.*)$/
const BULLET = /^\s*[-*]\s+(.*)$/

export function parseMarkdown(src: string): MarkdownBlock[] {
  const lines = src.replace(/\r\n/g, '\n').split('\n')
  const blocks: MarkdownBlock[] = []

  let para: string[] = []
  let bullets: InlineText[][] = []

  const flushPara = () => {
    if (para.length) {
      blocks.push({ kind: 'paragraph', spans: parseInline(para.join(' ').trim()) })
      para = []
    }
  }
  const flushList = () => {
    if (bullets.length) {
      blocks.push({ kind: 'list', items: bullets })
      bullets = []
    }
  }

  for (const raw of lines) {
    const line = raw.trimEnd()

    if (line.trim() === '') {
      flushPara()
      flushList()
      continue
    }

    const h = HEADING.exec(line)
    if (h) {
      flushPara()
      flushList()
      const level = Math.min(h[1].length, 4) as 2 | 3 | 4
      blocks.push({ kind: 'heading', level, spans: parseInline(h[2].trim()) })
      continue
    }

    const b = BULLET.exec(line)
    if (b) {
      flushPara()
      bullets.push(parseInline(b[1].trim()))
      continue
    }

    // h1 (`# ...`) collapses to the document title in the modal header, so
    // treat a leading single-hash line as a normal paragraph if it slips in.
    flushList()
    para.push(line.replace(/^#\s+/, ''))
  }

  flushPara()
  flushList()
  return blocks
}
