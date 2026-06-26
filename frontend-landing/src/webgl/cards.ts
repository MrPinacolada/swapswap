// WebGL hero — clothing-photo cards that fly together and trace a CLOTHING SILHOUETTE outline
// (t-shirt, dress, pants, skirt, hoodie, coat), hold, then reshape into the next, on a loop.
// (Alt "fill + clip" approach is archived in docs/hero-cards-fill-clip-solution.md.)
// OGL (~10KB). Lazy, DPR-capped, pauses offscreen, static frame for reduced-motion.
import { Renderer, Camera, Transform, Program, Mesh, Plane, Texture } from 'ogl'

const N = 100
const ASPECT = 0.72
const BASE = 2.55
const HOLD = 0.55 // seconds a garment rests
const MORPH = 0.7 // seconds to reshape into the next garment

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

// Resample a closed outline to N evenly-spaced points (by arc length).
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

// Trace a clothing silhouette: scale normalized verts (×BASE/2), centre the bbox, resample to N
// points along the OUTLINE so the cards distribute around the garment's perimeter.
function poly(verts: P[], sx: number, sy: number, n: number): P[] {
  const U = BASE * 0.5
  const pts = verts.map(([x, y]) => [x * sx * U, y * sy * U] as P)
  let minx = Infinity, maxx = -Infinity, miny = Infinity, maxy = -Infinity
  for (const [x, y] of pts) {
    if (x < minx) minx = x
    if (x > maxx) maxx = x
    if (y < miny) miny = y
    if (y > maxy) maxy = y
  }
  const cx = (minx + maxx) / 2, cy = (miny + maxy) / 2
  return resample(pts.map(([x, y]) => [x - cx, y - cy] as P), n)
}

// Bag — wide body + a tall narrow handle arch on top.
const bag = (n: number): P[] =>
  poly(
    [
      [-0.92, -0.85], [-1.0, -0.1], [-0.9, 0.12], [-0.34, 0.12], [-0.34, 0.5],
      [-0.18, 0.82], [0, 0.9], [0.18, 0.82], [0.34, 0.5], [0.34, 0.12],
      [0.9, 0.12], [1.0, -0.1], [0.92, -0.85],
    ] as P[],
    1.45, 1.75, n,
  )

// Hanger — wide shoulder triangle + a hook curl on top.
const hanger = (n: number): P[] =>
  poly(
    [
      [-1.0, -0.32], [1.0, -0.32], [0.08, 0.34], [0.06, 0.52], [0.26, 0.66],
      [0.16, 0.86], [-0.06, 0.82], [-0.12, 0.6], [-0.04, 0.5], [-0.08, 0.34],
    ] as P[],
    1.9, 2.3, n,
  )

// Sweater — body + long angled sleeves + crew-neck dip.
const sweater = (n: number): P[] =>
  poly(
    [
      [-0.28, 0.84], [-0.5, 1.0], [-1.0, 0.52], [-0.98, 0.12], [-0.6, 0.18],
      [-0.56, -1.0], [0.56, -1.0], [0.6, 0.18], [0.98, 0.12], [1.0, 0.52],
      [0.5, 1.0], [0.28, 0.84], [0, 0.7],
    ] as P[],
    1.85, 1.6, n,
  )

// Dress — fitted strappy bodice + flared skirt (hourglass).
const dress = (n: number): P[] =>
  poly(
    [
      [0, 0.86], [-0.28, 1.0], [-0.46, 0.86], [-0.3, 0.54], [-0.22, 0.22],
      [-0.72, -1.0], [0.72, -1.0], [0.22, 0.22], [0.3, 0.54], [0.46, 0.86], [0.28, 1.0],
    ] as P[],
    1.9, 2.0, n,
  )

