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
import { Button } from './Button';

interface Props {
  title: string;
  body: string;
  /** Primary (confirming) label — verb + object, e.g. «Да, отменить» / «Да, открыть спор». */
  primaryLabel: string;
  onConfirm: () => void;
  busy: boolean;
  cancelLabel?: string;
  /** Вызывается ТОЛЬКО по явному тапу на кнопку отмены — не по свайпу/бэкдропу. У отмены может
   *  быть собственный путь («Из галереи» при отказе в камере), а закрытие жестом остаётся
   *  просто закрытием, иначе смахнувший шторку человек внезапно оказался бы в галерее. */
  onCancel?: () => void;
}

/** A light confirm shim (bottom sheet, not a full modal) for destructive deal actions —
 * cancel (T4a/T4b) and dispute (T7). Deliberate friction before a step with point/rating
 * stakes (UX gate). The screen drives it via ref.present(); copy is passed per use. */
export const ConfirmSheet = forwardRef<BottomSheetModal, Props>(function ConfirmSheet(
  { title, body, primaryLabel, onConfirm, busy, cancelLabel = 'Вернуться в чат', onCancel },
  ref,
) {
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
        <Text style={styles.title}>{title}</Text>
        <Text style={styles.body}>{body}</Text>
        <Button
          label={primaryLabel}
          onPress={onConfirm}
          loading={busy}
          disabled={busy}
          style={styles.cta}
        />
        <Button
          label={cancelLabel}
          variant="ghost"
          onPress={() => {
            dismiss();
            onCancel?.();
          }}
          disabled={busy}
        />
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, gap: 10 },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
  cta: { marginTop: 4 },
});
