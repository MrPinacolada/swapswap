/* eslint-disable react-hooks/immutability -- Reanimated shared values (tx/ty/wobble) мутируются
   внутри gesture-worklet'ов и эффектов — штатный паттерн reanimated (прецедент: SwipeDeck). */
import { Ionicons } from '@expo/vector-icons';
import { memo, useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import Animated, {
  cancelAnimation,
  Easing,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withTiming,
} from 'react-native-reanimated';

import { haptics } from '../../lib/haptics';
import { color, easeOut, radius } from '../../theme';
import { WardrobeDrawerTile } from './WardrobeDrawerTile';

/** Кнопки режима перестановки: графит с каплей сливового ink (L*21.8), контраст к фону 8.6:1.
 *  Жил в палитре шкафов, но к рисунку отношения не имел и пережил её — это чистый UI-акцент. */
const EDIT_CONTROL = '#3a3238';

/**
 * D-95 edit mode («как перестановка иконок на айфоне», owner 2026-08-15): лонгтап по комоду
 * включает режим редактирования — ящики уменьшаются и покачиваются, у кастомных полок крестик
 * удаления, любой ящик таскается пальцем; остальные разъезжаются под ним вживую (порядок меняется
 * по ходу драга). Абсолютная сетка с замером ширины: ячейки единого размера, позиции считаются.
 * Reduce-motion: без покачивания, перестановка мгновенная (драг работает).
 */

const COLS = 3;
const COL_GAP = 10;
const ROW_GAP = 14;
const CAPTION_H = 21;
const MOVE_MS = 200;

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);

export interface EditDrawer {
  key: string;
  label: string;
  count: number;
  /** Крестик удаления — только у кастомных полок (базовые ящики не удаляются, как системные). */
  deletable: boolean;
  /** D-99: текущая расцветка ящика (id палитры). */
  colorway?: string | null;
}

interface Props {
  /** В порядке текущей раскладки (без ящика «+» — он в редакторе не участвует). */
  drawers: EditDrawer[];
  /** Живой реордер по ходу драга: ключ перетащен на позицию index. */
  onMove: (key: string, index: number) => void;
  onDelete: (key: string) => void;
  /** D-99: тап по шестерёнке — открыть выбор расцветки для этого ящика. */
  onColorway: (key: string) => void;
}

function slotPos(index: number, cellW: number, cellH: number) {
  return {
    x: (index % COLS) * (cellW + COL_GAP),
    y: Math.floor(index / COLS) * (cellH + ROW_GAP),
  };
}

export function DrawerEditGrid({ drawers, onMove, onDelete, onColorway }: Props) {
  const [width, setWidth] = useState(0);
  const [dragKey, setDragKey] = useState<string | null>(null);
  const reduce = useReducedMotion();
  const cellW = width > 0 ? Math.floor((width - COL_GAP * (COLS - 1)) / COLS) : 0;
  const cellH = cellW + CAPTION_H;
  const rows = Math.ceil(drawers.length / COLS);

  return (
    <View
      style={[styles.host, { height: rows > 0 ? rows * cellH + (rows - 1) * ROW_GAP : 0 }]}
      onLayout={(e) => setWidth(e.nativeEvent.layout.width)}
    >
      {cellW > 0
        ? drawers.map((d, i) => (
            <DraggableDrawer
              key={d.key}
              drawer={d}
              index={i}
              total={drawers.length}
              cellW={cellW}
              cellH={cellH}
              dragging={dragKey === d.key}
              onDragStart={() => setDragKey(d.key)}
              onDragEnd={() => setDragKey(null)}
              onMove={onMove}
              onDelete={onDelete}
              onColorway={onColorway}
              reduce={reduce}
            />
          ))
        : null}
    </View>
  );
}

interface TileProps {
  drawer: EditDrawer;
  index: number;
  total: number;
  cellW: number;
  cellH: number;
  dragging: boolean;
  onDragStart: () => void;
  onDragEnd: () => void;
  onMove: (key: string, index: number) => void;
  onDelete: (key: string) => void;
  onColorway: (key: string) => void;
  reduce: boolean;
}

