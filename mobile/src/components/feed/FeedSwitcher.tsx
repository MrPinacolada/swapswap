/**
 * «Своп в шапке» (D-169): переключатель лент в строке заголовка ленты.
 *
 * Люди не понимали, что лента переключается из заголовка (владелец 2026-09-30): «SWAP [Shop] ⌄»
 * читался логотипом, а имён двух других лент на экране не было вовсе. Теперь в покое видны все три:
 * активная лента за «SWAP» в своём материале (она и есть заголовок), две другие следом вторым
 * словом, тихо, через точку. Тап по неактивному имени меняет его местами с активным, третье стоит
 * на месте; тап по активному имени открывает прежнюю шторку с подписями (D-83), она объясняет,
 * что такое Даром. Громкости нет: ни плашек, ни подчёркиваний, ни трека (D-58 в силе).
 *
 * Не влезло (узкий экран, крупный системный шрифт) — запасная шапка: прежний заголовок с
 * кареткой, та же шторка. Решение по худшему случаю из трёх лент, чтобы шапка не меняла вид при
 * переключении. Геометрия и порядок — `lib/feedSwitcher` (под тестом).
 *
 * АНИМАЦИЯ. Первая версия стояла на layout-анимациях Reanimated и мигала (владелец 30.09, разбор
 * записи по кадрам): уходящий материал гас раньше, чем проявлялся входящий, «призрак» уходящего
 * слова вылетал не туда, слова прыгали по вертикали при смене кегля. Теперь всё ведёт один
 * прогресс 0→1: у каждого имени поза «откуда» и «куда» (сдвиг, масштаб от базовой линии, доля
 * материала), материал перетекает в неактивный вид в одной геометрии, без провала посередине.
 *
 * Shop и Kids живут на одном экране, Даром на другом (`FeedScreen`), поэтому при переходе между
 * ними шапка монтируется заново. Порядок, прошлая позиция и замеры живут в модуле: новая шапка
 * встаёт первым кадром в позе старой и доигрывает своп, а не мигает гибридом старого и нового.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { LayoutChangeEvent } from 'react-native';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  Extrapolation,
  interpolate,
  interpolateColor,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';
import type { SharedValue } from 'react-native-reanimated';

import {
  activeNameCenter,
  firstInactiveCenter,
  orderFor,
  pickStep,
  swapOrder,
  SWITCHER_DOT,
  SWITCHER_WORD,
  SWITCHER_WORD_GAP,
} from '../../lib/feedSwitcher';
import type { SwitcherOrder, SwitcherStep, SwitcherWidths } from '../../lib/feedSwitcher';
import { haptics } from '../../lib/haptics';
import { layerWordmarkLabel, layerWordmarkMetrics, LAYER_WORDMARK_SIZE } from '../../lib/layerWordmark';
import type { FeedPosition } from '../../lib/shopFeed';
import { FEED_POSITIONS } from '../../lib/shopFeed';
import { useFeedMode } from '../../store/feedMode';
import { color, font } from '../../theme';
import { KIDS_LETTERS } from '../kids/KidsIdentity';
import { LayerWordmark } from './LayerWordmark';

/**
 * Кривая свопа — мягкая «in-out», а не системная ease-out-expo. Имена меняются местами и неизбежно
 * проходят друг сквозь друга; с expo весь переезд укладывался в первые ~100 мс, а потом слова
 * четверть секунды стояли слипшимися («KidsShop») и медленно расходились — запись 30.09. Отскока
 * нет, как и требует система.
 */
const SWAP_EASE = Easing.bezier(0.65, 0, 0.35, 1);
/** Длина свопа: имени надо успеть переехать, вырасти и сменить материал. */
const SWAP_MS = 440;
/** Шапка на новом экране (Shop или Kids ↔ Даром) стартует с задержкой: тяжёлый экран появляется
 * на ~150 мс позже, чем запускается анимация, и без задержки первый видимый кадр был уже концом. */
