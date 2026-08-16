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
import { easeOut } from '../../theme';

/**
 * D-95 «Комод»: грид с анимацией вставки/удаления (owner 2026-08-15: «это же простая анимация
 * списка») — flex-wrap + reanimated layout-transitions: вещи открытого ящика вставляются за ним
 * (ZoomIn со ступенькой), соседи плавно съезжают (LinearTransition), закрытие — FadeOut на месте.
 * Прерывания безопасны (transition продолжает с текущей позиции).
 *
 * ПЕРЕТАСКИВАНИЕ (owner 2026-08-16): вещь из открытого ящика тащится long-press'ом на ЛЮБОЙ
 * ящик (открытый или закрытый) — под пальцем ящик-цель подрастает, отпускание отдаёт дроп
 * родителю (смена категории). Позиции ячеек — реестр onLayout; палец мапится в координаты грида
 * через measureInWindow. Long-press-активация не конфликтует со скроллом.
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

  // Реестр позиций ячеек (координаты грида) + позиция грида в окне — для hit-test'а пальца.
  const cellRects = useRef<Map<string, LayoutRectangle>>(new Map());
  const origin = useRef({ x: 0, y: 0 });
  const hostRef = useRef<View>(null);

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

  const hitDrawer = useCallback((absX: number, absY: number): string | null => {
    const x = absX - origin.current.x;
    const y = absY - origin.current.y;
    for (const [key, r] of cellRects.current) {
      if (!isDrawerTarget(key)) continue;
      if (x >= r.x && x <= r.x + r.width && y >= r.y && y <= r.y + r.height) return key;
    }
    return null;
  }, []);

  // Индексы ячеек по ключу — для reorder-дропа (эффект, не рендер: линт refs).
  const cellIndex = useRef<Map<string, number>>(new Map());
  useEffect(() => {
    cellIndex.current = new Map(cells.map((c, i) => [c.key, i]));
  }, [cells]);
  const hitAnyIndex = useCallback((absX: number, absY: number): number | null => {
    const x = absX - origin.current.x;
    const y = absY - origin.current.y;
    for (const [key, r] of cellRects.current) {
      if (x >= r.x && x <= r.x + r.width && y >= r.y && y <= r.y + r.height)
        return cellIndex.current.get(key) ?? null;
    }
    return null;
  }, []);

  const onDragStart = useCallback((key: string) => {
    haptics.tick();
    setDraggingKey(key);
  }, []);
  const onDragMove = useCallback(
    (absX: number, absY: number) => {
      if (onReorderItem != null) return; // в reorder-режиме подсветка целей не нужна
      setHoverKey(hitDrawer(absX, absY));
    },
    [hitDrawer, onReorderItem],
  );
  const onDragEnd = useCallback(
    (dragId: number | undefined, absX: number, absY: number) => {
      setDraggingKey(null);
      setHoverKey(null);
      if (dragId == null) return;
      if (onReorderItem != null) {
        // Перестановка внутри шкафа: индекс ячейки под пальцем; мимо сетки = в конец.
        const idx = hitAnyIndex(absX, absY);
        onReorderItem(dragId, idx ?? cellIndex.current.size - 1);
        return;
      }
      const target = hitDrawer(absX, absY);
      if (target != null) onDropItem?.(dragId, target);
    },
    [hitDrawer, hitAnyIndex, onDropItem, onReorderItem],
  );
  const onDragCancel = useCallback(() => {
    setDraggingKey(null);
    setHoverKey(null);
  }, []);

  let spawnOrder = 0;
  return (
    <View
      ref={hostRef}
      style={styles.wrap}
      onLayout={(e) => {
        setWidth(e.nativeEvent.layout.width);
        // Позиция грида в окне — для маппинга absoluteX/Y пальца в координаты грида.
        hostRef.current?.measureInWindow((x, y) => {
          origin.current = { x, y };
        });
      }}
    >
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
  onDragMove: (absX: number, absY: number) => void;
  onDragEnd: (dragId: number | undefined, absX: number, absY: number) => void;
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
      runOnJS(onDragMove)(e.absoluteX, e.absoluteY);
    })
    .onEnd((e) => {
      runOnJS(onDragEnd)(cell.dragId, e.absoluteX, e.absoluteY);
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