const DraggableDrawer = memo(function DraggableDrawer({
  drawer,
  index,
  total,
  cellW,
  cellH,
  dragging,
  onDragStart,
  onDragEnd,
  onMove,
  onDelete,
  onColorway,
  reduce,
}: TileProps) {
  const slot = slotPos(index, cellW, cellH);
  const tx = useSharedValue(slot.x);
  const ty = useSharedValue(slot.y);
  const startX = useSharedValue(0);
  const startY = useSharedValue(0);
  const wobble = useSharedValue(0);

  // Не под пальцем — тянемся к своему слоту (живой разъезд при драге соседа).
  useEffect(() => {
    if (dragging) return;
    tx.value = withTiming(slot.x, { duration: reduce ? 0 : MOVE_MS, easing: EASING });
    ty.value = withTiming(slot.y, { duration: reduce ? 0 : MOVE_MS, easing: EASING });
  }, [slot.x, slot.y, dragging, reduce, tx, ty]);

  // iOS-покачивание: лёгкий rotate туда-сюда со сдвигом фазы по колонке; у тянущегося — покой.
  useEffect(() => {
    if (reduce || dragging) {
      cancelAnimation(wobble);
      wobble.value = withTiming(0, { duration: 120 });
      return;
    }
    wobble.value = withDelay(
      (index % COLS) * 110,
      withRepeat(
        withSequence(
          withTiming(-1.4, { duration: 160 }),
          withTiming(1.4, { duration: 320 }),
          withTiming(0, { duration: 160 }),
        ),
        -1,
      ),
    );
    return () => cancelAnimation(wobble);
  }, [reduce, dragging, index, wobble]);

  const pan = Gesture.Pan()
    .onStart(() => {
      startX.value = tx.value;
      startY.value = ty.value;
      runOnJS(haptics.tick)();
      runOnJS(onDragStart)();
    })
    .onUpdate((e) => {
      tx.value = startX.value + e.translationX;
      ty.value = startY.value + e.translationY;
      const col = Math.min(
        COLS - 1,
        Math.max(0, Math.round(tx.value / (cellW + COL_GAP))),
      );
      const row = Math.max(0, Math.round(ty.value / (cellH + ROW_GAP)));
      const target = Math.min(row * COLS + col, total - 1);
      if (target !== index) runOnJS(onMove)(drawer.key, target);
    })
    .onEnd(() => {
      runOnJS(onDragEnd)();
    })
    .onFinalize(() => {
      runOnJS(onDragEnd)();
    });

  const style = useAnimatedStyle(() => ({
    transform: [
      { translateX: tx.value },
      { translateY: ty.value },
      { scale: dragging ? 1.06 : 0.92 },
      { rotate: `${wobble.value}deg` },
    ],
  }));

  return (
    <GestureDetector gesture={pan}>
      <Animated.View
        style={[styles.cell, { width: cellW }, dragging ? styles.cellDragging : null, style]}
      >
        {/* Тапы по самому ящику в редакторе мертвы — жесты только драг и бейджи. Счётчик вещей
            в редакторе скрыт (editing): его угол занял крестик, а считать вещи здесь незачем. */}
        <View pointerEvents="none">
          <WardrobeDrawerTile
            label={drawer.label}
            count={drawer.count}
            colorway={drawer.colorway}
            editing
            onPress={() => undefined}
          />
        </View>
        {/* Шестерёнка — на ВСЕХ ящиках (базовые не удаляются, но красятся), крестик — только у
            полок. Бейджи по диагонали: расцветка слева, удаление справа (owner 2026-08-16). */}
        <Pressable
          onPress={() => onColorway(drawer.key)}
          style={[styles.badge, styles.colorBadge]}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel={`Расцветка шкафа ${drawer.label}`}
        >
          <Ionicons name="settings-outline" size={14} color={color.onDeep} />
        </Pressable>
        {drawer.deletable ? (
          <Pressable
            onPress={() => onDelete(drawer.key)}
            style={[styles.badge, styles.deleteBadge]}
            hitSlop={10}
            accessibilityRole="button"
            accessibilityLabel={`Удалить шкаф ${drawer.label}`}
          >
            <Ionicons name="close" size={14} color={color.onDeep} />
          </Pressable>
        ) : null}
      </Animated.View>
    </GestureDetector>
  );
});

const styles = StyleSheet.create({
  host: { width: '100%' },
  cell: { position: 'absolute', left: 0, top: 0 },
  cellDragging: { zIndex: 3 },
  // Бейджи-ручки как у иконок на айфоне: маленькие круги в верхних углах, surface с кантом.
  // hitSlop 10 при 24×24 даёт фактические 44pt — минимальная цель (UX-гейт).
  // D-100: бейджи-ручки стали ГРАФИТОМ. Раньше они были surface+line и лежали на цветной
  // плашке ящика; плашку убрали (она и была одной из механик «детскости»), и на бумаге
  // #fdf7f9 на #f4ebef они дали бы контраст 1.1:1 — то есть исчезли бы. Графит даёт 10.6:1 и
  // заодно роднит их с фурнитурой шкафа: редактирование выглядит работой с мебелью, а не
  // наклейками. Крестик НЕ красный: это аффорданс режима, а не подтверждённое удаление.
  badge: {
    position: 'absolute',
    top: -6,
    width: 24,
    height: 24,
    borderRadius: radius.pill,
    backgroundColor: EDIT_CONTROL,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 4,
  },
  colorBadge: { left: -6 },
  deleteBadge: { right: -6 },
});
