/**
 * «Живое небо» за датой рождения (холст `OnbStars`; владелец 19.10 выбрал это направление из трёх:
 * «бэкграунд не цепляет, нету ВАУ»). Слои снизу вверх:
 *
 * - глубина — вертикальный градиент от почти чёрного индиго к сливовому горизонту;
 * - туманность — три радиальных пятна (роза, фиолет, сине-бирюзовый), медленно плывут и дышат,
 *   на пересечениях светлеют (`mixBlendMode: 'screen'`);
 * - звёзды в три слоя глубины: дальние светящиеся точки, средние искры ✦ с созвездиями (Ковш и
 *   Кассиопея), ближние крупные искры. Наклон телефона сдвигает слои по-разному — параллакс от
 *   датчика поворота (`useAnimatedSensor`, без разрешений); без датчика (симулятор) небо плывёт само;
 * - падающие звёзды с золотым хвостом: первая на входе, дальше раз в 5–9 с.
 *
 * На входе небо «загорается»: туманность, затем слои звёзд по очереди. Без SVG и Skia — только
 * View, градиенты RN и Reanimated. «Уменьшение движения» — статичное небо без метеоров и параллакса.
 */
import { type ReactNode, useEffect } from 'react';
import { StyleSheet, useWindowDimensions, View } from 'react-native';
import Animated, {
  Easing,
  interpolate,
  SensorType,
  useAnimatedSensor,
  useAnimatedStyle,
  useFrameCallback,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withTiming,
} from 'react-native-reanimated';
import type { SharedValue } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { NIGHT } from './Wheel';

// ── Данные неба (считаются один раз при загрузке модуля, не в рендере) ─────────────────────────

