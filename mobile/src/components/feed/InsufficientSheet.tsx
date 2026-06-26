import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef } from 'react';
import { StyleSheet, Text } from 'react-native';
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
        <Text style={styles.title}>Нужно {needed} баллов</Text>
        <Text style={styles.body}>
          У тебя {available} доступно{held > 0 ? `, ещё ${held} заморожено в заявках` : ''}. Баллы —
          внутренняя метрика, не деньги: они появляются, когда твои вещи забирают.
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
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
  cta: { marginTop: 4 },
});