const CARRY_DELAY_MS = 160;
/** Дуга, по которой расходятся меняющиеся имена: повышаемое идёт чуть вверх, понижаемое вниз
 * (тот же swap-гэг, что у вордмарка), так они не наезжают друг на друга посередине пути. */
const ARC = 7;
/** Сколько живёт память о переходе для шапки, которая монтируется на другом экране. */
const CARRY_MS = 700;
/** Подъём ярлыка Shop над базовой линией — тот же, что у `LayerWordmark` на 21 pt. */
const TAG = layerWordmarkMetrics(LAYER_WORDMARK_SIZE).tag;
/** Запас коробки имени сверх замера. Коробка вровень с замером на Android выходила на долю
 * пикселя уже текста (замер округлён по сетке пикселей и ещё гасит шум в `put`), и текст с
 * `numberOfLines={1}` резался многоточием: «Даро…», «Sh…» (владелец 30.09, живой Android).
 * Коробка невидима, позы от неё не зависят: запас только не даёт тексту упереться в край. */
const BOX_SLACK = 3;

/** Поза строки: где стоит каждое имя, какого оно размера и насколько оно «активное». */
interface Pose {
  x: Record<FeedPosition, number>;
  s: Record<FeedPosition, number>;
  a: Record<FeedPosition, number>;
  dotX: number;
  /** 1 — активна Kids: «SWAP» в цветных буквах, неактивные имена `ink` вместо `muted`. */
  kids: number;
}

/** Замеры строки. Меряются на устройстве и уже включают системный масштаб шрифта. */
interface Metrics {
  widths: SwitcherWidths;
  /** Имя ленты простым словом в кегле заголовка: неактивное имя — оно же, уменьшенное. */
  plain: Record<FeedPosition, number>;
  /** Базовая линия от верха строки: вокруг неё масштабируются имена. */
  baseline: number;
  /** Базовая линия текста внутри ярлыка Shop. */
  tagBaseline: number;
  height: number;
}

// ── Память между экранами ──────────────────────────────────────────────────────────────────────
// Любая смена позиции (тап по имени, шторка, «Открыть SWAP Даром» в конце колоды, синхронизация с
// сервером) проходит через стор, поэтому порядок обновляется здесь, до перерисовки экранов.
const memory: {
  order: SwitcherOrder | null;
  carry: {
    order: SwitcherOrder;
    position: FeedPosition;
    at: number;
    /** Своп уже доигран в шапке прежнего экрана, до смены экрана (см. `pick`). */
    played: boolean;
  } | null;
  /** Позиция, своп к которой шапка прямо сейчас доигрывает перед сменой экрана. */
  prePlayed: FeedPosition | null;
  metrics: Metrics | null;
  available: number | null;
  /** Сырые замеры, общие для всех экземпляров: новая шапка на другом экране перемеряет те же слова,
   * и дробный шум замера не должен считаться изменением (иначе своп перезапускался посреди пути). */
  raw: Record<string, number>;
} = { order: null, carry: null, prePlayed: null, metrics: null, available: null, raw: {} };

useFeedMode.subscribe((state, prev) => {
  if (state.feedPosition === prev.feedPosition) return;
  const before = orderFor(memory.order, prev.feedPosition);
  const played = memory.prePlayed === state.feedPosition;
  memory.prePlayed = null;
  memory.carry = { order: before, position: prev.feedPosition, at: Date.now(), played };
  memory.order = orderFor(before, state.feedPosition);
});

/**
 * Переход между лентами только что случился: откуда и в каком порядке стояли имена. Нужен тем,
 * кто монтируется на новом экране и должен начать с прежнего кадра: шапке, фону Kids, сцене ленты.
 */
export function feedSwitchCarry(): {
  from: FeedPosition;
  order: SwitcherOrder;
  played: boolean;
} | null {
  const c = memory.carry;
  if (c == null || Date.now() - c.at >= CARRY_MS) return null;
  return { from: c.position, order: c.order, played: c.played };
}

