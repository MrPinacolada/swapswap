import { useEffect, useRef, useState } from 'react';
import type { ComponentProps, ReactNode } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';
import { Image as ExpoImage } from 'expo-image';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import Animated, {
  Easing,
  LinearTransition,
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';
import type { EntryExitAnimationFunction } from 'react-native-reanimated';

import { haptics } from '../../lib/haptics';
import { LAYOUT_BOUNDS } from '../../lib/lookLayout';
import { color, dur, easeOut, font, radius, shadow } from '../../theme';
import type { LookItem, LookLayout, LookSlot, WardrobeItem } from '../../types/wardrobe';
import { Img } from '../ui/Img';

/**
 * D-119: манекен под вещами — модный croquis-шаблон (контурный рисунок фигуры), принёс владелец.
 *
 * ПОЧЕМУ КОНТУР, А НЕ ЗАЛИВКА. Заливка — это силуэт тела, и гейт UX возражал ровно против него:
 * единый женский силуэт на каждой карточке молча объявляет «вот форма, на которую рассчитаны
 * вещи». Контурный шаблон читается как лекало, инструмент, а не как чьё-то тело, и рифмуется с
 * названием раздела («Ателье»).
 *
 * Рисунок сильно приглушён и подкрашен в брендовую розу: он ПОДЛОЖКА, вещи лежат поверх. Покрытие
 * линиями около 2% площади — спорить с вырезками ему нечем.
 *
 * ЛИЦЕНЗИЯ: файл с pngtree, принёс владелец. Права на коммерческое использование — на владельце
 * (тот же порядок, что с картинками стопок, D-101); `license-engineer` уведомляется отдельно.
 */
const MANNEQUIN = require('../../assets/mannequin.png');

export interface LookStageProps {
  items: LookItem[];
  /** `compact` shrinks the stage to a list-card thumbnail (no motion/ceremony). */
  compact?: boolean;
  /** Масштаб компактной сцены. Лента «Сегодня» берёт крупнее, потому что там карточка — главный
   * объект экрана, а не строка списка. Композиция и порядок слоёв те же, меняется только размер.
   * Игнорируется, если задан `width`. */
  compactScale?: number;
  /** D-119: ширина компактной сцены в точках. Задана — масштаб считается ОТ НЕЁ, и сцена ровно
   * заполняет отведённую колонку.
   *
   * Ради чего заведено: пока размер задавала константа (`COMPACT_BASE × 0.38`), высота плитки
   * лукбука зависела от содержимого, а у соседней плитки — от пропорции кадра примерки, и ряд из
   * двух карточек не сходился по низу (владелец: «карточки разные»). Ширину знает колонка, а не
   * компонент, поэтому она и приходит снаружи. */
  width?: number;
  /** Rising edge (false→true) triggers the «Образ собран» stamp ceremony. Full mode only. */
  stampVisible?: boolean;
  /** D-119: силуэт формы под вещами. Выключается там, где сцена рисуется не как «наряд»
   * (например, превью одной вещи). */
  mannequin?: boolean;
  /** D-119: вещи возятся пальцем, масштабируются и вращаются щипком.
   *
   * ВСЕГДА ВКЛЮЧЕНО ТАМ, ГДЕ ВКЛЮЧЕНО (owner 2026-08-26). Первая редакция прятала жесты за режим
   * с кнопкой «Разложить» — ради аффорданса и чтобы drag не дрался с вертикальным скроллом
   * композера. Владелец режим забраковал: раскладка должна просто работать. Цена, которую за это
   * платим осознанно: начав тянуть С ВЕЩИ, страницу вертикально не прокрутить — палец уводит
   * вещь. Скролл остаётся везде, кроме самих вырезок.
   *
   * В списках (плитка лукбука, лента «Сегодня») ВЫКЛЮЧЕНО: там сцена — картинка, а не редактор,
   * и `Movable` вовсе не вешает детектор жестов. */
  editable?: boolean;
  /** Жест закончился — раскладка вещи поменялась. Дельта, не абсолют (см. `LookLayout`). */
  onLayoutChange?: (wardrobeItemId: number, layout: LookLayout) => void;
  /** Тап по вещи — вынести её на передний план (owner 2026-08-26).
   *
   * Зачем понадобилось: порядок слоёв семантический (D-98, как надевают), и он правильный ПОЧТИ
   * всегда. Но состав образа человек набирает в своём порядке, и «прикинуть пальто к кофте» с ним
   * не сделать вовсе: что бы ты ни выбрал вторым, слои встанут по правилу, а не по твоему замыслу.
   * Тап — точечное исключение из правила, а не отмена правила. */
  onRaise?: (wardrobeItemId: number) => void;
}

/** Насколько далеко вещь может уехать от своего автоместа — доля кадра. Клэмп, а не свобода:
 *  вещь, уехавшая за границу плиты, для человека просто пропадает. */
/** Дно шкалы вынесенных вещей — выше любого семантического слоя (макс. `Z.dress` = 5). */
const RAISED_Z = 10;
/** Запасной предел — только пока кадр не измерен (первый кадр отрисовки). */
const LAYOUT_CLAMP = 0.3;
const SCALE_MIN = 0.5;
const SCALE_MAX = 2;

/** Зона касания вещи в конструкторе не меньше этого: щипок двумя пальцами по 46-pt вещи в углу
 *  (аксессуарный слот — туда же падает вещь без распознанной группы) почти не начинается. Прод
 *  01.10: «комплект не ресайзился пальцами, добавил верх — он ресайзится». */
const MIN_TOUCH = 104;

/** Прозрачная кайма вокруг мелкой вещи до `MIN_TOUCH`. */
function touchPadFor(size: number): number {
  return Math.max(0, Math.round((MIN_TOUCH - size) / 2));
}

/** Позиция коробки, выросшей на `pad` со всех сторон: картинка остаётся ровно там, где была. */
function padPos(pos: ViewStyle, pad: number): ViewStyle {
  if (pad === 0) return pos;
  const out: ViewStyle = { ...pos };
  for (const k of ['top', 'left', 'right', 'bottom'] as const) {
    const v = pos[k];
    if (typeof v === 'number') out[k] = v - pad;
  }
  if (typeof pos.marginLeft === 'number') out.marginLeft = pos.marginLeft - pad;
  if (typeof pos.marginTop === 'number') out.marginTop = pos.marginTop - pad;
  return out;
}

function clamp(v: number, lo: number, hi: number): number {
  'worklet';
  return v < lo ? lo : v > hi ? hi : v;
}

/** Четыре знака после запятой: дельта — доля кадра, дальше этого разряд не виден даже на планшете,
 *  а короткое число не даёт эффекту «сохранил и всё чуть дёрнулось» при синхронизации с сервером. */
function round4(v: number): number {
  return Math.round(v * 1e4) / 1e4;
}

interface MovableProps {
  id: number;
  layout: LookLayout | null;
  /** Единицы сдвига: доля × эти числа = точки. НЕ размер кадра, а размер БАЗЫ СЦЕНЫ, умноженный
   *  на её масштаб. Кадр в конструкторе шире базы примерно в полтора раза, и доля от кадра давала
   *  разный результат на плитке и на полном экране: вещи одного образа расходились между двумя
   *  поверхностями (владелец: «отображение не совпадает»). В единицах сцены сдвиг масштабируется
   *  ровно так же, как сами вещи. */
  unitW: number;
  unitH: number;
  /** Пределы сдвига В ДОЛЯХ, СВОИ У КАЖДОЙ ВЕЩИ и несимметричные.
   *
   * Общая константа не годилась: исходные точки у вещей разные, и одна и та же доля даёт пальто,
   * стоящему левее центра, меньше хода вправо, чем футболке (владелец: «не могу перетащить пальто
   * правее»). Здесь предел считается от КАДРА — столько, чтобы вещь до него дошла и не вышла за
   * него: за краем кадр обрезает и картинку, и попадание пальца разом. */
  limit: { minX: number; maxX: number; minY: number; maxY: number };
  /** Наклон из детерминированной позы. Складывается с ручным поворотом В ОДНОЙ трансформации:
   *  отдельная вложенная View с поворотом уводила картинку за границы своего родителя, а туда
   *  палец не доходит. */
  baseDeg: number;
  /** Абсолютная позиция внутри полнокадровой обёртки. */
  posStyle: ViewStyle;
  /** Сторона картинки вещи: мелкой в конструкторе нужна зона касания шире (`MIN_TOUCH`). */
  size: number;
  editable: boolean;
  onCommit?: (id: number, layout: LookLayout) => void;
  onRaise?: (id: number) => void;
  children: ReactNode;
}

/**
 * D-119: слой ручной раскладки между анимацией появления и статической позой вещи.
 *
 * Почему отдельный слой, а не правка позы. На внешней `Animated.View` живёт вход-выход («бросок»
 * вещи на плиту), на внутренней — детерминированная поза из D-98. Дописать сдвиг в любую из них
 * значит столкнуть его с анимацией или с позой; третий слой ни с чем не спорит.
 *
 * Сдвиг хранится долей кадра, поэтому пиксели считаются ЗДЕСЬ, от фактического размера сцены: одна
 * и та же раскладка одинаково читается и на плитке лукбука, и на полной сцене композера.
 */
function Movable({
  id,
  layout,
  unitW,
  unitH,
  limit,
  baseDeg,
  posStyle,
  size,
  editable,
  onCommit,
  onRaise,
  children,
}: MovableProps) {
  const dx = useSharedValue(layout?.dx ?? 0);
  const dy = useSharedValue(layout?.dy ?? 0);
  const sc = useSharedValue(layout?.scale ?? 1);
  const deg = useSharedValue(layout?.deg ?? 0);
  // Снимок на старте жеста: pinch и rotation приходят абсолютными от начала жеста, а не приростом.
  const bx = useSharedValue(0);
  const by = useSharedValue(0);
  const bs = useSharedValue(1);
  const bd = useSharedValue(0);

  // ПОРЯДОК В ЭТОЙ ФУНКЦИИ НЕ СЛУЧАЕН. `react-hooks/immutability` запрещает менять значение,
  // которое уже уехало аргументом в хук, поэтому все правки (жесты, степпер) описаны ДО
  // `useAnimatedStyle`, а не после. По той же причине `commit` и `pick` — обычные функции, а не
  // `useCallback`: как только значения станут его зависимостями, менять их будет нельзя.
  const commit = () => {
    onCommit?.(id, {
      dx: round4(dx.value),
      dy: round4(dy.value),
      scale: round4(sc.value),
      deg: round4(deg.value),
      // Слой жестом не меняется — он про тап. Отдаём как есть, иначе сдвиг вещи сбрасывал бы
      // её вынос на передний план.
      z: layout?.z ?? null,
    });
  };

  const raise = () => {
    haptics.tick();
    onRaise?.(id);
  };

  const pan = Gesture.Pan()
    // Один палец — сдвиг, второй достаётся пинчу и вращению (тот же приём, что в PinchZoom).
    .maxPointers(1)
    .enabled(editable)
    .onStart(() => {
      bx.value = dx.value;
      by.value = dy.value;
    })
    .onUpdate((e) => {
      dx.value = clamp(bx.value + e.translationX / unitW, limit.minX, limit.maxX);
      dy.value = clamp(by.value + e.translationY / unitH, limit.minY, limit.maxY);
    })
    .onEnd(() => runOnJS(commit)());

  const pinch = Gesture.Pinch()
    .enabled(editable)
    .onStart(() => {
      bs.value = sc.value;
    })
    .onUpdate((e) => {
      sc.value = clamp(bs.value * e.scale, SCALE_MIN, SCALE_MAX);
    })
    .onEnd(() => runOnJS(commit)());

  const rotate = Gesture.Rotation()
    .enabled(editable)
    .onStart(() => {
      bd.value = deg.value;
    })
    .onUpdate((e) => {
      deg.value = clamp(bd.value + (e.rotation * 180) / Math.PI, -180, 180);
    })
    .onEnd(() => runOnJS(commit)());

  // Тап поднимает вещь над остальными. `Exclusive` с панорамой, а не одновременно: сдвиг на
  // полпикселя не должен считаться тапом, и наоборот. Панорама выигрывает, как только палец поехал.
  const tap = Gesture.Tap()
    .enabled(editable)
    .onEnd(() => runOnJS(raise)());

  /** Однопальцевая альтернатива пинчу: VoiceOver и TalkBack отдают increment/decrement свайпом
   *  одним пальцем, а «крупнее/мельче» на панели под сценой — тапом. Без этого пути режим
   *  раскладка недоступна для скринридера и для людей с моторными ограничениями (WCAG 2.5.1).
   *  Видимых кнопок размера больше нет (их снял владелец вместе с режимом), так что этот путь
   *  остался единственным — тем более снимать его нельзя. */
  const bump = (d: number) => {
    sc.value = clamp(sc.value + d, SCALE_MIN, SCALE_MAX);
    commit();
  };

  const style = useAnimatedStyle(() => ({
    transform: [
      { translateX: dx.value * unitW },
      { translateY: dy.value * unitH },
      { scale: sc.value },
      { rotate: `${baseDeg + deg.value}deg` },
    ],
  }));

  // Вне режима раскладки детектора жестов нет ВОВСЕ. Выключенный он тач не перехватывает, но
  // сцена ездит в списке внутри Pressable карточки, и лишний узел в этом дереве — риск ради
  // ничего: читающей сцене жесты не нужны никогда.
  if (!editable)
    return (
      <Animated.View style={[posStyle, style]}>{children}</Animated.View>
    );

  // Кайма растёт на одинаковую величину со всех сторон, поэтому центр, а с ним масштаб и поворот,
  // остаются на месте; вещи над ней (верх, платье — у них слой выше) касание забирают первыми.
  const pad = touchPadFor(size);
  return (
    <GestureDetector gesture={Gesture.Simultaneous(Gesture.Exclusive(pan, tap), pinch, rotate)}>
      <Animated.View
        style={[padPos(posStyle, pad), pad > 0 ? { padding: pad } : null, style]}
        accessibilityRole="adjustable"
        accessibilityLabel="Вещь на сцене"
        accessibilityHint="Тап выносит вперёд. Двигай пальцем. Двумя пальцами размер и поворот"
        accessibilityActions={[
          { name: 'increment', label: 'Крупнее' },
          { name: 'decrement', label: 'Мельче' },
        ]}
        onAccessibilityAction={(e) => bump(e.nativeEvent.actionName === 'increment' ? 0.1 : -0.1)}
      >
        {/* Внутренняя коробка ровно по вещи: метки «Отдана» и «+N» стоят от её краёв, а не от
            края каймы. */}
        {pad > 0 ? <View>{children}</View> : children}
      </Animated.View>
    </GestureDetector>
  );
}

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const T_ENTER = { duration: dur.d2, easing: EASING, reduceMotion: ReduceMotion.System } as const;
const T_EXIT = { duration: 200, easing: EASING, reduceMotion: ReduceMotion.System } as const;
const T_FADE = { duration: dur.d1, easing: EASING, reduceMotion: ReduceMotion.System } as const;

/** «Toss» landing: the garment drops onto the plate and settles — one-shot, no bounce.
 * D-98: задержка — стаггер слоёв «от тела наружу» (порядок = _CHAIN_ORDER примерки). */
const makeTossIn =
  (delay: number): EntryExitAnimationFunction =>
  () => {
    'worklet';
    return {
      initialValues: { opacity: 0, transform: [{ translateY: 36 }, { scale: 0.6 }] },
      animations: {
        opacity: withDelay(delay, withTiming(1, T_ENTER)),
        transform: [
          { translateY: withDelay(delay, withTiming(0, T_ENTER)) },
          { scale: withDelay(delay, withTiming(1, T_ENTER)) },
        ],
      },
    };
  };

const tossOut: EntryExitAnimationFunction = () => {
  'worklet';
  return {
    initialValues: { opacity: 1, transform: [{ translateY: 0 }, { scale: 1 }] },
    animations: {
      opacity: withTiming(0, T_EXIT),
      transform: [{ translateY: withTiming(24, T_EXIT) }, { scale: withTiming(0.85, T_EXIT) }],
    },
  };
};

/** Reduced-motion structural branch: transforms dropped, plain crossfade. Стаггер — хореография,
 * при reduce-motion её нет вовсе (delay игнорируется). */
const makeFadeIn =
  (_delay: number): EntryExitAnimationFunction =>
  () => {
    'worklet';
    return { initialValues: { opacity: 0 }, animations: { opacity: withTiming(1, T_FADE) } };
  };

const fadeOut: EntryExitAnimationFunction = () => {
  'worklet';
  return { initialValues: { opacity: 1 }, animations: { opacity: withTiming(0, T_FADE) } };
};

function bySlot(items: LookItem[], slot: LookSlot): WardrobeItem[] {
  return items.filter((i) => i.slot === slot).map((i) => i.item);
}

/** D-98: семантическая шкала слоёв. Порядок ровно как надевают: верхняя одежда под всем (она
 * выглядывает сбоку), низ под подолом, шов между низом и платьем, верх над низом, платье поверх
 * верха. Отрисовкой заведует ТОЛЬКО zIndex — поток в JSX идёт в другом порядке (см. column). */
const Z = { ground: 0, outer: 1, bottom: 2, seam: 3, top: 4, dress: 5 } as const;

/** Стаггер входа «от тела наружу» — тот же порядок, что у цепочки примерки (_CHAIN_ORDER). */
const LAYER_DELAY: Record<string, number> = {
  BOTTOM: 0,
  TOP: 50,
  DRESS: 100,
  OUTERWEAR: 145,
  FOOTWEAR: 185,
};

/** Preset corner scatter for BAG+ACCESSORY — deterministic, no randomness. Numbers ×k in compact. */
const ACC_POSE: { top?: number; bottom?: number; left?: number; right?: number; rotate: string }[] =
  [
    { top: 18, left: 16, rotate: '-12deg' },
    { top: 26, right: 18, rotate: '12deg' },
    { bottom: 24, left: 20, rotate: '12deg' },
    { bottom: 68, right: 14, rotate: '-12deg' },
  ];

interface GarmentProps {
  item: WardrobeItem;
  size: number;
  /** Абсолютная позиция вещи внутри полнокадровой обёртки. */
  posStyle: ViewStyle;
  /** Наклон из позы, в градусах. Складывается с ручным поворотом в одной трансформации. */
  baseDeg: number;
  animated: boolean; // full mode only — compact thumbnails are static
  reduce: boolean;
  wrapStyle?: StyleProp<ViewStyle>;
  showGivenChip: boolean;
  /** D-98 стаггер: задержка входа по слою (0 = мгновенно). Ненулевая только на первом
   * наполнении сцены — при добавлении одной вещи задержка читалась бы лагом. */
  delay?: number;
  /** Слой едет под платьем → «Отдана» переезжает в видимую нижнюю полосу хвоста. */
  chipAnchor?: 'top' | 'bottom';
  /** D-98 R4: «+N» на последней нарисованной мелочи — остальные не исчезают молча. */
  badge?: string;
  /** Плавный сдвиг слоя при смене состава (платье приехало → низ съезжает вниз). */
  layout?: ComponentProps<typeof Animated.View>['layout'];
  /** D-119: ручная раскладка вещи (дельта к позе). Названо `place`, а не `layout`: имя `layout`
   * у этого компонента уже занято layout-переходом Reanimated. */
  place?: LookLayout | null;
  unitW?: number;
  unitH?: number;
  limit?: { minX: number; maxX: number; minY: number; maxY: number };
  editable?: boolean;
  onCommit?: (id: number, layout: LookLayout) => void;
  onRaise?: (id: number) => void;
}

/** One garment on the stage: keyed Animated.View (toss in / drop out) around the posed cutout.
 * given_away → dimmed photo + a tiny «Отдана» chip stamped on its corner (full mode). */
function Garment({
  item,
  size,
  posStyle,
  baseDeg,
  animated,
  reduce,
  wrapStyle,
  showGivenChip,
  delay = 0,
  chipAnchor = 'top',
  badge,
  layout,
  place = null,
  unitW = 1,
  unitH = 1,
  limit = { minX: -LAYOUT_CLAMP, maxX: LAYOUT_CLAMP, minY: -LAYOUT_CLAMP, maxY: LAYOUT_CLAMP },
  editable = false,
  onCommit,
  onRaise,
}: GarmentProps) {
  return (
    <Animated.View
      entering={animated ? (reduce ? makeFadeIn(delay) : makeTossIn(delay)) : undefined}
      exiting={animated ? (reduce ? fadeOut : tossOut) : undefined}
      layout={layout}
      // ОБЁРТКА ВО ВЕСЬ КАДР и сквозная для касаний — это и есть починка «не могу перетащить
      // пальто» (owner 2026-08-26). Раньше обёртка стояла на месте вещи ПО РАСКЛАДКЕ и не
      // двигалась вместе с ней: сдвинутая картинка уезжала за границы собственного родителя, а
      // туда палец не доходит (iOS не спускается в детей вне своих границ). Вдобавок пустая
      // обёртка соседа перехватывала касание над лежащей ниже вещью. Полнокадровая обёртка
      // снимает оба: вещь всегда внутри родителя, а `box-none` убирает саму обёртку из очереди
      // попадания — мишенью остаётся только картинка.
      pointerEvents="box-none"
      style={[styles.layer, wrapStyle]}
    >
      <Movable
        // Ключ из самих значений раскладки: внешняя правка пересоздаёт слой с новым началом
        // отсчёта (см. комментарий в `Movable`).
        key={`${place?.dx ?? 0}:${place?.dy ?? 0}:${place?.scale ?? 1}:${place?.deg ?? 0}`}
        id={item.id}
        layout={place}
        unitW={unitW}
        unitH={unitH}
        limit={limit}
        baseDeg={baseDeg}
        posStyle={posStyle}
        size={size}
        editable={editable}
        onCommit={onCommit}
        onRaise={onRaise}
      >
        <Img
          uri={item.photo}
          style={[{ width: size, height: size }, item.given_away ? styles.givenPhoto : null]}
          contentFit="contain"
          recyclingKey={`ls-${item.id}`}
        />
        {item.given_away && showGivenChip ? (
          <View style={chipAnchor === 'bottom' ? styles.givenChipLow : styles.givenChip}>
            <Text style={styles.givenChipText}>Отдана</Text>
          </View>
        ) : null}
        {badge != null ? (
          <View style={styles.plusBadge}>
            <Text style={styles.plusBadgeText}>{badge}</Text>
          </View>
        ) : null}
      </Movable>
    </Animated.View>
  );
}

/**
 * The «сцена»: garments composed into a deterministic flat-lay pose on a neutral surface plate —
 * колонна слоёв (низ → верх → платье поверх них, D-98), outerwear peeking from the left, footwear
 * kicked to the bottom-right corner, small pieces scattered at preset corners. Enter/exit is a toss
 * (reduced motion → crossfade); the «ОБРАЗ СОБРАН» stamp ceremony fires on the stampVisible
 * rising edge and never blocks touches.
 */
/** База компактной сцены: при масштабе 0.38 даёт исторические 86×108. */
const COMPACT_BASE = { w: 226, h: 284 } as const;

export function LookStage({
  items,
  compact = false,
  compactScale = 0.38,
  width,
  stampVisible = false,
  mannequin = true,
  editable = false,
  onLayoutChange,
  onRaise,
}: LookStageProps) {
  const reduce = useReducedMotion();
  // Размер кадра нужен ровно для одного: посчитать, докуда вещи можно доехать, не выйдя за край.
  // Единицы самого сдвига от кадра НЕ зависят (см. `MovableProps.unitW`).
  const [box, setBox] = useState({ w: 0, h: 0 });

  // Стаггер — только на ПЕРВОМ наполнении сцены (открыли сохранённый образ). Дальше вещи
  // добавляют по одной, и задержка читалась бы лагом. setState в колбэке таймера — проектный
  // паттерн (прямой setState в теле эффекта запрещён линтом).
  const [settled, setSettled] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setSettled(true), 0);
    return () => clearTimeout(t);
  }, []);
  const stagger = !settled && !reduce && !compact;
  // Слои теперь не размонтируются при добавлении платья, а меняют отступ — без layout-перехода
  // они бы щёлкнули. В compact и при reduce-motion не вешаем (спека: риск дрожания на слабых).
  const colLayout =
    compact || reduce ? undefined : LinearTransition.duration(220).easing(EASING);

  // ---- stamp ceremony (self-managed: rising edge → in → hold → out; cancel on unmount) ----
  const stampOpacity = useSharedValue(0);
  const stampScale = useSharedValue(1);
  const holdTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const prevStamp = useRef(false);

  useEffect(() => {
    const rising = stampVisible && !prevStamp.current;
    prevStamp.current = stampVisible;
    if (!rising || compact) return;
    if (holdTimer.current != null) clearTimeout(holdTimer.current);
    if (reduce) {
      // structural branch: no scale — fade in, hold longer, fade out
      stampScale.value = 1;
      stampOpacity.value = withTiming(1, T_FADE);
      holdTimer.current = setTimeout(() => {
        stampOpacity.value = withTiming(0, T_FADE);
      }, dur.d1 + 1200);
    } else {
      stampScale.value = 1.15;
      stampScale.value = withTiming(1, T_ENTER);
      stampOpacity.value = withTiming(1, T_ENTER);
      holdTimer.current = setTimeout(() => {
        stampOpacity.value = withTiming(0, T_ENTER);
      }, dur.d2 + 900);
    }
  }, [stampVisible, compact, reduce, stampOpacity, stampScale]);

  useEffect(
    () => () => {
      if (holdTimer.current != null) clearTimeout(holdTimer.current);
    },
    [],
  );

  const stampStyle = useAnimatedStyle(() => ({
    opacity: stampOpacity.value,
    transform: [{ scale: stampScale.value }],
  }));

  // ---- deterministic pose ----
  // Ширина колонки главнее константы масштаба: см. комментарий у пропа `width`.
  const kCompact = width != null ? width / COMPACT_BASE.w : compactScale;
  const k = compact ? kCompact : 1; // compact = same composition, scaled down
  const dress = bySlot(items, 'DRESS')[0];
  const top = bySlot(items, 'TOP')[0];
  const bottom = bySlot(items, 'BOTTOM')[0];
  const outerwear = bySlot(items, 'OUTERWEAR')[0];
  const footwear = bySlot(items, 'FOOTWEAR')[0];
  const smallAll = [...bySlot(items, 'BAG'), ...bySlot(items, 'ACCESSORY')];
  const small = smallAll.slice(0, 4);

  const dressSize = Math.round(170 * k);
  const bodySize = Math.round(150 * k);
  const footSize = Math.round(92 * k);
  // D-98 R3: плотная сцена — мелочь мельче, иначе углы наезжают на колонну.
  const pieces =
    (top ? 1 : 0) + (dress ? 1 : 0) + (bottom ? 1 : 0) + (outerwear ? 1 : 0) + (footwear ? 1 : 0);
  const accSize = Math.round((pieces + small.length <= 4 ? 46 : pieces + small.length <= 6 ? 42 : 38) * k);

  /**
   * D-98: КОЛОННА СЛОЁВ вместо ветки «платье соло». Порядок в потоке — TOP → DRESS → BOTTOM
   * (платье надето поверх верха, но его подол закрывает пояс низа), порядок отрисовки — целиком
   * на zIndex. ЭТО НЕ ОПЕЧАТКА: поток и z намеренно расходятся, «наводить порядок» нельзя.
   * Раньше при наличии платья верх/низ/верхняя одежда не рисовались вовсе — с разрешёнными
   * слоистыми образами это молча прятало бы вещи образа.
   * Отступ начисляется члену колонны, только если сверху кто-то есть; сумма перекрытий держит
   * высоту колонны ≤ 272 при любом составе (= высота старого «верх+низ»).
   */
  const column: {
    slot: LookSlot;
    item: WardrobeItem;
    size: number;
    dx: number;
    rot: string;
    mt: number;
    z: number;
  }[] = [];
  if (top != null)
    column.push({
      slot: 'TOP',
      item: top,
      size: bodySize,
      dx: Math.round((dress != null ? -14 : -8) * k),
      rot: dress != null ? '-6deg' : '-4deg',
      mt: 0,
      z: Z.top,
    });
  if (dress != null)
    column.push({
      slot: 'DRESS',
      item: dress,
      size: dressSize,
      dx: 0,
      rot: '-2deg',
      mt: top != null ? Math.round(-100 * k) : 0,
      z: Z.dress,
    });
  if (bottom != null)
    column.push({
      slot: 'BOTTOM',
      item: bottom,
      size: bodySize,
      dx: Math.round((dress != null ? 16 : 10) * k),
      rot: dress != null ? '5deg' : '2.5deg',
      mt: Math.round((dress != null ? -98 : top != null ? -28 : 0) * k),
      z: Z.bottom,
    });

  // Верхняя одежда БЕЗ колонны — она сама и есть колонна: кладём её членом, чтобы позиция считалась
  // одной формулой, а не отдельной веткой.
  if (outerwear != null && column.length === 0)
    column.push({
      slot: 'OUTERWEAR',
      item: outerwear,
      size: bodySize,
      dx: 0,
      rot: '-6deg',
      mt: 0,
      z: Z.outer,
    });
  const outerPeeks = outerwear != null && column.some((m) => m.slot !== 'OUTERWEAR');

  const colWidth = dress != null ? dressSize : bodySize;
  /** Высота колонны — сумма ростов с перекрытиями, ровно как её считал flex до перехода на
   *  абсолютные позиции. От неё отсчитывается верх каждой вещи. */
  const colH = column.reduce((s, m) => s + m.mt + m.size, 0);
  /** Единицы ручного сдвига: база сцены × её масштаб (см. `MovableProps.unitW`). */
  const unitW = COMPACT_BASE.w * k;
  const unitH = COMPACT_BASE.h * k;
  // Раскладка приходит на вещи образа; сцена рисует вещи по слотам, поэтому нужен доступ по id.
  const placeById = new Map(items.map((li) => [li.item.id, li.layout ?? null]));
  const moveProps = (id: number) => ({
    place: placeById.get(id) ?? null,
    unitW,
    unitH,
    editable,
    onCommit: onLayoutChange,
    onRaise,
  });
  /**
   * Пределы сдвига конкретной вещи: сколько ей осталось до каждого края кадра.
   * `cx`/`cy` — где центр вещи относительно центра кадра ДО ручного сдвига.
   */
  const limitFor = (cx: number, cy: number, size: number) => {
    if (box.w === 0 || box.h === 0)
      return { minX: -LAYOUT_CLAMP, maxX: LAYOUT_CLAMP, minY: -LAYOUT_CLAMP, maxY: LAYOUT_CLAMP };
    // Половине вещи разрешаем свеситься за край: прижать её вплотную к краю человек хочет чаще,
    // чем оставить ровно внутри, а половина всегда остаётся видимой и достижимой пальцем.
    const rx = Math.max(0, box.w / 2 - size / 4);
    const ry = Math.max(0, box.h / 2 - size / 4);
    // И не дальше серверной границы (±1 доля, `lib/lookLayout`). Кадр в конструкторе шире базы
    // сцены, и мелочь из угла тащилась на 1,3 доли: сервер отвечал 422 на весь набор, и образ
    // переставал сохраняться (прод 01.10).
    const s = LAYOUT_BOUNDS.shift;
    const bound = (v: number) => Math.max(-s, Math.min(s, v));
    return {
      minX: bound((-rx - cx) / unitW),
      maxX: bound((rx - cx) / unitW),
      minY: bound((-ry - cy) / unitH),
      maxY: bound((ry - cy) / unitH),
    };
  };

  /** Слой вещи: вынесенная тапом встаёт ВЫШЕ всей семантической шкалы, и чем позже её тронули,
   *  тем выше. Не тронутая берёт свой семантический слой (D-98) без изменений. */
  const zOf = (id: number, semantic: number) => {
    const z = placeById.get(id)?.z;
    return z != null ? RAISED_Z + z : semantic;
  };
  const animated = !compact;
  const showChip = !compact;
  const empty = items.length === 0;
  // Шов-тень в месте контакта подола платья и хвоста низа: даже когда длинное платье закрывает
  // юбку целиком, глаз видит два объекта, а не один силуэт (спека impeccable §5).
  const seam = dress != null && bottom != null && !compact;
  const hiddenSmalls = smallAll.length - small.length;
  // Манекен нужен там, где на него есть что надеть. Одна сумка на фигуре — не образ, а фигура с
  // сумкой рядом: показывать лекало ради этого значит обещать наряд, которого нет.
  const wearing = top != null || bottom != null || dress != null || outerwear != null;

  return (
    <View
      onLayout={(e) => {
        const { width: w, height: h } = e.nativeEvent.layout;
        setBox((prev) => (prev.w === w && prev.h === h ? prev : { w, h }));
      }}
      style={[
        styles.frame,
        compact
          ? [
              styles.frameCompact,
              {
                width: Math.round(COMPACT_BASE.w * kCompact),
                height: Math.round(COMPACT_BASE.h * kCompact),
              },
            ]
          : styles.frameFull,
      ]}
    >
      {mannequin && wearing ? (
        <View style={styles.mannequinWrap} pointerEvents="none">
          <ExpoImage
            source={MANNEQUIN}
            style={styles.mannequin}
            contentFit="contain"
            tintColor={color.primarySoft}
          />
        </View>
      ) : null}
      {empty ? (
        compact ? (
          <View style={styles.ghost} />
        ) : (
          <Text style={styles.hint}>Выбери вещи ниже — они соберутся в образ</Text>
        )
      ) : (
        <>
          {/* КАЖДАЯ вещь — свой слой во весь кадр. Общего контейнера колонны больше нет: он резал
              попадание пальца по своим границам, а вещь после сдвига оказывалась снаружи. Позиции
              считаются от центра кадра теми же числами, что раньше давал flex, — композиция не
              меняется, меняется только то, кто кому родитель. */}
          {outerPeeks && outerwear != null ? (
            // Верхняя одежда выглядывает слева и лежит под всеми слоями (D-98).
            <Garment
              key={`g-${outerwear.id}`}
              item={outerwear}
              {...moveProps(outerwear.id)}
              size={bodySize}
              limit={limitFor(
                -Math.round(colWidth / 2 + 34 * k) + bodySize / 2,
                -Math.round(colH / 2 + 6 * k) + bodySize / 2,
                bodySize,
              )}
              posStyle={{
                position: 'absolute',
                left: '50%',
                top: '50%',
                marginLeft: -Math.round(colWidth / 2 + 34 * k),
                marginTop: -Math.round(colH / 2 + 6 * k),
              }}
              baseDeg={-6}
              animated={animated}
              reduce={reduce}
              delay={stagger ? LAYER_DELAY.OUTERWEAR : 0}
              layout={colLayout}
              wrapStyle={{ zIndex: zOf(outerwear.id, Z.outer) }}
              showGivenChip={showChip}
            />
          ) : null}
          {column.map((m, i) => {
            const run = column.slice(0, i).reduce((s, x) => s + x.mt + x.size, 0) + m.mt;
            return (
              <Garment
                key={`g-${m.item.id}`}
                item={m.item}
                {...moveProps(m.item.id)}
                size={m.size}
                limit={limitFor(m.dx, Math.round(-colH / 2 + run) + m.size / 2, m.size)}
                posStyle={{
                  position: 'absolute',
                  left: '50%',
                  top: '50%',
                  marginLeft: Math.round(-m.size / 2 + m.dx),
                  marginTop: Math.round(-colH / 2 + run),
                }}
                baseDeg={parseFloat(m.rot)}
                animated={animated}
                reduce={reduce}
                delay={stagger ? (LAYER_DELAY[m.slot] ?? 0) : 0}
                layout={colLayout}
                wrapStyle={{ zIndex: zOf(m.item.id, m.z) }}
                chipAnchor={m.slot === 'BOTTOM' && dress != null ? 'bottom' : 'top'}
                showGivenChip={showChip}
              />
            );
          })}
          {seam ? (
            <View
              pointerEvents="none"
              style={[
                styles.seam,
                { marginTop: Math.round(colH / 2 - 46 * k - 12), marginLeft: -52 },
              ]}
            />
          ) : null}

          {footwear != null ? (
            <Garment
              key={`g-${footwear.id}`}
              item={footwear}
              {...moveProps(footwear.id)}
              size={footSize}
              limit={limitFor(
                box.w / 2 - 18 * k - footSize / 2,
                box.h / 2 - 24 * k - footSize / 2,
                footSize,
              )}
              posStyle={{
                position: 'absolute',
                right: Math.round(18 * k),
                bottom: Math.round(24 * k),
              }}
              baseDeg={-10}
              animated={animated}
              reduce={reduce}
              delay={stagger ? LAYER_DELAY.FOOTWEAR : 0}
              wrapStyle={{ zIndex: zOf(footwear.id, Z.ground) }}
              showGivenChip={showChip}
            />
          ) : null}

          {small.map((it, i) => {
            const preset = ACC_POSE[i];
            if (preset == null) return null; // slice(0,4) guarantees a preset, но TS этого не знает
            // D-98 R2: занятый угол выбывает из пула — верхний левый пресет лежит в боксе
            // верхней одежды, нижний правый — на обуви (конфликт был и до слоёв).
            const p =
              i === 0 && outerwear != null
                ? { top: 158, left: 12, rotate: '-9deg' }
                : i === 3 && footwear != null
                  ? { ...preset, bottom: 128 }
                  : preset;
            return (
              <Garment
                key={`g-${it.id}`}
                item={it}
                {...moveProps(it.id)}
                size={accSize}
                limit={limitFor(
                  p.left != null
                    ? p.left * k + accSize / 2 - box.w / 2
                    : box.w / 2 - (p.right ?? 0) * k - accSize / 2,
                  p.top != null
                    ? p.top * k + accSize / 2 - box.h / 2
                    : box.h / 2 - (p.bottom ?? 0) * k - accSize / 2,
                  accSize,
                )}
                posStyle={{
                  position: 'absolute',
                  top: p.top != null ? Math.round(p.top * k) : undefined,
                  bottom: p.bottom != null ? Math.round(p.bottom * k) : undefined,
                  left: p.left != null ? Math.round(p.left * k) : undefined,
                  right: p.right != null ? Math.round(p.right * k) : undefined,
                }}
                baseDeg={parseFloat(p.rotate)}
                animated={animated}
                reduce={reduce}
                delay={stagger ? 220 + 24 * i : 0}
                // D-98 R4: то, что не поместилось, честно считается на последней мелочи —
                // молча съедать вещи образа нельзя (та же болезнь, что «платье соло»).
                badge={i === small.length - 1 && hiddenSmalls > 0 ? `+${hiddenSmalls}` : undefined}
                wrapStyle={{ zIndex: zOf(it.id, Z.ground) }}
                showGivenChip={false}
              />
            );
          })}
        </>
      )}

      {!compact ? (
        // штамп-церемония: поверх всего, но никогда не перехватывает тач
        <Animated.View pointerEvents="none" style={[styles.stampOverlay, stampStyle]}>
          <View style={styles.stamp}>
            <Text style={styles.stampText}>ОБРАЗ СОБРАН</Text>
          </View>
        </Animated.View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  // Слой одной вещи: во весь кадр, сквозной для касаний. См. комментарий в `Garment`.
  layer: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0 },
  frame: {
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  frameFull: {
    borderRadius: radius.block,
    // D-98: 272 (максимальная колонна при любом составе) + 2×20 padding. Высота сцены стала
    // константой — раньше она прыгала 300↔312 между «платьем соло» и «верх+низ».
    minHeight: 312,
    paddingVertical: 20,
    ...shadow.card,
  },
  // Размер компактной рамки выведен из масштаба, а не задан числом: 86×108 — это ровно
  // 226×284 при 0.38, и разъезд числа с масштабом обрезал бы вещи по краям.
  frameCompact: { borderRadius: radius.md },
  // Лекало вписано в кадр целиком и приглушено: это подложка, а не картинка. Ниже вещей по
  // порядку отрисовки — лежит первым в потоке и не имеет zIndex, все слои вещей выше.
  mannequinWrap: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  mannequin: { width: '100%', height: '92%', opacity: 0.5 },
  // z-порядок — единая шкала Z (см. верх файла); поток в JSX намеренно другой.
  zOuterSolo: { zIndex: Z.outer },
  outerWrap: { position: 'absolute', zIndex: Z.outer },
  // Шов: контакт подола платья и хвоста низа. Обычная View с цветом, НЕ тень — elevation на
  // Android переопределил бы zIndex слоёв (спека, риск 3).
  seam: {
    position: 'absolute',
    left: '50%',
    top: '50%',
    width: 105,
    height: 12,
    borderRadius: radius.pill,
    backgroundColor: 'rgba(124,51,80,0.10)',
    transform: [{ scaleY: 0.5 }, { rotate: '-2deg' }],
    zIndex: Z.seam,
  },
  footWrap: { position: 'absolute', alignItems: 'center' },
  givenPhoto: { opacity: 0.45 },
  givenChip: {
    position: 'absolute',
    top: 2,
    right: -6,
    backgroundColor: 'rgba(39,33,40,0.82)', // ink @ 0.82
    borderRadius: radius.pill,
    paddingHorizontal: 7,
    paddingVertical: 3,
    transform: [{ rotate: '-16deg' }],
  },
  givenChipText: { fontFamily: font.semibold, fontSize: 10, color: color.white },
  // Низ под платьем: чип переезжает в видимую полосу хвоста, иначе его не видно вообще.
  givenChipLow: {
    position: 'absolute',
    bottom: 2,
    right: -6,
    backgroundColor: 'rgba(39,33,40,0.82)',
    borderRadius: radius.pill,
    paddingHorizontal: 7,
    paddingVertical: 3,
    transform: [{ rotate: '-16deg' }],
  },
  plusBadge: {
    position: 'absolute',
    bottom: -6,
    right: -8,
    backgroundColor: 'rgba(39,33,40,0.82)',
    borderRadius: radius.pill,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  plusBadgeText: { fontFamily: font.semibold, fontSize: 10, color: color.white },
  hint: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
    paddingHorizontal: 32,
  },
  // compact empty: пунктирный «силуэт платья» вместо текста
  ghost: {
    width: 34,
    height: 46,
    borderRadius: 12,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: color.line,
  },
  stampOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 10,
  },
  stamp: {
    backgroundColor: color.accentTint,
    borderColor: color.accentDeep,
    borderWidth: 1.5,
    borderRadius: radius.sm,
    paddingHorizontal: 18,
    paddingVertical: 10,
    transform: [{ rotate: '-8deg' }],
  },
  stampText: {
    fontFamily: font.bold,
    fontSize: 14,
    color: color.accentDeep,
    letterSpacing: 1,
  },
});
