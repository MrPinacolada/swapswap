# Hero cards — «fill + clip» solution (archived, not active)

**Status:** отложено. Активен «outline»-вариант (карточки трассируют контур шмотки).
Этот файл хранит альтернативное решение на будущее — **может вернёмся**.

## Идея

Проблема: детальный силуэт одежды требует много точек для контура, но если карточки
сделать мелкими и многочисленными — они перестают читаться как фото-карточки. Два
требования (читаемая карточка vs строгий силуэт) физически конфликтуют при обводке контура.

**Решение разводит конфликт по двум слоям:**

1. **Заполнение (fill).** Карточки лежат ВНУТРИ силуэта одежды сплошной массой
   (jittered-grid, клиппированный в полигон шмотки). Карточки крупные и читаемые —
   это «одежда из одежды».
2. **Невидимая граница (clip).** Контур шмотки (resample → polygon) задаётся как
   `canvas.style.clipPath` и **режет край массы начисто** → силуэт строгий. Контур
   морфит между шмотками (футболка → платье → штаны → юбка → худи → пальто), карточки
   внутри плавно переформовываются.

Итог: крупные читаемые карточки + строгий, однозначно узнаваемый силуэт одежды.
Проверено: платье/штаны/футболка читаются чётко.

## Ключевые моменты реализации

- `fillPoly(cp, n)` — равномерное заполнение центрированного полигона ровно n точками
  (jittered grid, сортировка top→bottom для плавного морфа).
- `outlines = polysC.map(cp => resample(cp, OUTLINE_M))` — контуры для clip-маски.
- В `frame()`: интерполяция контура `outlines[from]→outlines[to]` по `ease(m)`, перевод
  world→canvas % (`(wx/halfW)*0.5+0.5`, `0.5-(wy/halfH)*0.5`), запись в `clipPath: polygon(...)`.
- Карточки рендерятся на `z=0` (иначе перспективный сдвиг ломает совпадение с clip-контуром).
- Параллакс `px*0.1` добавляется И к карточкам, И к контуру — чтобы маска ехала с массой.

## Полный код (cards.ts на момент архивации)

```ts
// WebGL hero — clothing-photo cards that fill a CLOTHING SILHOUETTE as a solid mass, while an
// invisible outline mask (clip-path) cuts the edge clean and morphs t-shirt → dress → pants →
// skirt → hoodie → coat. Big, readable cards + a strict garment shape.
// OGL (~10KB). Lazy, DPR-capped, pauses offscreen, static frame for reduced-motion.
import { Renderer, Camera, Transform, Program, Mesh, Plane, Texture } from 'ogl'

const N = 46
const ASPECT = 0.72
const BASE = 2.55
const HOLD = 0.75 // seconds a garment rests
const MORPH = 0.7 // seconds to reshape into the next garment
const OUTLINE_M = 32 // points in the clip outline

const vertex = /* glsl */ `
  attribute vec2 uv; attribute vec3 position;
  uniform mat4 modelViewMatrix; uniform mat4 projectionMatrix;
  varying vec2 vUv;
  void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }
`
const fragment = /* glsl */ `
  precision highp float;
  uniform sampler2D tMap; uniform vec2 uSize; uniform float uRadius; uniform float uReady;
  varying vec2 vUv;
  float rbox(vec2 p, vec2 b, float r){ vec2 q=abs(p)-b+r; return min(max(q.x,q.y),0.0)+length(max(q,0.0))-r; }
  void main(){
    vec2 p=(vUv-0.5)*uSize; float d=rbox(p,uSize*0.5,uRadius);
    float a=1.0-smoothstep(0.0,0.006,d); if(a<=0.001) discard;
    vec3 col=texture2D(tMap,vUv).rgb;
    float vig=smoothstep(1.0,0.5,length((vUv-0.5)*vec2(1.05,1.3))); col*=mix(0.84,1.0,vig);
    gl_FragColor=vec4(col, a*uReady);
  }