/**
 * Промис «своп в шапке доиграл». Лента после переключения ждёт его, прежде чем показать новую
 * колоду: монтаж колоды с картинками занимает UI-поток на ~200 мс, и своп посреди пути
 * перескакивал кусок (запись 30.09). Пока ждём, скелетон уже въехал. Без свежего переключения
 * резолвится сразу.
 */
export function feedSwitchSettled(): Promise<void> {
  const c = memory.carry;
  // Доигранный заранее своп ждать не надо, только въезд новой ленты (~0,4 с).
  const until = c == null ? 0 : c.played ? c.at + 420 : c.at + CARRY_DELAY_MS + SWAP_MS + 40;
  const left = until - Date.now();
  return left > 0 ? new Promise((resolve) => setTimeout(resolve, left)) : Promise.resolve();
}

// ── Позы ───────────────────────────────────────────────────────────────────────────────────────
function poseFor(
  order: SwitcherOrder,
  position: FeedPosition,
  m: Metrics,
  step: SwitcherStep,
): Pose {
  const s = step.size / LAYER_WORDMARK_SIZE;
  const inactive = m.widths.inactive[step.size];
  const x0 = m.widths.swap + SWITCHER_WORD_GAP;
  const x1 = x0 + m.widths.active[order[0]] + step.gap;
  const end1 = x1 + inactive[order[1]];
  const x2 = end1 + step.dotGap;
  const x = { main: 0, kids: 0, free: 0 };
  const sc = { main: s, kids: s, free: s };
  const a = { main: 0, kids: 0, free: 0 };
  x[order[0]] = x0;
  x[order[1]] = x1;
  x[order[2]] = x2;
  sc[order[0]] = 1;
  a[position] = 1;
  return {
    x,
    s: sc,
    a,
    dotX: end1 + step.dotGap / 2 - SWITCHER_DOT / 2,
    kids: position === 'kids' ? 1 : 0,
  };
}

/** Линейная смесь. Ворклет: зовётся и на UI-потоке из анимированных стилей, и на JS. */
function mix(from: number, to: number, k: number): number {
  'worklet';
  return from + (to - from) * k;
}

const poseKey = (p: Pose): string => JSON.stringify(p);

const NO_ARC: Record<FeedPosition, number> = { main: 0, kids: 0, free: 0 };

/** Кто по какой дуге идёт: повышаемое имя вверх (−1), понижаемое вниз (+1), третье по прямой. */
function arcFor(f: Pose, g: Pose): Record<FeedPosition, number> {
  const dir = (p: FeedPosition) => (g.a[p] > f.a[p] + 0.5 ? -1 : g.a[p] < f.a[p] - 0.5 ? 1 : 0);
  return { main: dir('main'), kids: dir('kids'), free: dir('free') };
}

// ── Замер ──────────────────────────────────────────────────────────────────────────────────────
const MEASURE_KEYS = [
  'swap',
  'height',
  'baseline',
  'tagBaseline',
  ...FEED_POSITIONS.map((p) => `a:${p}`),
  ...FEED_POSITIONS.map((p) => `p:${p}`),
];

function toMetrics(m: Record<string, number>): Metrics {
  const byPos = (prefix: string, k = 1): Record<FeedPosition, number> => ({
    main: (m[`${prefix}:main`] ?? 0) * k,
    kids: (m[`${prefix}:kids`] ?? 0) * k,
    free: (m[`${prefix}:free`] ?? 0) * k,
  });
  const plain = byPos('p');
  return {
    widths: {
      swap: m.swap ?? 0,
      active: byPos('a'),
      inactive: { 14: byPos('p', 14 / LAYER_WORDMARK_SIZE), 13: byPos('p', 13 / LAYER_WORDMARK_SIZE) },
    },
    plain,
    baseline: m.baseline ?? 0,
    tagBaseline: m.tagBaseline ?? 0,
    height: m.height ?? 0,
  };
}

