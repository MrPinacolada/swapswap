import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback } from 'react';
import { StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, space } from '../../theme';
import { Button } from '../ui/Button';

/** Confirmation shim before opening a dispute (T7). A light bottom sheet, not a full modal —
 * a deliberate friction step because a dispute can cost the giver a −1.0 fraud penalty if it's
 * really a misunderstanding (UX gate). The screen drives it via ref.present(). */
export const DisputeSheet = forwardRef<BottomSheetModal, { onConfirm: () => void; busy: boolean }>(
  function DisputeSheet({ onConfirm, busy }, ref) {
    const insets = useSafeAreaInsets();
    const renderBackdrop = useCallback(
      (props: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
      ),
      [],
    );
    const dismiss = useCallback(() => {
      if (ref && typeof ref !== 'function') ref.current?.dismiss();
    }, [ref]);

    return (
      <BottomSheetModal
        ref={ref}
        enableDynamicSizing
        backdropComponent={renderBackdrop}
        handleIndicatorStyle={styles.indicator}
        backgroundStyle={styles.bg}
      >
        <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
          <Text style={styles.title}>Есть проблема с передачей?</Text>
          <Text style={styles.body}>
            Спор разбирает модератор. Если это недоразумение, лучше сначала обсудить в чате.
          </Text>
          <Button
            label="Да, открыть спор"
            onPress={onConfirm}
            loading={busy}
            disabled={busy}
            style={styles.cta}
          />
          <Button label="Вернуться в чат" variant="ghost" onPress={dismiss} disabled={busy} />
        </BottomSheetView>
      </BottomSheetModal>
    );
  },
);

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, gap: 10 },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
  cta: { marginTop: 4 },
});