`

type P = [number, number]
const rnd = (a: number, b: number) => a + Math.random() * (b - a)

function polyArea(p: P[]): number {
  let a = 0
  for (let i = 0, j = p.length - 1; i < p.length; j = i++) a += (p[j][0] + p[i][0]) * (p[j][1] - p[i][1])
  return Math.abs(a) / 2
}
function inPoly(x: number, y: number, p: P[]): boolean {
  let inside = false
  for (let i = 0, j = p.length - 1; i < p.length; j = i++) {
    const xi = p[i][0], yi = p[i][1], xj = p[j][0], yj = p[j][1]
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside
  }
  return inside
}
function resample(poly: P[], n: number): P[] {
  const m = poly.length
  const cum = [0]
  for (let i = 1; i <= m; i++) {
    const a = poly[i - 1], b = poly[i % m]
    cum.push(cum[i - 1] + Math.hypot(b[0] - a[0], b[1] - a[1]))
  }
  const total = cum[m] || 1
  const out: P[] = []
  for (let k = 0; k < n; k++) {
    const target = (k / n) * total
    let i = 1
    while (i < m && cum[i] < target) i++
    const a = poly[i - 1], b = poly[i % m]
    const seg = cum[i] - cum[i - 1] || 1
    const f = (target - cum[i - 1]) / seg
    out.push([a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f])
  }
  return out
}
function scaleCenter(verts: P[], sx: number, sy: number): P[] {
  const U = BASE * 0.5
  const poly = verts.map(([x, y]) => [x * sx * U, y * sy * U] as P)
  let minx = Infinity, maxx = -Infinity, miny = Infinity, maxy = -Infinity
  for (const [x, y] of poly) {
    if (x < minx) minx = x
    if (x > maxx) maxx = x
    if (y < miny) miny = y
    if (y > maxy) maxy = y
  }
  const cx = (minx + maxx) / 2, cy = (miny + maxy) / 2
  return poly.map(([x, y]) => [x - cx, y - cy] as P)
}
function fillPoly(cp: P[], n: number): P[] {
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity
  for (const [x, y] of cp) {
    if (x < x0) x0 = x
    if (x > x1) x1 = x
    if (y < y0) y0 = y
    if (y > y1) y1 = y
  }
  const area = polyArea(cp)
  let pts: P[] = []
  let spacing = Math.sqrt(area / n) * 1.04
  for (let iter = 0; iter < 16; iter++) {
    pts = []
    for (let gy = y0 + spacing * 0.5; gy <= y1; gy += spacing) {
      for (let gx = x0 + spacing * 0.5; gx <= x1; gx += spacing) {
        const jx = gx + (Math.random() - 0.5) * spacing * 0.5
        const jy = gy + (Math.random() - 0.5) * spacing * 0.5
        if (inPoly(jx, jy, cp)) pts.push([jx, jy])
      }
    }
    if (pts.length >= n) break
    spacing *= 0.92
  }
  pts.sort((a, b) => b[1] - a[1] || a[0] - b[0])
  if (pts.length >= n) {
    const out: P[] = []
    for (let k = 0; k < n; k++) out.push(pts[Math.floor((k * pts.length) / n)])
    return out
  }
  while (pts.length < n) pts.push(pts.length ? pts[pts.length - 1] : ([0, 0] as P))
  return pts.slice(0, n)
}

const GARMENTS: { v: P[]; sx: number; sy: number }[] = [
  { v: [[-0.34, 0.86], [-0.52, 1.0], [-1.0, 0.56], [-0.72, 0.2], [-0.5, 0.4], [-0.46, -1.0], [0.46, -1.0], [0.5, 0.4], [0.72, 0.2], [1.0, 0.56], [0.52, 1.0], [0.34, 0.86], [0, 0.68]] as P[], sx: 1.9, sy: 1.45 },
  { v: [[0, 0.86], [-0.28, 1.0], [-0.46, 0.86], [-0.3, 0.54], [-0.22, 0.22], [-0.72, -1.0], [0.72, -1.0], [0.22, 0.22], [0.3, 0.54], [0.46, 0.86], [0.28, 1.0]] as P[], sx: 1.9, sy: 2.0 },
  { v: [[-0.5, 1.0], [-0.56, -1.0], [-0.18, -1.0], [0, 0.18], [0.18, -1.0], [0.56, -1.0], [0.5, 1.0]] as P[], sx: 1.5, sy: 2.0 },
  { v: [[-0.36, 1.0], [-0.78, -1.0], [0.78, -1.0], [0.36, 1.0]] as P[], sx: 1.7, sy: 1.55 },
  { v: [[0, 1.0], [-0.34, 0.82], [-0.52, 0.7], [-1.0, 0.38], [-0.72, 0.05], [-0.52, 0.26], [-0.5, -1.0], [0.5, -1.0], [0.52, 0.26], [0.72, 0.05], [1.0, 0.38], [0.52, 0.7], [0.34, 0.82]] as P[], sx: 1.75, sy: 1.7 },
  { v: [[-0.24, 0.82], [-0.5, 1.0], [-1.0, 0.4], [-0.7, 0.04], [-0.56, 0.28], [-0.56, -1.0], [0.56, -1.0], [0.56, 0.28], [0.7, 0.04], [1.0, 0.4], [0.5, 1.0], [0.24, 0.82], [0, 0.64]] as P[], sx: 1.7, sy: 2.0 },
]
const polysC = GARMENTS.map((g) => scaleCenter(g.v, g.sx, g.sy))
const fills = polysC.map((cp) => fillPoly(cp, N))
const outlines = polysC.map((cp) => resample(cp, OUTLINE_M))

export function createCards(canvas: HTMLCanvasElement, images: string[]) {
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const renderer = new Renderer({ canvas, alpha: true, dpr: Math.min(window.devicePixelRatio, 2), antialias: true })
  const gl = renderer.gl
  gl.clearColor(0, 0, 0, 0)
  const camera = new Camera(gl, { fov: 40 })
  camera.position.z = 6
  const scene = new Transform()
  const geometry = new Plane(gl)

  const cards = Array.from({ length: N }, (_, i) => {
    const texture = new Texture(gl, { generateMipmaps: false })
    const im = new Image()
    im.crossOrigin = 'anonymous'
    im.src = images[i % images.length]
    const program = new Program(gl, {
      vertex,
      fragment,
      transparent: true,
      depthTest: false,
      uniforms: { tMap: { value: texture }, uSize: { value: [ASPECT, 1] }, uRadius: { value: 0.08 }, uReady: { value: 0 } },
    })
    im.onload = () => {
      texture.image = im
      program.uniforms.uReady.value = 1
    }
    const mesh = new Mesh(gl, { geometry, program })
    mesh.setParent(scene)
    return {
      mesh,
      delay: Math.random() * 0.42,
      idleP: Math.random() * Math.PI * 2,
      idleA: rnd(0.02, 0.05),
      cardScale: rnd(0.94, 1.1),
    }
  })

  let fit = 1
  let cardSize = 0.5
  let offX = 0
  let offY = 0
  let halfWv = 1
  let halfHv = 1
  const container = canvas.parentElement ?? canvas
  const resize = () => {
    const rect = container.getBoundingClientRect()
    if (!rect.width || !rect.height) return
    renderer.setSize(rect.width, rect.height)
    canvas.style.width = '100%'
    canvas.style.height = '100%'
    const aspect = rect.width / rect.height
    camera.perspective({ aspect })
    const halfH = Math.tan((40 * Math.PI) / 180 / 2) * 6
    const halfW = halfH * aspect
    halfHv = halfH
    halfWv = halfW
    const wide = aspect > 1.15
    const SW = 2.42
    const SH = 2.55
    const WM = 0.3
    if (wide) {
      const bandHalfW = halfH * (Math.min(rect.width, 1440) / rect.height)
      fit = Math.min((bandHalfW * 0.5 - WM) / SW, (halfH * 0.78 - WM) / SH, 0.72)
      offX = bandHalfW * 0.46
      offY = halfH * 0.06
    } else {
      fit = Math.min((halfW * 0.94 - WM) / SW, (halfH * 0.74 - WM) / SH, 0.85)
      offX = 0
      offY = halfH * 0.04
    }
    fit = Math.max(0.18, fit)
    cardSize = 0.5 * (0.72 + 0.28 * fit)
  }
  resize()
  const ro = new ResizeObserver(resize)
  ro.observe(container)
  window.addEventListener('resize', resize)

  const ptr = { x: 0, y: 0 }
  const onMove = (e: PointerEvent) => {
    const r = canvas.getBoundingClientRect()
    ptr.x = ((e.clientX - r.left) / r.width) * 2 - 1
    ptr.y = ((e.clientY - r.top) / r.height) * 2 - 1
  }
  window.addEventListener('pointermove', onMove, { passive: true })

  const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)
  const start = performance.now()
  let px = 0
  let py = 0

  const frame = () => {
    const t = reduce ? 0.0 : (performance.now() - start) / 1000
    px += (ptr.x - px) * 0.05
    py += (ptr.y - py) * 0.05
    const period = HOLD + MORPH
    const cyc = Math.floor(t / period)
    const fromIdx = cyc % fills.length
    const toIdx = (cyc + 1) % fills.length
    const from = fills[fromIdx]
    const to = fills[toIdx]
    const local = t - cyc * period
    const m = local < HOLD ? 0 : (local - HOLD) / MORPH

    for (let i = 0; i < N; i++) {
      const c = cards[i]
      const p = ease(Math.max(0, Math.min(1, (m - c.delay) / (1 - 0.42))))
      const x = from[i][0] + (to[i][0] - from[i][0]) * p + Math.sin(t * 0.5 + c.idleP) * c.idleA
      const y = from[i][1] + (to[i][1] - from[i][1]) * p + Math.cos(t * 0.45 + c.idleP) * c.idleA
      c.mesh.position.set(x * fit + offX + px * 0.1, y * fit + offY - py * 0.07, 0)
      c.mesh.scale.set(ASPECT * cardSize * c.cardScale, cardSize * c.cardScale, 1)
      c.mesh.rotation.z = Math.sin(t * 0.3 + c.idleP) * 0.04 + px * 0.03
    }
    renderer.render({ scene, camera })

    const me = ease(Math.max(0, Math.min(1, m)))
    const oF = outlines[fromIdx]
    const oT = outlines[toIdx]
    let poly = ''
    for (let k = 0; k < OUTLINE_M; k++) {
      const ox = oF[k][0] + (oT[k][0] - oF[k][0]) * me
      const oy = oF[k][1] + (oT[k][1] - oF[k][1]) * me
      const wx = ox * fit + offX + px * 0.1
      const wy = oy * fit + offY - py * 0.07
      const sx = (wx / halfWv) * 0.5 + 0.5
      const sy = 0.5 - (wy / halfHv) * 0.5
      poly += (k ? ', ' : '') + (sx * 100).toFixed(2) + '% ' + (sy * 100).toFixed(2) + '%'
    }
    canvas.style.clipPath = `polygon(${poly})`
  }

  let raf = 0
  let running = false
  const loop = () => {
    frame()
    raf = requestAnimationFrame(loop)
  }
  const play = () => {
    if (running || reduce) return
    running = true
    loop()
  }
  const pause = () => {
    running = false
    cancelAnimationFrame(raf)
  }
  const io = new IntersectionObserver((es) => es.forEach((e) => (e.isIntersecting ? play() : pause())), { threshold: 0.01 })
  io.observe(canvas)

  if (reduce) {
    frame()
    const settle = [120, 400, 900, 1700].map((ms) => window.setTimeout(frame, ms))
    return {
      destroy() {
        settle.forEach(clearTimeout)
        io.disconnect()
        ro.disconnect()
        window.removeEventListener('resize', resize)
        window.removeEventListener('pointermove', onMove)
      },
    }
  }
  return {
    destroy() {
      pause()
      io.disconnect()
      ro.disconnect()
      window.removeEventListener('resize', resize)
      window.removeEventListener('pointermove', onMove)
      gl.getExtension('WEBGL_lose_context')?.loseContext()
    },
  }
}
```