// Sneaker — left-facing side profile: toe, vamp, ankle-opening notch, heel, sole.
const sneaker = (n: number): P[] =>
  poly(
    [
      [-1.0, -0.4], [-0.96, -0.02], [-0.62, 0.1], [-0.2, 0.12], [0.12, 0.42],
      [0.22, 0.28], [0.42, 0.5], [0.52, 0.08], [0.6, -0.18], [0.66, -0.4],
    ] as P[],
    2.1, 2.8, n,
  )

export function createCards(canvas: HTMLCanvasElement, images: string[]) {
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const renderer = new Renderer({ canvas, alpha: true, dpr: Math.min(window.devicePixelRatio, 2), antialias: true })
  const gl = renderer.gl
  gl.clearColor(0, 0, 0, 0)
  const camera = new Camera(gl, { fov: 40 })
  camera.position.z = 6
  const scene = new Transform()
  const geometry = new Plane(gl)

  const shapes: P[][] = [bag(N), hanger(N), sweater(N), dress(N), sneaker(N)]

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
      uniforms: { tMap: { value: texture }, uSize: { value: [ASPECT, 1] }, uRadius: { value: 0.1 }, uReady: { value: 0 } },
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
      swipe: Math.random() < 0.5 ? -1 : 1,
      idleP: Math.random() * Math.PI * 2,
      idleA: rnd(0.012, 0.032),
      z: rnd(-0.35, 0.35),
      cardScale: rnd(0.92, 1.12),
    }
  })

  let fit = 1
  let cardSize = 0.4
  let offX = 0
  let offY = 0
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
    const wide = aspect > 1.15
    // SW/SH = widest/tallest garment half-extents (t-shirt sleeves / dress-pants-coat length),
    // EW bakes the swipe-swing overshoot, WM = card-half + parallax slack.
    const SW = 2.42
    const SH = 2.55
    const EW = SW + 0.3
    const WM = 0.22
    if (wide) {
      // Garment locked to a centred content band, pushed right of the wordmark with a gap.
      const bandHalfW = halfH * (Math.min(rect.width, 1440) / rect.height)
      fit = Math.min((bandHalfW * 0.52 - WM) / EW, (halfH * 0.78 - WM) / SH, 0.7)
      offX = bandHalfW * 0.45
      offY = halfH * 0.12
    } else {
      // mobile: centred upper band, on the wordmark, above the lower-left copy
      fit = Math.min((halfW * 0.92 - WM) / EW, (halfH * 0.7 - WM) / SH, 0.85)
      offX = 0
      offY = halfH * 0.08
    }
    fit = Math.max(0.18, fit)
    cardSize = 0.28 * (0.72 + 0.28 * fit) // ×2 cards, smaller → a finer/crisper outline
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
    const from = shapes[cyc % shapes.length]
    const to = shapes[(cyc + 1) % shapes.length]
    const local = t - cyc * period
    const m = local < HOLD ? 0 : (local - HOLD) / MORPH

    for (let i = 0; i < N; i++) {
      const c = cards[i]
      const p = ease(Math.max(0, Math.min(1, (m - c.delay) / (1 - 0.42))))
      const fx = from[i][0]
      const fy = from[i][1]
      const tx = to[i][0]
      const ty = to[i][1]
      let x = fx + (tx - fx) * p
      let y = fy + (ty - fy) * p
      const swing = Math.sin(p * Math.PI)
      x += swing * 0.3 * c.swipe // swipe arc across
      const idle = Math.sin(t * 0.6 + c.idleP) * c.idleA
      x += idle
      y += Math.cos(t * 0.5 + c.idleP) * c.idleA
      c.mesh.position.set(x * fit + offX + px * 0.12, y * fit + offY - py * 0.08, c.z)
      c.mesh.scale.set(ASPECT * cardSize * c.cardScale, cardSize * c.cardScale, 1)
      c.mesh.rotation.z = (tx - fx) * 0.06 * swing + idle * 0.3 + px * 0.05
      c.mesh.rotation.y = px * 0.18
    }
    renderer.render({ scene, camera })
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