/** Детерминированный генератор: небо одинаковое при каждом показе, без `Math.random` в рендере. */
function mulberry32(seed: number) {
  let a = seed;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Дальние звёзды: доли ширины и высоты, радиус, яркость. */
const FAR: readonly (readonly [number, number, number, number])[] = (() => {
  const rnd = mulberry32(19102026);
  return Array.from({ length: 46 }, () => [rnd(), rnd(), 0.6 + rnd() * 0.7, 0.25 + rnd() * 0.45] as const);
})();

/** Искра: доли экрана, размер глифа, яркость. */
type Spark = readonly [fx: number, fy: number, size: number, opacity: number];

/** Средние искры — по краям и в просветах между блоками экрана. */
const MID: readonly Spark[] = [
  [0.53, 0.076, 10, 0.9],
  [0.76, 0.123, 7, 0.7],
  [0.96, 0.355, 8, 0.8],
  [0.04, 0.535, 7, 0.7],
  [0.97, 0.628, 6, 0.7],
  [0.25, 0.972, 7, 0.7],
  [0.08, 0.2, 6, 0.6],
  [0.9, 0.48, 6, 0.6],
];

/** Ближние — крупные и редкие, со свечением. */
const NEAR: readonly Spark[] = [
  [0.88, 0.045, 15, 0.95],
  [0.06, 0.4, 13, 0.85],
  [0.77, 0.981, 14, 0.9],
];

type Pt = readonly [x: number, y: number, size: number];
type Figure = { stars: readonly Pt[]; edges: readonly (readonly [number, number])[] };

/** Ковш Большой Медведицы: ручка Бенетнаш → Мицар → Алиот → Мегрец, ковш Мегрец → Фекда → Мерак →
 *  Дубхе → Мегрец. Рамка 156×54. */
const DIPPER: Figure = {
  stars: [
    [0, 12, 9],
    [34, 0, 10],
    [62, 6, 9],
    [92, 16, 7],
    [100, 46, 9],
    [150, 54, 10],
    [154, 20, 11],
  ],
  edges: [
    [0, 1],
    [1, 2],
    [2, 3],
    [3, 4],
    [4, 5],
    [5, 6],
    [6, 3],
  ],
};

/** Кассиопея — W из пяти звёзд, рамка 100×40. */
const CASSIOPEIA: Figure = {
  stars: [
    [0, 8, 9],
    [24, 38, 10],
    [50, 18, 11],
    [76, 40, 9],
    [100, 0, 10],
  ],
  edges: [
    [0, 1],
    [1, 2],
    [2, 3],
    [3, 4],
  ],
};

/** Откуда стартуют метеоры (доли экрана) — по кругу; летят вниз-влево. */
const METEOR_SPOTS: readonly (readonly [number, number])[] = [
  [0.86, 0.06],
  [0.98, 0.24],
  [0.62, 0.03],
  [0.94, 0.4],
];
const METEOR_ANGLE = (152 * Math.PI) / 180;
const METEOR_RUN = 300;
const METEOR_LEN = 120;

/** Наибольший сдвиг слоя при наклоне, px: дальнее почти стоит, ближнее уходит заметно. */
const DEPTH = { far: 6, mid: 14, near: 26 } as const;

// ── Небо ────────────────────────────────────────────────────────────────────────────────────────

/** `quiet` — поверх неба список знаков: созвездия гаснут, чтобы не просвечивать сквозь строки. */
export function NightSky({ quiet = false }: { quiet?: boolean }) {
  const { width, height } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const reduce = useReducedMotion();
  const tilt = useTilt(!reduce);

  // Часы неба: «загорание» на входе и медленное течение, когда датчика нет.
  const born = useSharedValue(reduce ? 1 : 0);
  const drift = useSharedValue(0.5);
  useEffect(() => {
    if (reduce) return;
    born.set(withTiming(1, { duration: 2200, easing: Easing.out(Easing.cubic) }));
    drift.set(withRepeat(withTiming(1, { duration: 26000, easing: Easing.inOut(Easing.sin) }), -1, true));
  }, [born, drift, reduce]);

  const shown = useSharedValue(quiet ? 0 : 1);
  useEffect(() => {
    shown.set(withTiming(quiet ? 0 : 1, { duration: reduce ? 0 : 300 }));
  }, [quiet, reduce, shown]);
  const figuresStyle = useAnimatedStyle(() => ({ opacity: shown.get() }));

  // Свободная полоса над «Готово» (кнопка 56 + отступ 16 + безопасная зона снизу).
  const zoneBottom = height - insets.bottom - 16 - 56 - 22;

  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      <View style={[StyleSheet.absoluteFill, styles.depth]} />
      <Nebula width={width} height={height} born={born} drift={drift} reduce={reduce} />

      <Layer depth={DEPTH.far} tilt={tilt} drift={drift} born={born} from={0.05}>
        {FAR.map(([fx, fy, r, o], i) => (
          <View
            key={i}
            style={[
              styles.dot,
              { left: fx * width - r, top: fy * height - r, width: r * 2, height: r * 2, borderRadius: r, opacity: o },
            ]}
          />
        ))}
      </Layer>

      <Layer depth={DEPTH.mid} tilt={tilt} drift={drift} born={born} from={0.25}>
        <Animated.View style={[StyleSheet.absoluteFill, figuresStyle]}>
          <Constellation figure={DIPPER} left={30 * (width / 390)} top={zoneBottom - 64} delay={900} reduce={reduce} />
          <Constellation
            figure={CASSIOPEIA}
            left={width - 30 * (width / 390) - 100}
            top={zoneBottom - 126}
            delay={1900}
            reduce={reduce}
          />
        </Animated.View>
        {MID.map(([fx, fy, size, o], i) => (
          <Sparkle key={i} x={fx * width} y={fy * height} size={size} base={o} seed={i} reduce={reduce} />
        ))}
      </Layer>

      <Layer depth={DEPTH.near} tilt={tilt} drift={drift} born={born} from={0.45}>
        {NEAR.map(([fx, fy, size, o], i) => (
          <Sparkle key={i} x={fx * width} y={fy * height} size={size} base={o} seed={i + 20} glow reduce={reduce} />
        ))}
      </Layer>

      {reduce ? null : <Meteor width={width} height={height} />}
    </View>
  );
}

