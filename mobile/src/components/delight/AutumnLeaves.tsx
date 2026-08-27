import { memo, useCallback, useEffect, useState } from 'react';
import { StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import Animated, {
  Easing,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';

/**
 * Сезонный делайт (owner 2026-08-27, прототип): на каждый жест из точки касания срываются
 * кленовые листья и, покачиваясь, падают за нижний край экрана.
 *
 * Архитектура из трёх частей, чтобы НИЧЕГО не перехватывать и не тормозить:
 * · `burstLeavesAt(x, y)` — модульный триггер; его зовёт onTouchStart корневой обёртки App.tsx.
 *   RN доставляет touch-события и предкам, поэтому слушатель ВИДИТ каждый жест, не отбирая его
 *   у кнопок, свайпов и шторок.
 * · `AutumnLeavesOverlay` — absolute-слой с `pointerEvents="none"`: рисует и никогда не ловит.
 * · Каждый лист — самостоятельная Reanimated-анимация на UI-потоке (JS-поток свайпов не
 *   трогается); по завершении лист снимает себя сам.
 *
 * Предохранители: троттлинг всплесков (жесты в скролле сыпятся десятками в секунду), кап живых
 * листьев (перф деки), reduce-motion — не рисуем вовсе. Эмодзи 🍁 вместо своего SVG сознательно:
 * настоящий примитив без новой зависимости и без «перерисовки клёна по памяти».
 *
 * Рамки — решение владельца (2026-08-27, вместо флага):
 * · живёт ровно ОДИН день — 1 сентября (ежегодно: осень возвращается, код не трогаем;
 *   в остальные 364 дня модуль — пара сравнений на жест и ноль рендера);
 * · дозировка — каждый ВТОРОЙ жест: листопад остаётся событием, не обоями.
 */

const BURST_THROTTLE_MS = 280; // повторные тапы; сам пан управляется шагом по расстоянию
const LEAVES_PER_BURST = 4;
// «Кисточка» (owner 2026-08-27): на пане листья рождаются не по времени, а по ПУТИ пальца —
// каждый пройденный шаг оставляет лист, и след повторяет жест, как мазок.
const BRUSH_STEP_PX = 26;
const BRUSH_MIN_INTERVAL_MS = 30; // страховка от шквала move-событий на одном месте
const MAX_LIVE_LEAVES = 32; // потолок одновременных анимаций — дека важнее листопада

interface Leaf {
  id: number;
  x: number;
  y: number;
  size: number;
  drift: number; // амплитуда покачивания, px
  sway: number; // сколько полуволн за падение
  bias: number; // горизонтальный снос за всё падение, px
  spin: number; // итоговый поворот, deg
  duration: number;
  delay: number;
}

type Listener = (x: number, y: number, count: number) => void;
let listener: Listener | null = null;
let lastBurstAt = 0;
let brushX = 0;
let brushY = 0;
let lastBrushAt = 0;

// Окно жизни: 1 сентября. Проверка кешируется на минуту — жесты сыпятся десятками в секунду,
// свежий Date на каждый — мусор в куче ради ответа, который меняется дважды в год.
let dayCheckedAt = 0;
let dayActive = false;
function isLeafDay(now: number): boolean {
  if (now - dayCheckedAt > 60_000) {
    const d = new Date(now);
    dayActive = d.getMonth() === 8 && d.getDate() === 1; // сентябрь = 8 (0-based)
    dayCheckedAt = now;
  }
  return dayActive;
}

// Дозировка «каждый второй жест»: чётность считается по СТАРТАМ касаний; заряженный жест несёт
// и всплеск, и всю свою кисточку, незаряженный молчит целиком (иначе след рвался бы на полпути).
let gestureCount = 0;
let armed = false;

/** Палец коснулся: взводим/пропускаем жест по чётности. Дёшево звать на каждый touch. */
export function leafGestureStart(x: number, y: number): void {
  const now = Date.now();
  if (!isLeafDay(now)) {
    armed = false;
    return;
  }
  gestureCount += 1;
  armed = gestureCount % 2 === 1; // первый жест дня — с листьями: мгновенный «вау», дальше через раз
  if (!armed) return;
  brushX = x;
  brushY = y;
  if (now - lastBurstAt < BURST_THROTTLE_MS) return;
  lastBurstAt = now;
  listener?.(x, y, LEAVES_PER_BURST);
}

/** Палец ведут: лист на каждый пройденный шаг пути — след повторяет жест. */
export function leafGestureMove(x: number, y: number): void {
  if (!armed) return; // незаряженный или вне-сезонный жест — тишина
  const now = Date.now();
  if (now - lastBrushAt < BRUSH_MIN_INTERVAL_MS) return;
  const dx = x - brushX;
  const dy = y - brushY;
  if (dx * dx + dy * dy < BRUSH_STEP_PX * BRUSH_STEP_PX) return;
  brushX = x;
  brushY = y;
  lastBrushAt = now;
  listener?.(x, y, 1);
}

let seq = 0;

function makeLeaf(x: number, y: number): Leaf {
  seq += 1;
  return {
    id: seq,
    x: x + (Math.random() * 36 - 18),
    y: y + (Math.random() * 16 - 8),
    size: 16 + Math.random() * 10,
    drift: 12 + Math.random() * 26,
    sway: 2 + Math.floor(Math.random() * 3),
    bias: Math.random() * 90 - 45,
    spin: (Math.random() * 420 + 120) * (Math.random() < 0.5 ? -1 : 1),
    duration: 2300 + Math.random() * 1400,
    delay: Math.random() * 50,
  };
}

const FallingLeaf = memo(function FallingLeaf({
  leaf,
  screenH,
  onDone,
}: {
  leaf: Leaf;
  screenH: number;
  onDone: (id: number) => void;
}) {
  // Один прогресс 0→1 ведёт всё: падение ускоряется (Easing.in — гравитация), покачивание и
  // вращение — производные от него же, поэтому лист живёт одной согласованной траекторией.
  const progress = useSharedValue(0);

  useEffect(() => {
    progress.value = withDelay(
      leaf.delay,
      // НЕ Easing.in(quad): у него первые ~30% времени лист почти неподвижен — «завис на
      // секунду, потом упал» (owner 2026-08-27). Лист не тело в вакууме, он планирует:
      // стартует сразу с заметной скоростью и мягко разгоняется.
      withTiming(
        1,
        { duration: leaf.duration, easing: Easing.bezier(0.3, 0.25, 0.7, 0.9) },
        (finished) => {
          if (finished) runOnJS(onDone)(leaf.id);
        },
      ),
    );
    // Лист запускается ровно один раз при монтировании.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const style = useAnimatedStyle(() => {
    const p = progress.value;
    const fall = (screenH + 80 - leaf.y) * p; // до-за нижний край, независимо от точки старта
    const swayX = Math.sin(p * Math.PI * leaf.sway) * leaf.drift + leaf.bias * p;
    return {
      transform: [
        { translateX: swayX },
        { translateY: fall },
        { rotate: `${leaf.spin * p}deg` },
      ],
      opacity: p < 0.85 ? 1 : 1 - (p - 0.85) / 0.15, // гаснет только у самого края
    };
  });

  return (
    <Animated.View
      pointerEvents="none"
      style={[styles.leaf, { left: leaf.x, top: leaf.y }, style]}
    >
      <Text style={{ fontSize: leaf.size }}>🍁</Text>
    </Animated.View>
  );
});

export function AutumnLeavesOverlay() {
  const [leaves, setLeaves] = useState<Leaf[]>([]);
  const { height } = useWindowDimensions();
  const reduce = useReducedMotion();

  const remove = useCallback((id: number) => {
    setLeaves((cur) => cur.filter((l) => l.id !== id));
  }, []);

  useEffect(() => {
    if (reduce) return;
    listener = (x, y, count) => {
      setLeaves((cur) => {
        if (cur.length >= MAX_LIVE_LEAVES) return cur;
        const room = MAX_LIVE_LEAVES - cur.length;
        const burst = Array.from({ length: Math.min(count, room) }, () => makeLeaf(x, y));
        return [...cur, ...burst];
      });
    };
    return () => {
      listener = null;
    };
  }, [reduce]);

  if (reduce || leaves.length === 0) return null;

  return (
    <View style={StyleSheet.absoluteFill} pointerEvents="none">
      {leaves.map((l) => (
        <FallingLeaf key={l.id} leaf={l} screenH={height} onDone={remove} />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  leaf: { position: 'absolute' },
});
