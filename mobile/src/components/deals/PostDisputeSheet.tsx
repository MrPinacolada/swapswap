import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useState } from 'react';
import { StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, radius, space } from '../../theme';
import { Button } from '../ui/Button';

const REASON_MIN = 10;
const REASON_MAX = 1000;

interface Props {
  busy: boolean;
  onSubmit: (reason: string) => void;
}

/** D-59 «Вещь не получена?» — пост-спор по авто-закрытой сделке. Копия СДЕРЖАННАЯ (PM-гейт):
 * никаких обещаний возврата — только «рассмотрит модератор». Причина обязательна: спор без
 * содержания модератор отклоняет сразу. */
export const PostDisputeSheet = forwardRef<BottomSheetModal, Props>(function PostDisputeSheet(
  { busy, onSubmit },
  ref,
) {
  const insets = useSafeAreaInsets();
  const [reason, setReason] = useState('');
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
  const valid = reason.trim().length >= REASON_MIN;

  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      enablePanDownToClose
      keyboardBehavior="interactive"
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        <Text style={styles.title}>Вещь не получена?</Text>
        <Text style={styles.body}>
          Опиши, что случилось, — спор рассмотрит модератор по переписке и твоему описанию.
          Сделка при этом не отменяется автоматически.
        </Text>
        <BottomSheetTextInput
          style={styles.input}
          value={reason}
          onChangeText={setReason}
          placeholder="Например: мы не встретились, вещь я не получала"
          placeholderTextColor={color.muted}
          multiline
          maxLength={REASON_MAX}
        />
        <Button
          label="Открыть спор"
          onPress={() => onSubmit(reason.trim())}
          loading={busy}
          disabled={busy || !valid}
          style={styles.cta}
        />
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 10 },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  input: {
    minHeight: 88,
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 14,
    paddingVertical: 10,
    fontSize: 15,
    fontFamily: font.regular,
    color: color.ink,
    textAlignVertical: 'top',
  },
  cta: { marginTop: 4 },
});