// ── Наклон телефона → параллакс ─────────────────────────────────────────────────────────────────

/** Сглаженный наклон в [-1, 1] по двум осям. Нулевой наклон — как человек держит телефон сейчас:
 *  база медленно подтягивается к текущему положению, и небо мягко возвращается в центр. */
function useTilt(active: boolean) {
  const sensor = useAnimatedSensor(SensorType.ROTATION, { interval: 'auto' });
  const x = useSharedValue(0);
  const y = useSharedValue(0);
  const basePitch = useSharedValue(0);
  const baseRoll = useSharedValue(0);
  const ready = useSharedValue(false);

  useFrameCallback(() => {
    const { pitch, roll } = sensor.sensor.get();
    if (pitch === 0 && roll === 0) return; // данных нет (симулятор, датчик недоступен)
    if (!ready.get()) {
      basePitch.set(pitch);
      baseRoll.set(roll);
      ready.set(true);
    }
    basePitch.set(basePitch.get() + (pitch - basePitch.get()) * 0.004);
    baseRoll.set(baseRoll.get() + (roll - baseRoll.get()) * 0.004);
    const tx = Math.max(-1, Math.min(1, (roll - baseRoll.get()) / 0.35));
    const ty = Math.max(-1, Math.min(1, (pitch - basePitch.get()) / 0.35));
    x.set(x.get() + (tx - x.get()) * 0.09);
    y.set(y.get() + (ty - y.get()) * 0.09);
  }, active);

  return { x, y };
}

function Layer({
  depth,
  tilt,
  drift,
  born,
  from,
  children,
}: {
  depth: number;
  tilt: { x: SharedValue<number>; y: SharedValue<number> };
  drift: SharedValue<number>;
  born: SharedValue<number>;
  /** С какой доли «загорания» слой проявляется: дальние раньше, ближние позже. */
  from: number;
  children: ReactNode;
}) {
  const style = useAnimatedStyle(() => ({
    opacity: interpolate(born.get(), [from, from + 0.4], [0, 1], 'clamp'),
    transform: [
      { translateX: -tilt.x.get() * depth + (drift.get() - 0.5) * depth * 0.9 },
      { translateY: -tilt.y.get() * depth },
    ],
  }));
  return <Animated.View style={[StyleSheet.absoluteFill, style]}>{children}</Animated.View>;
}

// ── Туманность ──────────────────────────────────────────────────────────────────────────────────

function Nebula({
  width,
  height,
  born,
  drift,
  reduce,
}: {
  width: number;
  height: number;
  born: SharedValue<number>;
  drift: SharedValue<number>;
  reduce: boolean;
}) {
  return (
    <>
      <Cloud
        size={width * 1.35}
        left={width * 0.25}
        top={-height * 0.12}
        tint="rgba(215,64,107,0.30)"
        born={born}
        drift={drift}
        swing={[-26, 18]}
        breath={11000}
        reduce={reduce}
      />
      <Cloud
        size={width * 1.5}
        left={-width * 0.7}
        top={height * 0.22}
        tint="rgba(112,82,206,0.34)"
        born={born}
        drift={drift}
        swing={[30, -14]}
        breath={14000}
        reduce={reduce}
      />
      <Cloud
        size={width * 1.25}
        left={width * 0.35}
        top={height * 0.62}
        tint="rgba(56,128,168,0.24)"
        born={born}
        drift={drift}
        swing={[-20, -22]}
        breath={17000}
        reduce={reduce}
      />
    </>
  );
}

