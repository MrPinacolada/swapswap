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

interface Props {
  /** Вызывается ТОЛЬКО при явном выборе; закрытие шторки (свайп/фон) = выбор не сделан,
   * «Я забрала» считается ненажатой (D-54, owner: попап должен быть закрываемым). */
  onPick: (conditionOk: boolean) => void;
}

/** D-54 «Вещь как на фото?» — вопрос при «Я забрала». Раньше был системный Alert без
 * возможности закрыть; теперь брендовая шторка в грамматике ConfirmSheet. Оба ответа
 * подтверждают сделку одинаково (сеттлмент не меняется — у получателя нет денежного рычага);
 * «хуже» бьёт по рейтингу отдающего на бэке. */
export const ConditionConfirmSheet = forwardRef<BottomSheetModal, Props>(
  function ConditionConfirmSheet({ onPick }, ref) {
    const insets = useSafeAreaInsets();
    const renderBackdrop = useCallback(
      (props: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop
          {...props}
          appearsOnIndex={0}
          disappearsOnIndex={-1}
          pressBehavior="close"
        />
      ),
      [],
    );
    const pick = useCallback(
      (ok: boolean) => {
        if (ref && typeof ref !== 'function') ref.current?.dismiss();
        onPick(ok);
      },
      [ref, onPick],
    );

    return (
      <BottomSheetModal
        ref={ref}
        enableDynamicSizing
        enablePanDownToClose
        backdropComponent={renderBackdrop}
        handleIndicatorStyle={styles.indicator}
        backgroundStyle={styles.bg}
      >
        <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
          <Text style={styles.title}>Вещь как на фото?</Text>
          <Text style={styles.body}>
            На обмен это не влияет — помогает следить за честностью описаний.
          </Text>
          <Button label="Да, всё ок" onPress={() => pick(true)} style={styles.cta} />
          <Button label="Хуже, чем на фото" variant="ghost" onPress={() => pick(false)} />
        </BottomSheetView>
      </BottomSheetModal>
    );
  },
);

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 10 },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  cta: { marginTop: 6 },
});