/** Порядок, в котором стояли имена до перехода, если шапка монтируется сразу после него. */
function carriedFor(position: FeedPosition): { order: SwitcherOrder; position: FeedPosition } | null {
  const c = feedSwitchCarry();
  return c == null || c.played || c.from === position
    ? null
    : { order: c.order, position: c.from };
}

// ── Компонент ──────────────────────────────────────────────────────────────────────────────────
interface Props {
  position: FeedPosition;
  /** Тап по неактивному имени. Хаптика и гард от двойного тапа — здесь. */
  onPick: (next: FeedPosition) => void;
  /** Тап по активному имени (и по всей запасной шапке): шторка выбора ленты с подписями. */
  onActivePress: () => void;
  /** Куда смотрит носик разовой подсказки (x от левого края переключателя) и в каком виде шапка:
   * `names` — имена видны, `fallback` — запасная шапка. `null`, пока ширины не замерены. */
  onHintAnchor?: (anchor: { x: number; mode: 'names' | 'fallback' } | null) => void;
  /** Своп на ленту другого экрана (Shop или Kids ↔ Даром) сначала доигрывается здесь, и только
   * потом зовётся `onPick`: смена экрана держит UI-поток, и своп посреди неё скакал (запись
   * 30.09). На время доигрыша экран получает `onLeave` и уводит свою ленту. */
  onLeave?: (next: FeedPosition) => void;
}