function Cloud({
  size,
  left,
  top,
  tint,
  born,
  drift,
  swing,
  breath,
  reduce,
}: {
  size: number;
  left: number;
  top: number;
  tint: string;
  born: SharedValue<number>;
  drift: SharedValue<number>;
  /** Куда пятно уплывает за полпериода течения, px. */
  swing: readonly [number, number];
  /** Период «дыхания» (масштаб и яркость), мс. */
  breath: number;
  reduce: boolean;
}) {
  const pulse = useSharedValue(0);
  useEffect(() => {
    if (reduce) return;
    pulse.set(withRepeat(withTiming(1, { duration: breath, easing: Easing.inOut(Easing.sin) }), -1, true));
  }, [breath, pulse, reduce]);

  const style = useAnimatedStyle(() => {
    const d = drift.get() - 0.5;
    const b = born.get();
    return {
      opacity: interpolate(b, [0, 0.6], [0, 1], 'clamp') * (0.75 + 0.25 * pulse.get()),
      transform: [
        { translateX: d * swing[0] * 2 },
        { translateY: d * swing[1] * 2 },
        { scale: interpolate(b, [0, 1], [1.15, 1], 'clamp') * (0.94 + 0.08 * pulse.get()) },
      ],
    };
  });
  return (
    <Animated.View
      style={[
        styles.cloud,
        {
          left,
          top,
          width: size,
          height: size,
          experimental_backgroundImage: `radial-gradient(circle closest-side, ${tint}, rgba(0,0,0,0))`,
        },
        style,
      ]}
    />
  );
}

// ── Созвездия и искры ───────────────────────────────────────────────────────────────────────────

function Constellation({
  figure,
  left,
  top,
  delay,
  reduce,
}: {
  figure: Figure;
  left: number;
  top: number;
  delay: number;
  reduce: boolean;
}) {
  return (
    <View style={[styles.figure, { left, top }]}>
      {figure.edges.map(([a, b], k) => {
        const [x1, y1] = figure.stars[a] as Pt;
        const [x2, y2] = figure.stars[b] as Pt;
        return <Segment key={k} x1={x1} y1={y1} x2={x2} y2={y2} delay={delay + k * 240} reduce={reduce} />;
      })}
      {figure.stars.map(([x, y, size], i) => (
        <Sparkle key={i} x={x} y={y} size={size} base={0.95} seed={i + delay / 100} glow reduce={reduce} />
      ))}
    </View>
  );
}

function Sparkle({
  x,
  y,
  size,
  base,
  seed,
  glow = false,
  reduce,
}: {
  x: number;
  y: number;
  size: number;
  base: number;
  seed: number;
  glow?: boolean;
  reduce: boolean;
}) {
  const t = useSharedValue(1);
  useEffect(() => {
    if (reduce) return;
    // Свой ритм у каждой искры: полупериод 0,9–1,8 с, сдвиг старта до 2 с.
    const half = 900 + ((seed * 337) % 900);
    t.set(
      withDelay(
        (seed * 523) % 2000,
        withRepeat(
          withSequence(
            withTiming(0, { duration: half, easing: Easing.inOut(Easing.quad) }),
            withTiming(1, { duration: half, easing: Easing.inOut(Easing.quad) }),
          ),
          -1,
        ),
      ),
    );
  }, [reduce, seed, t]);

  const style = useAnimatedStyle(() => ({
    opacity: base * (0.35 + 0.65 * t.get()),
    transform: [{ scale: 0.7 + 0.3 * t.get() }],
  }));
  const box = size * 1.6;
  return (
    <Animated.Text
      style={[
        styles.spark,
        glow && styles.sparkGlow,
        { left: x - box / 2, top: y - box / 2, width: box, height: box, fontSize: size, lineHeight: box },
        style,
      ]}
      allowFontScaling={false}
    >
      ✦
    </Animated.Text>
  );
}

