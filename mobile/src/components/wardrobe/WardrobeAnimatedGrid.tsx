/* eslint-disable react-hooks/immutability -- Reanimated shared values мутируются внутри
   gesture-worklet'ов и эффектов — штатный паттерн reanimated (прецедент: SwipeDeck). */
import type { ReactNode } from 'react';
import { memo, useCallback, useEffect, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import type { LayoutRectangle } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import Animated, {
  Easing,
  FadeInDown,
  LinearTransition,
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
  ZoomIn,
} from 'react-native-reanimated';

import { haptics } from '../../lib/haptics';
import { dragPointIn, nearestCellIndex } from './gridGeometry';
import { easeOut } from '../../theme';

/**
 * D-95 «Комод»: грид с анимацией вставки/удаления (owner 2026-08-15: «это же простая анимация
 * списка») — flex-wrap + reanimated layout-transitions: вещи открытого ящика вставляются за ним
 * (ZoomIn со ступенькой), соседи плавно съезжают (LinearTransition), закрытие — FadeOut на месте.
 * Прерывания безопасны (transition продолжает с текущей позиции).
 *
 * ПЕРЕТАСКИВАНИЕ (owner 2026-08-16): вещь из открытого ящика тащится long-press'ом на ЛЮБОЙ
 * ящик (открытый или закрытый) — под пальцем ящик-цель подрастает, отпускание отдаёт дроп
 * родителю (смена категории). Long-press-активация не конфликтует со скроллом.
 *
 * КООРДИНАТЫ ЦЕЛИ СЧИТАЮТСЯ ОТ САМОЙ ПЛИТКИ, а не от пальца, и это не стилистика (баг 2026-08-24).
 * Раньше палец приходил в абсолютных координатах экрана и переводился в координаты грида через
 * `measureInWindow`, замеренный ОДИН раз в `onLayout`. Грид лежит внутри `ScrollView` под высоким
 * машхедом; `onLayout` при прокрутке не срабатывает, поэтому после первого же скролла точка
 * отсчёта уезжала ровно на величину прокрутки и попадание уходило на ряд-другой мимо. Сверху
 * накладывался вход сцены `FadeInRight` (стартовый `translateX: 25`), из-за которого замер был
 * смещён по горизонтали на пятую часть ячейки всё время жизни экрана.
 *
 * Теперь берётся центр перетаскиваемой ячейки из реестра `onLayout` плюс смещение жеста. И то и
 * другое живёт В КООРДИНАТАХ ГРИДА, поэтому прокрутка, анимации входа и позиция экрана на попадание
 * не влияют вовсе. Ровно так же устроено перетаскивание ящиков в `DrawerEditGrid` — единственная
 * часть комода, которая работала.
 *
 * FlatList не подходит (numColumns-ограничение itemLayoutAnimation); виртуализации нет осознанно
 * (§4.7-контракт снят: комод + одна категория = десятки ячеек). Reduce-motion гасит всё.
 */

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const MOVE_MS = 240;
const COLS = 3;
const COL_GAP = 10;

export interface AnimatedGridCell {
  key: string;
  element: ReactNode;
  /** Вещь открытого ящика — вход со ступенькой каскада вставки. */
  spawnFromKey?: string;
  /** Каскад первого наполнения (замок §4.7 живёт у родителя): задержка drop-in, undefined = без. */
  introDelayMs?: number;
  /** D-95 drag: id вещи — ячейку можно утащить на ящик. */
  dragId?: number;
}

interface Props {
  cells: AnimatedGridCell[];
  /** Дроп вещи на ящик: id вещи + ключ ячейки ящика (`d:<drawerKey>`). */
  onDropItem?: (id: number, drawerCellKey: string) => void;
  /** D-95: перестановка вещи ВНУТРИ открытого шкафа — id + целевой индекс сетки. Когда задан,
   * драг работает в режиме reorder (dropp на любую ячейку/пустоту = позиция). */
  onReorderItem?: (id: number, toIndex: number) => void;
}

function isDrawerTarget(key: string): boolean {
  return key.startsWith('d:') && key !== 'd:create';
}

export function WardrobeAnimatedGrid({ cells, onDropItem, onReorderItem }: Props) {
  // Точная ширина ячейки из замера контейнера (проценты + px-зазоры не делятся на 3 без
  // переполнения — грид падал в 2 колонки).
  const [width, setWidth] = useState(0);
  const cellW = width > 0 ? Math.floor((width - COL_GAP * (COLS - 1)) / COLS) : 0;

  // Реестр позиций ячеек В КООРДИНАТАХ ГРИДА (из onLayout). Позиция грида на экране здесь не
  // нужна и намеренно не хранится — см. «КООРДИНАТЫ ЦЕЛИ» в шапке.
  const cellRects = useRef<Map<string, LayoutRectangle>>(new Map());

  const [draggingKey, setDraggingKey] = useState<string | null>(null);
  const [hoverKey, setHoverKey] = useState<string | null>(null);

  const onCellLayout = useCallback((key: string, rect: LayoutRectangle) => {
    cellRects.current.set(key, rect);
  }, []);
  // Реестр без призраков: rect исчезнувшей ячейки (пропавший «Другое») не должен ловить дропы.
  useEffect(() => {
    const alive = new Set(cells.map((c) => c.key));
    for (const k of cellRects.current.keys()) if (!alive.has(k)) cellRects.current.delete(k);
  }, [cells]);

  /** Точка перетаскивания, или `null`, если ячейку ещё не успели замерить (первый кадр). */
  const dragPoint = useCallback((key: string, dx: number, dy: number) => {
    const r = cellRects.current.get(key);
    return r == null ? null : dragPointIn(r, dx, dy);
  }, []);

  const hitDrawer = useCallback(
    (key: string, dx: number, dy: number): string | null => {
      const p = dragPoint(key, dx, dy);
      if (p == null) return null;
      for (const [k, r] of cellRects.current) {
        if (!isDrawerTarget(k)) continue;
        if (p.x >= r.x && p.x <= r.x + r.width && p.y >= r.y && p.y <= r.y + r.height) return k;
      }
      return null;
    },
    [dragPoint],
  );

  // Индексы ячеек по ключу — для reorder-дропа (эффект, не рендер: линт refs).
  const cellIndex = useRef<Map<string, number>>(new Map());
  useEffect(() => {
    cellIndex.current = new Map(cells.map((c, i) => [c.key, i]));
  }, [cells]);
  /** Ближайшая ячейка — см. `nearestCellIndex`. У ящиков (`hitDrawer`) наоборот сохранено строгое
   * попадание: бросок в пустоту там ОБЯЗАН ничего не менять, иначе вещь сменит категорию от
   * неточного движения. */
  const nearestIndex = useCallback(
    (key: string, dx: number, dy: number): number | null => {
      const p = dragPoint(key, dx, dy);
      if (p == null) return null;
      const centers: { index: number; cx: number; cy: number }[] = [];
      for (const [k, r] of cellRects.current) {
        const index = cellIndex.current.get(k);
        if (index == null) continue;
        centers.push({ index, cx: r.x + r.width / 2, cy: r.y + r.height / 2 });
      }
      return nearestCellIndex(centers, p);
    },
    [dragPoint],
  );

  /** Ключ ячейки по индексу — для подсветки цели во время перетаскивания. */
  const keyAtIndex = useCallback(
    (idx: number | null): string | null => {
      if (idx == null) return null;
      return cells[idx]?.key ?? null;
    },
    [cells],
  );

  const onDragStart = useCallback((key: string) => {
    haptics.tick();
    setDraggingKey(key);
  }, []);
  // Последняя подсвеченная цель — чтобы тикать хаптикой на СМЕНЕ цели, а не на каждом кадре
  // жеста (setHoverKey асинхронен, сравнивать с ним нельзя).
  const lastHover = useRef<string | null>(null);

  const onDragMove = useCallback(
    (key: string, dx: number, dy: number) => {
      // Подсветка цели нужна В ОБОИХ режимах. Раньше в режиме перестановки здесь стоял ранний
      // выход, и во время перетаскивания не происходило ровно ничего: ни подсветки, ни разъезда
      // соседей. Человек поднимал вещь, вёл её, отпускал — и плитка уезжала обратно в точку, из
      // которой её взяли (снап-бэк ниже). Снаружи это читалось как «драг не работает», даже когда
      // перестановка на самом деле применялась.
      const target =
        onReorderItem != null ? keyAtIndex(nearestIndex(key, dx, dy)) : hitDrawer(key, dx, dy);
      if (target !== lastHover.current) {
        lastHover.current = target;
        if (target != null) haptics.tick();
      }
      setHoverKey(target);
    },
    [hitDrawer, keyAtIndex, nearestIndex, onReorderItem],
  );
  const onDragEnd = useCallback(
    (dragId: number | undefined, key: string, dx: number, dy: number) => {
      setDraggingKey(null);
      setHoverKey(null);
      lastHover.current = null;
      if (dragId == null) return;
      if (onReorderItem != null) {
        // Перестановка внутри шкафа: БЛИЖАЙШАЯ ячейка, не строгое попадание (см. nearestIndex).
        const idx = nearestIndex(key, dx, dy);
        if (idx != null) onReorderItem(dragId, idx);
        return;
      }
      const target = hitDrawer(key, dx, dy);
      if (target != null) onDropItem?.(dragId, target);
    },
    [hitDrawer, nearestIndex, onDropItem, onReorderItem],
  );
  const onDragCancel = useCallback(() => {
    setDraggingKey(null);
    setHoverKey(null);
  }, []);

  let spawnOrder = 0;
  return (
    <View style={styles.wrap} onLayout={(e) => setWidth(e.nativeEvent.layout.width)}>
      {cellW <= 0
        ? null
        : cells.map((c) => {
            const spawnDelay = c.spawnFromKey != null ? Math.min(spawnOrder++, 12) * 36 : 0;
            return (
              <GridCell
                key={c.key}
                cell={c}
                cellW={cellW}
                spawnDelay={spawnDelay}
                dragging={draggingKey === c.key}
                hovered={hoverKey === c.key}
                draggable={c.dragId != null && (onDropItem != null || onReorderItem != null)}
                onCellLayout={onCellLayout}
                onDragStart={onDragStart}
                onDragMove={onDragMove}
                onDragEnd={onDragEnd}
                onDragCancel={onDragCancel}
              />
            );
          })}
    </View>
  );
}

interface CellProps {
  cell: AnimatedGridCell;
  cellW: number;
  spawnDelay: number;
  dragging: boolean;
  hovered: boolean;
  draggable: boolean;
  onCellLayout: (key: string, rect: LayoutRectangle) => void;
  onDragStart: (key: string) => void;
  onDragMove: (key: string, dx: number, dy: number) => void;
  onDragEnd: (dragId: number | undefined, key: string, dx: number, dy: number) => void;
  onDragCancel: () => void;
}

const GridCell = memo(function GridCell({
  cell,
  cellW,
  spawnDelay,
  dragging,
  hovered,
  draggable,
  onCellLayout,
  onDragStart,
  onDragMove,
  onDragEnd,
  onDragCancel,
}: CellProps) {
  const tx = useSharedValue(0);
  const ty = useSharedValue(0);
  const lift = useSharedValue(0);
  const hover = useSharedValue(0);

  // Подсветка ящика-цели под пальцем: мягкий рост.
  useEffect(() => {
    hover.value = withTiming(hovered ? 1 : 0, { duration: 140, easing: EASING });
  }, [hovered, hover]);
  // Подъём утащенной вещи; отпустили мимо — съезжает на место.
  useEffect(() => {
    lift.value = withTiming(dragging ? 1 : 0, { duration: 160, easing: EASING });
    if (!dragging) {
      tx.value = withTiming(0, { duration: 200, easing: EASING });
      ty.value = withTiming(0, { duration: 200, easing: EASING });
    }
  }, [dragging, lift, tx, ty]);

  const pan = Gesture.Pan()
    .enabled(draggable)
    .activateAfterLongPress(220)
    .onStart(() => {
      runOnJS(onDragStart)(cell.key);
    })
    .onUpdate((e) => {
      tx.value = e.translationX;
      ty.value = e.translationY;
      runOnJS(onDragMove)(cell.key, e.translationX, e.translationY);
    })
    .onEnd((e) => {
      runOnJS(onDragEnd)(cell.dragId, cell.key, e.translationX, e.translationY);
    })
    .onFinalize((_e, success) => {
      if (!success) runOnJS(onDragCancel)();
    });

  const innerStyle = useAnimatedStyle(() => ({
    transform: [
      { translateX: tx.value },
      { translateY: ty.value },
      { scale: 1 + lift.value * 0.06 + hover.value * 0.07 },
    ],
  }));

  return (
    <Animated.View
      style={[{ width: cellW }, dragging ? styles.cellDragging : null]}
      layout={LinearTransition.duration(MOVE_MS).easing(EASING).reduceMotion(ReduceMotion.System)}
      entering={
        cell.spawnFromKey != null
          ? ZoomIn.duration(220).delay(spawnDelay).easing(EASING).reduceMotion(ReduceMotion.System)
          : cell.introDelayMs != null
            ? FadeInDown.duration(320)
                .delay(cell.introDelayMs)
                .easing(EASING)
                .reduceMotion(ReduceMotion.System)
            : undefined
      }
      // exiting НЕТ осознанно (owner 2026-08-16): reanimated рисует exit-снапшот на нативном
      // слое даже при ремаунте родителя — уходящие вещи «дотаивали» поверх нового вида. Смена
      // сцены и удаление — мгновенные.
      onLayout={(e) => onCellLayout(cell.key, e.nativeEvent.layout)}
    >
      <GestureDetector gesture={pan}>
        <Animated.View style={innerStyle}>{cell.element}</Animated.View>
      </GestureDetector>
    </Animated.View>
  );
});

const styles = StyleSheet.create({
  wrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    columnGap: COL_GAP,
    rowGap: 14,
  },
  cellDragging: { zIndex: 3, elevation: 3 },
});
