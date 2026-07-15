import { useRef, useState } from 'react';
import type { LayoutChangeEvent } from 'react-native';
import { StyleSheet, View } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';

import { haptics } from '../../lib/haptics';
import { color } from '../../theme';

const THUMB = 26;

interface Props {
  /** Число дискретных шагов шкалы (индексы 0..count-1). */
  count: number;
  lo: number;
  hi: number;
  onChange: (lo: number, hi: number) => void;
}

/**
 * Двухголовый range-слайдер по ДИСКРЕТНОЙ шкале (D-52: рост / детская обувь). Тянешь бегунок —
 * он щёлкает по шагам (haptics.tick на каждом детенте), значения «от–до» рендерит родитель.
 * Горизонтальный pan активируется раньше вертикального скролла шторки (activeOffsetX/failOffsetY),
 * поэтому не дерётся с BottomSheetScrollView.
 */
export function RangeSlider({ count, lo, hi, onChange }: Props) {
  const [width, setWidth] = useState(0);
  const startIdx = useRef(0);
  const stepW = count > 1 && width > 0 ? (width - THUMB) / (count - 1) : 0;

  const onLayout = (e: LayoutChangeEvent): void => setWidth(e.nativeEvent.layout.width);

  const makePan = (thumb: 'lo' | 'hi') =>
    Gesture.Pan()
      .activeOffsetX([-8, 8])
      .failOffsetY([-12, 12])
      .runOnJS(true)
      .onStart(() => {
        startIdx.current = thumb === 'lo' ? lo : hi;
      })
      .onUpdate((e) => {
        if (stepW <= 0) return;
        const raw = startIdx.current + Math.round(e.translationX / stepW);
        if (thumb === 'lo') {
          const next = Math.min(Math.max(raw, 0), hi);
          if (next !== lo) {
            haptics.tick();
            onChange(next, hi);
          }
        } else {
          const next = Math.max(Math.min(raw, count - 1), lo);
          if (next !== hi) {
            haptics.tick();
            onChange(lo, next);
          }
        }
      });

  const loX = lo * stepW;
  const hiX = hi * stepW;

  return (
    <View style={styles.root} onLayout={onLayout}>
      <View style={styles.track} />
      {width > 0 ? (
        <>
          <View style={[styles.trackActive, { left: loX + THUMB / 2, width: hiX - loX }]} />
          {/* startIdx-ref читается ТОЛЬКО в onStart/onUpdate (event-хендлеры жеста), не в рендере —
              react-hooks/refs не видит границу и флажит фабрику; ref обязателен: жест пересоздаётся
              на каждый шаг (замыкает lo/hi), а стартовая позиция должна пережить пересоздание. */}
          {/* eslint-disable-next-line react-hooks/refs */}
          <GestureDetector gesture={makePan('lo')}>
            <View
              style={[styles.thumb, { left: loX }]}
              hitSlop={{ top: 14, bottom: 14, left: 10, right: 10 }}
              accessibilityRole="adjustable"
              accessibilityLabel="От"
            />
          </GestureDetector>
          {/* eslint-disable-next-line react-hooks/refs */}
          <GestureDetector gesture={makePan('hi')}>
            <View
              style={[styles.thumb, { left: hiX }]}
              hitSlop={{ top: 14, bottom: 14, left: 10, right: 10 }}
              accessibilityRole="adjustable"
              accessibilityLabel="До"
            />
          </GestureDetector>
        </>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { height: 40, justifyContent: 'center' },
  track: {
    height: 4,
    borderRadius: 2,
    backgroundColor: color.line,
    marginHorizontal: THUMB / 2,
  },
  trackActive: {
    position: 'absolute',
    height: 4,
    borderRadius: 2,
    backgroundColor: color.primaryDeep,
  },
  thumb: {
    position: 'absolute',
    width: THUMB,
    height: THUMB,
    borderRadius: THUMB / 2,
    backgroundColor: color.bg,
    borderWidth: 2,
    borderColor: color.primaryDeep,
    shadowColor: '#000',
    shadowOpacity: 0.12,
    shadowRadius: 3,
    shadowOffset: { width: 0, height: 1 },
    elevation: 2,
  },
});