function Segment({
  x1,
  y1,
  x2,
  y2,
  delay,
  reduce,
}: {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  delay: number;
  reduce: boolean;
}) {
  const len = Math.hypot(x2 - x1, y2 - y1);
  const angle = Math.atan2(y2 - y1, x2 - x1);
  const drawn = useSharedValue(reduce ? 1 : 0);
  useEffect(() => {
    if (reduce) return;
    // Созвездие прорисовывается после «загорания» неба, отрезок за отрезком.
    drawn.set(withDelay(delay, withTiming(1, { duration: 320, easing: Easing.out(Easing.quad) })));
  }, [delay, drawn, reduce]);

  const style = useAnimatedStyle(() => ({
    transform: [{ rotate: `${angle}rad` }, { scaleX: drawn.get() }],
  }));
  return <Animated.View style={[styles.line, { left: x1, top: y1, width: len }, style]} />;
}

// ── Падающая звезда ─────────────────────────────────────────────────────────────────────────────

function Meteor({ width, height }: { width: number; height: number }) {
  const sx = useSharedValue(0);
  const sy = useSharedValue(0);
  const p = useSharedValue(1);

  useEffect(() => {
    let n = 0;
    let timer: ReturnType<typeof setTimeout>;
    const launch = () => {
      const [fx, fy] = METEOR_SPOTS[n % METEOR_SPOTS.length] as readonly [number, number];
      n += 1;
      sx.set(fx * width);
      sy.set(fy * height);
      p.set(0);
      p.set(withTiming(1, { duration: 1150, easing: Easing.out(Easing.cubic) }));
      timer = setTimeout(launch, 5200 + (n % 3) * 1900);
    };
    // Первая — вскоре после входа: это и есть момент «вау».
    timer = setTimeout(launch, 1500);
    return () => clearTimeout(timer);
  }, [height, p, sx, sy, width]);

  const style = useAnimatedStyle(() => {
    const k = p.get();
    return {
      opacity: interpolate(k, [0, 0.1, 0.65, 1], [0, 1, 1, 0], 'clamp'),
      transform: [
        { translateX: sx.get() + Math.cos(METEOR_ANGLE) * METEOR_RUN * k },
        { translateY: sy.get() + Math.sin(METEOR_ANGLE) * METEOR_RUN * k },
        { rotate: `${METEOR_ANGLE}rad` },
        { scaleX: interpolate(k, [0, 0.3, 1], [0.15, 1, 0.5], 'clamp') },
      ],
    };
  });
  return (
    <Animated.View style={[styles.meteor, style]}>
      <View style={styles.meteorHead} />
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  depth: {
    experimental_backgroundImage: `linear-gradient(180deg, #0E0D22 0%, ${NIGHT.bg} 48%, #2A1C3E 100%)`,
  },
  cloud: { position: 'absolute', mixBlendMode: 'screen' },
  dot: {
    position: 'absolute',
    backgroundColor: '#F6EEDB',
    boxShadow: '0 0 3px 0.5px rgba(246,238,219,0.6)',
  },
  figure: { position: 'absolute', width: 160, height: 60 },
  spark: { position: 'absolute', textAlign: 'center', color: NIGHT.gold },
  sparkGlow: {
    textShadowColor: 'rgba(232,217,181,0.9)',
    textShadowOffset: { width: 0, height: 0 },
    textShadowRadius: 6,
  },
  line: {
    position: 'absolute',
    height: 1,
    backgroundColor: 'rgba(205,196,236,0.45)',
    transformOrigin: 'left center',
  },
  // Хвост: от прозрачного к золоту, голова впереди по ходу полёта (+x после поворота).
  meteor: {
    position: 'absolute',
    left: -METEOR_LEN / 2,
    top: -1,
    width: METEOR_LEN,
    height: 2,
    borderRadius: 1,
    transformOrigin: 'right center',
    experimental_backgroundImage: 'linear-gradient(90deg, rgba(232,217,181,0), rgba(246,238,219,0.95))',
  },
  meteorHead: {
    position: 'absolute',
    right: -1,
    top: -1,
    width: 4,
    height: 4,
    borderRadius: 2,
    backgroundColor: '#FFF8EA',
    boxShadow: '0 0 8px 3px rgba(246,238,219,0.85)',
  },
});
