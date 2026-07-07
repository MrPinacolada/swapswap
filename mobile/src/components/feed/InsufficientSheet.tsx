import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Button } from '../ui/Button';
import { color, font, space } from '../../theme';

interface Props {
  needed: number; // full price of the item
  available: number;
  held: number;
  onGive: () => void; // → Upload
}

/** Shown when a right-swipe needs more points than are available. Warm framing (not punishing).
 * Imperative: the parent sets the numbers then calls `ref.present()`. */
export const InsufficientSheet = forwardRef<BottomSheetModal, Props>(function InsufficientSheet(
  { needed, available, held, onGive },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  useImperativeHandle(ref, () => sheet.current as BottomSheetModal, []);

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  return (
    <BottomSheetModal
      ref={sheet}
      enableDynamicSizing
      enablePanDownToClose
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.sheetBg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        <Text style={styles.title}>Пока не хватает баллов</Text>
        {/* #47: the deficit as a pair of numbers, read at a glance — «сколько есть из скольких нужно». */}
        <View style={styles.pair}>
          <View style={styles.pairCol}>
            <Text style={styles.pairHave}>{available}</Text>
            <Text style={styles.pairLabel}>у тебя</Text>
          </View>
          <Text style={styles.pairSep}>из</Text>
          <View style={styles.pairCol}>
            <Text style={styles.pairNeed}>{needed}</Text>
            <Text style={styles.pairLabel}>нужно</Text>
          </View>
        </View>
        <Text style={styles.body}>
          {held > 0 ? `Ещё ${held} заморожено в заявках. ` : ''}Баллы — внутренняя метрика, не
          деньги: они появляются, когда твои вещи забирают.
        </Text>
        <Button label="Отдать вещь" onPress={onGive} style={styles.cta} />
        <Button label="Позже" variant="ghost" onPress={() => sheet.current?.dismiss()} />
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  sheetBg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 12 },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  pair: { flexDirection: 'row', alignItems: 'flex-end', gap: 16, marginTop: 2, marginBottom: 2 },
  pairCol: { alignItems: 'center', gap: 3 },
  pairHave: { fontFamily: font.display, fontSize: 40, letterSpacing: -1, color: color.accentDeep },
  pairNeed: { fontFamily: font.display, fontSize: 40, letterSpacing: -1, color: color.ink },
  pairSep: { fontFamily: font.regular, fontSize: 15, color: color.muted, marginBottom: 13 },
  pairLabel: { fontFamily: font.medium, fontSize: 12, color: color.muted },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
  cta: { marginTop: 4 },
});