export function FeedSwitcher({ position, onPick, onActivePress, onHintAnchor, onLeave }: Props) {
  const [carry] = useState(() => carriedFor(position));
  const [metrics, setMetrics] = useState<Metrics | null>(() => memory.metrics);
  const [available, setAvailable] = useState<number | null>(() => memory.available);
  // Доигрыш свопа перед сменой экрана: шапка уже показывает новую ленту, стор — ещё старую.
  const [preview, setPreview] = useState<FeedPosition | null>(null);
  const shown = preview ?? position;
  // Мемо обязателен: новый массив на каждый рендер во время доигрыша крутил эффект подсказки по
  // кругу («Maximum update depth»).
  const remembered = memory.order;
  const order = useMemo(() => {
    const base = orderFor(remembered, position);
    return preview == null ? base : swapOrder(base, preview);
  }, [remembered, position, preview]);
  useEffect(() => {
    if (preview == null) memory.order = order;
  }, [order, preview]);

  const step: SwitcherStep | null | undefined =
    metrics == null || available == null ? undefined : pickStep(metrics.widths, available);
  const target = metrics != null && step != null ? poseFor(order, shown, metrics, step) : null;
  const targetKey = target == null ? '' : poseKey(target);
  // Шапка на новом экране начинает с позы старой (порядок и позиция до перехода).
  const start =
    carry != null && metrics != null && step != null
      ? poseFor(carry.order, carry.position, metrics, step)
      : target;

  const from = useSharedValue<Pose | null>(start);
  const to = useSharedValue<Pose | null>(target);
  const t = useSharedValue(start !== target ? 0 : 1);
  const arc = useSharedValue<Record<FeedPosition, number>>(
    start != null && target != null ? arcFor(start, target) : NO_ARC,
  );
  const carried = useRef(start !== target);
  // JS-зеркало поз: массив или объект, записанный в shared value, на JS-потоке сразу после записи
  // читается старой копией (ловушка Reanimated 4, «Конвейер» 14.09).
  const mirror = useRef<{ from: Pose | null; to: Pose | null }>({ from: start, to: target });

  useEffect(() => {
    if (target == null) return;
    const m = mirror.current;
    if (m.to == null || m.from == null) {
      // Первый замер: встаём на место без анимации.
      m.from = target;
      m.to = target;
      from.value = target;
      to.value = target;
      t.value = 1;
      return;
    }
    if (poseKey(m.to) !== targetKey) {
      // Новый своп стартует с прошлой цели. Не с «текущего кадра»: прогресс, прочитанный на
      // JS-потоке посреди анимации, отстаёт от UI, и поза из него давала рывок. Посреди свопа
      // новый почти не начинается: тапы держит гард, а замеры — допуск в `put`.
      const now = m.to;
      m.from = now;
      m.to = target;
      from.value = now;
      to.value = target;
      arc.value = arcFor(now, target);
      t.value = 0;
    } else if (t.value >= 1) {
      return;
    }
    const run = withTiming(1, {
      duration: SWAP_MS,
      easing: SWAP_EASE,
      reduceMotion: ReduceMotion.System,
    });
    t.value = carried.current ? withDelay(CARRY_DELAY_MS, run) : run;
    carried.current = false;
    // Зависимость — ключ позы, а не сам объект: он пересобирается на каждый рендер.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [targetKey]);

  const put = useCallback((key: string, value: number) => {
    // Вверх, а не к ближайшему: из замера строится коробка текста, уже него она быть не должна.
    const v = Math.ceil(value * 2) / 2;
    const prev = memory.raw[key];
    if (prev != null && Math.abs(prev - v) < 0.75) return;
    memory.raw[key] = v;
    if (MEASURE_KEYS.every((k) => memory.raw[k] != null)) {
      const m = toMetrics(memory.raw);
      memory.metrics = m;
      setMetrics(m);
    }
  }, []);
  const onRootLayout = useCallback((e: LayoutChangeEvent) => {
    const w = e.nativeEvent.layout.width;
    memory.available = w;
    setAvailable(w);
  }, []);

  // Носик подсказки отдаём наружу только при настоящем изменении: примитивы в зависимостях, а не
  // объекты, которые пересобираются каждый рендер.
  const anchorMode = metrics == null || step === undefined ? null : step === null ? 'fallback' : 'names';
  const anchorX =
    metrics == null || step === undefined
      ? 0
      : step === null
        ? activeNameCenter(metrics.widths, position)
        : firstInactiveCenter(metrics.widths, order, step);
  useEffect(() => {
    if (onHintAnchor == null) return;
    onHintAnchor(anchorMode == null ? null : { x: anchorX, mode: anchorMode });
  }, [onHintAnchor, anchorMode, anchorX]);

  // Гард от второго тапа, пока имена ещё едут: второй своп поверх первого рвёт переезд.
  const busyUntil = useRef(0);
  const pick = useCallback(
    (next: FeedPosition) => {
      const now = Date.now();
      if (now < busyUntil.current) return;
      busyUntil.current = now + SWAP_MS + 80;
      haptics.tick();
      const crossesScreens = (position === 'free') !== (next === 'free');
      if (!crossesScreens || metrics == null || step == null) {
        onPick(next);
        return;
      }
      memory.prePlayed = next;
      setPreview(next);
      onLeave?.(next);
      setTimeout(() => onPick(next), SWAP_MS);
    },
    [onPick, onLeave, position, metrics, step],
  );

  let content;
  if (metrics == null || step === undefined) {
    // Первый замер на этом устройстве: тот же заголовок, что был, имя активной ленты на месте.
    content = <LayerWordmark position={position} />;
  } else if (step === null) {
    content = (
      <Pressable
        onPress={onActivePress}
        hitSlop={{ top: 14, bottom: 14, left: 8, right: 12 }}
        accessibilityRole="button"
        accessibilityLabel={layerWordmarkLabel(position)}
        accessibilityHint="Открывает выбор ленты"
        style={({ pressed }) => [styles.fallback, pressed && styles.pressed]}
      >
        <LayerWordmark position={position} />
        {/* Рисованная каретка весом Unbounded: иконка 20 с линией 1,9 была самым лёгким
            элементом шапки, и глаз считал её украшением (impeccable 30.09). */}
        <View style={styles.caret} />
      </Pressable>
    );
  } else {
    const fontPx = LAYER_WORDMARK_SIZE * (metrics.height / 26);
    const dotTop = metrics.baseline - 0.26 * fontPx * (step.size / LAYER_WORDMARK_SIZE) - SWITCHER_DOT / 2;
    content = (
      <View style={[styles.row, { height: metrics.height }]} accessibilityRole="tablist">
        <SwapMark from={from} to={to} t={t} onPress={onActivePress} />
        {FEED_POSITIONS.map((p) => (
          <SwitchWord
            key={p}
            p={p}
            active={p === shown}
            metrics={metrics}
            from={from}
            to={to}
            t={t}
            arc={arc}
            onPress={p === shown ? onActivePress : () => pick(p)}
          />
        ))}
        <Dot from={from} to={to} t={t} top={dotTop} />
      </View>
    );
  }

  return (
    <View style={styles.root} onLayout={onRootLayout}>
      {content}
      <Measure put={put} />
    </View>
  );
}

type Anim = { from: SharedValue<Pose | null>; to: SharedValue<Pose | null>; t: SharedValue<number> };

/** «SWAP»: чернила или цветные буквы Kids, перетекают вместе со свопом. Не вкладка: полное имя
 * диктору называет активное имя, а тап сюда — то же, что тап по активному имени. */
function SwapMark({ from, to, t, onPress }: Anim & { onPress: () => void }) {
  const inkStyle = useAnimatedStyle(() => {
    const f = from.value;
    const g = to.value;
    return { opacity: f == null || g == null ? 1 : 1 - mix(f.kids, g.kids, t.value) };
  });
  const kidsStyle = useAnimatedStyle(() => {
    const f = from.value;
    const g = to.value;
    return { opacity: f == null || g == null ? 0 : mix(f.kids, g.kids, t.value) };
  });
  return (
    <Pressable
      onPress={onPress}
      hitSlop={{ top: 14, bottom: 14, left: 8, right: 0 }}
      accessible={false}
      importantForAccessibility="no"
      style={({ pressed }) => [styles.swap, pressed && styles.pressed]}
    >
      <Animated.Text style={[styles.word, inkStyle]}>SWAP</Animated.Text>
      <Animated.Text style={[styles.word, styles.layer, kidsStyle]}>
        {KIDS_LETTERS.slice(0, 4).map(([ch, c], i) => (
          <Text key={i} style={c ? { color: c } : undefined}>
            {ch}
          </Text>
        ))}
      </Animated.Text>
    </Pressable>
  );
}

interface WordProps extends Anim {
  arc: SharedValue<Record<FeedPosition, number>>;
  p: FeedPosition;
  active: boolean;
  metrics: Metrics;
  onPress: () => void;
}

/** Одно имя: материал активной ленты и простое слово в одной геометрии. Сдвиг и масштаб от
 * базовой линии ведёт поза; материал и простое слово перетекают друг в друга без провала. */
function SwitchWord({ p, active, metrics, from, to, t, arc, onPress }: WordProps) {
  const box = useAnimatedStyle(() => {
    const f = from.value;
    const g = to.value;
    if (f == null || g == null) return {};
    const k = t.value;
    // Понижаемое имя сжимается в первой половине пути, повышаемое растёт во второй: так между
    // ними раньше открывается зазор, и под конец они не стоят вплотную.
    const growing = g.s[p] > f.s[p];
    const ks = growing
      ? interpolate(k, [0.3, 1], [0, 1], Extrapolation.CLAMP)
      : interpolate(k, [0, 0.7], [0, 1], Extrapolation.CLAMP);
    return {
      transform: [
        { translateX: mix(f.x[p], g.x[p], k) },
        { translateY: arc.value[p] * ARC * Math.sin(Math.PI * k) },
        { scale: mix(f.s[p], g.s[p], ks) },
      ],
    };
  });
  const materialStyle = useAnimatedStyle(() => {
    const f = from.value;
    const g = to.value;
    if (f == null || g == null) return { opacity: active ? 1 : 0 };
    const q = interpolate(t.value, [0.15, 0.75], [0, 1], Extrapolation.CLAMP);
    return { opacity: mix(f.a[p], g.a[p], q) };
  });
  const plainStyle = useAnimatedStyle(() => {
    const f = from.value;
    const g = to.value;
    if (f == null || g == null) return { opacity: active ? 0 : 1 };
    const k = t.value;
    const q = interpolate(k, [0.15, 0.75], [0, 1], Extrapolation.CLAMP);
    return {
      opacity: 1 - mix(f.a[p], g.a[p], q),
      // На фоне Kids неактивные имена `ink`: у паттерна серые и пастельные пятна, `muted` на них
      // падает до 1,9:1. На бумаге Shop и Даром `muted` держит 5:1.
      color: interpolateColor(mix(f.kids, g.kids, k), [0, 1], [color.muted, color.ink]),
    };
  });
  const width = Math.max(metrics.widths.active[p], metrics.plain[p]) + BOX_SLACK;
  return (
    <Animated.View
      style={[
        styles.word3,
        { width, height: metrics.height, transformOrigin: [0, metrics.baseline, 0] },
        box,
      ]}
    >
      <Pressable
        onPress={onPress}
        hitSlop={{ top: 14, bottom: 14, left: 6, right: 6 }}
        accessibilityRole="tab"
        accessibilityState={{ selected: active }}
        accessibilityLabel={layerWordmarkLabel(p)}
        accessibilityHint={active ? 'Открывает описание лент' : undefined}
        style={({ pressed }) => [StyleSheet.absoluteFill, pressed && styles.pressed]}
      >
        <Animated.View style={[styles.layer, materialStyle]}>
          <ActiveWord position={p} top={metrics.baseline - metrics.tagBaseline + TAG.translateY} />
        </Animated.View>
        <Animated.Text style={[styles.word, styles.layer, plainStyle]} numberOfLines={1}>
          {SWITCHER_WORD[p]}
        </Animated.Text>
      </Pressable>
    </Animated.View>
  );
}

function Dot({ from, to, t, top }: Anim & { top: number }) {
  const style = useAnimatedStyle(() => {
    const f = from.value;
    const g = to.value;
    if (f == null || g == null) return {};
    const k = t.value;
    return {
      transform: [{ translateX: mix(f.dotX, g.dotX, k) }],
      backgroundColor: interpolateColor(mix(f.kids, g.kids, k), [0, 1], [color.muted, color.ink]),
    };
  });
  return <Animated.View pointerEvents="none" style={[styles.dot, { top }, style]} />;
}

/** Второе слово активной ленты в её материале: ярлык Shop, буквы Kids, «Даром» в `accentDeep`.
 * `top` — где стоит ярлык, чтобы его текст сел на базовую линию строки (в покое — как в
 * `LayerWordmark`). Слова Kids и Даром набраны в строку заголовка и стоят от её верха. */
function ActiveWord({ position, top = 0 }: { position: FeedPosition; top?: number }) {
  if (position === 'kids') {
    return (
      <Text style={styles.word} numberOfLines={1}>
        {KIDS_LETTERS.slice(5).map(([ch, c], i) => (
          <Text key={i} style={c ? { color: c } : undefined}>
            {ch}
          </Text>
        ))}
      </Text>
    );
  }
  if (position === 'free') {
    return (
      <Text style={[styles.word, styles.free]} numberOfLines={1}>
        Даром
      </Text>
    );
  }
  return (
    <View
      style={[
        styles.tag,
        { marginTop: top, borderRadius: TAG.borderRadius, paddingHorizontal: TAG.paddingHorizontal },
      ]}
    >
      <Text style={[styles.tagText, { fontSize: TAG.fontSize, lineHeight: TAG.height }]} numberOfLines={1}>
        Shop
      </Text>
    </View>
  );
}

/**
 * Мерилка: те же слова тем же шрифтом, невидимо и вне дерева доступности. Живёт всё время, чтобы
 * смена системного размера шрифта перемеряла строку. Базовые линии берутся приёмом Yoga: в ряду с
 * `alignItems: 'baseline'` пустой View садится низом на базовую линию соседа, его `y` и есть она.
 */
function Measure({ put }: { put: (key: string, value: number) => void }) {
  return (
    <View
      style={styles.measure}
      pointerEvents="none"
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    >
      <View style={styles.probeRow}>
        <Text
          style={styles.word}
          numberOfLines={1}
          onLayout={(e) => {
            put('swap', e.nativeEvent.layout.width);
            put('height', e.nativeEvent.layout.height);
          }}
        >
          SWAP
        </Text>
        <View style={styles.probe} onLayout={(e) => put('baseline', e.nativeEvent.layout.y)} />
      </View>
      <View style={styles.probeRow}>
        <ActiveWord position="main" />
        <View style={styles.probe} onLayout={(e) => put('tagBaseline', e.nativeEvent.layout.y)} />
      </View>
      {FEED_POSITIONS.map((p) => (
        <View key={`a:${p}`} style={styles.measureItem} onLayout={(e) => put(`a:${p}`, e.nativeEvent.layout.width)}>
          <ActiveWord position={p} />
        </View>
      ))}
      {FEED_POSITIONS.map((p) => (
        <Text
          key={`p:${p}`}
          style={styles.word}
          numberOfLines={1}
          onLayout={(e) => put(`p:${p}`, e.nativeEvent.layout.width)}
        >
          {SWITCHER_WORD[p]}
        </Text>
      ))}
    </View>
  );
}

const WORD = layerWordmarkMetrics(LAYER_WORDMARK_SIZE);

const styles = StyleSheet.create({
  // Растягивается на всю строку кластера: ширина корня и есть место, в которое должна влезть строка.
  root: { flex: 1 },
  row: { position: 'relative', alignSelf: 'stretch' },
  swap: { position: 'absolute', left: 0, top: 0 },
  word3: { position: 'absolute', left: 0, top: 0 },
  layer: { position: 'absolute', left: 0, top: 0 },
  word: {
    fontFamily: font.display,
    fontSize: WORD.fontSize,
    lineHeight: WORD.lineHeight,
    letterSpacing: WORD.letterSpacing,
    color: color.ink,
  },
  free: { color: color.accentDeep },
  // Графит primary-кнопок, как в `LayerWordmark`.
  // Без `alignSelf`: ярлык с `flex-start` выпадает из выравнивания по базовой линии в мерилке, и
  // его базовая линия мерилась нулём — ярлык садился под строку.
  tag: { backgroundColor: color.btnBg },
  tagText: { fontFamily: font.display, color: color.white, letterSpacing: 0 },
  dot: {
    position: 'absolute',
    left: 0,
    width: SWITCHER_DOT,
    height: SWITCHER_DOT,
    borderRadius: SWITCHER_DOT / 2,
  },
  pressed: { opacity: 0.55 },
  fallback: { flexDirection: 'row', alignItems: 'center', alignSelf: 'flex-start' },
  // «⌄» из двух кантов 2,5 pt, как «‹» в `Screen`: вес линии совпадает с Unbounded.
  caret: {
    width: 9,
    height: 9,
    marginLeft: 10,
    borderRightWidth: 2.5,
    borderBottomWidth: 2.5,
    borderColor: color.ink,
    transform: [{ translateY: -3 }, { rotate: '45deg' }],
  },
  measure: { position: 'absolute', left: 0, top: 0, opacity: 0, alignItems: 'flex-start' },
  measureItem: { alignSelf: 'flex-start' },
  probeRow: { flexDirection: 'row', alignItems: 'baseline', alignSelf: 'flex-start' },
  probe: { width: 0, height: 0 },
});
