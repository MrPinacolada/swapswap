import { BottomSheetBackdrop, BottomSheetModal, BottomSheetView } from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback } from 'react';
import { Pressable, StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, radius, space } from '../../theme';

interface Props {
  /** Своё фото: жаловаться не на кого, остаётся только убрать его с глаз у себя. */
  mine: boolean;
  onReport: () => void;
  onHide: () => void;
}

/** Действия по долгому нажатию на кадр (D-80). Точка входа жалобы прямо из чата — до неё путь
 *  шёл через пять экранов и публичный профиль, то есть «защита постфактум» существовала на
 *  бумаге (найдено ux-гейтом).
 *
 *  «Скрыть» — локальное, только у себя и без жалобы: человек имеет право убрать кадр с глаз, не
 *  обвиняя собеседника. Удаления у пользователя нет ни своего, ни чужого: сообщения неизменяемы
 *  (D-25), и кнопка «удалить» дала бы отправителю мерзости стереть улику раньше, чем получатель
 *  успеет пожаловаться. */
export const ChatPhotoActionsSheet = forwardRef<BottomSheetModal, Props>(
  function ChatPhotoActionsSheet({ mine, onReport, onHide }, ref) {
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
          {mine ? null : (
            <Pressable style={styles.action} onPress={onReport} accessibilityRole="button">
              <Text style={[styles.actionText, styles.danger]}>Пожаловаться на фото</Text>
              <Text style={styles.hint}>Фото увидит модератор. У тебя оно сразу скроется.</Text>
            </Pressable>
          )}
          <Pressable style={styles.action} onPress={onHide} accessibilityRole="button">
            <Text style={styles.actionText}>Скрыть фото</Text>
            <Text style={styles.hint}>Только у тебя. Собеседник ничего не узнает.</Text>
          </Pressable>
        </BottomSheetView>
      </BottomSheetModal>
    );
  },
);

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 8, gap: 8 },
  action: {
    minHeight: 56,
    justifyContent: 'center',
    gap: 2,
    paddingVertical: 10,
    paddingHorizontal: 14,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.surface,
  },
  actionText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  danger: { color: color.danger },
  hint: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
});
