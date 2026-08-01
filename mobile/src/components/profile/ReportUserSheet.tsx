import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useState } from 'react';
import { Pressable, StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { UserReportReason } from '../../api/users';
import { color, font, radius, space } from '../../theme';
import { Button } from '../ui/Button';

/** Play-P0 (D-63): жалоба на пользователя. Причина обязательна (enum — CRM сортирует очередь),
 * заметка — только при «Другое». Копия сдержанная: жалоба идёт живому модератору, без обещаний. */
const REASONS: { key: UserReportReason; label: string }[] = [
  { key: 'HARASSMENT', label: 'Оскорбления или домогательства' },
  { key: 'SCAM_NO_SHOW', label: 'Обман или срыв встречи' },
  { key: 'INAPPROPRIATE_PROFILE', label: 'Неприемлемый профиль' },
  { key: 'SPAM', label: 'Спам или реклама' },
  { key: 'FAKE_ACCOUNT', label: 'Фейковый аккаунт' },
  { key: 'OTHER', label: 'Другое' },
];

/** D-80: из чата жалуются на КАДР, а не на человека вообще — добавляем причину первой строкой.
 *  На публичном профиле её нет: там она была бы бессмысленна, а модератору важно различать
 *  «неприемлемое фото в переписке» и «неприемлемый профиль» (жалоба с картинкой идёт вперёд
 *  очереди). Причина НЕ предвыбирается: предвыбор — это подсказка ответа, он портит и данные
 *  очереди, и ощущение («приложение решило за меня, что это домогательство»). */
const CHAT_REASON: { key: UserReportReason; label: string } = {
  key: 'INAPPROPRIATE_CONTENT',
  label: 'Неприемлемое фото или сообщение',
};

const NOTE_MAX = 280;

interface Props {
  busy: boolean;
  /** Открыта из чата сделки — список причин получает «неприемлемое фото или сообщение». */
  chatContext?: boolean;
  onSubmit: (reason: UserReportReason, note?: string) => void;
}

export const ReportUserSheet = forwardRef<BottomSheetModal, Props>(function ReportUserSheet(
  { busy, chatContext = false, onSubmit },
  ref,
) {
  const reasons = chatContext ? [CHAT_REASON, ...REASONS] : REASONS;
  const insets = useSafeAreaInsets();
  const [reason, setReason] = useState<UserReportReason | null>(null);
  const [note, setNote] = useState('');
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
  const needsNote = reason === 'OTHER';
  const valid = reason !== null && (!needsNote || note.trim().length >= 5);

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
        <Text style={styles.title}>Пожаловаться</Text>
        <Text style={styles.body}>Жалобу рассмотрит модератор. Что случилось?</Text>
        {reasons.map((r) => (
          <Pressable
            key={r.key}
            style={[styles.option, reason === r.key && styles.optionActive]}
            onPress={() => setReason(r.key)}
            accessibilityRole="radio"
            accessibilityState={{ selected: reason === r.key }}
          >
            <Text style={[styles.optionText, reason === r.key && styles.optionTextActive]}>
              {r.label}
            </Text>
          </Pressable>
        ))}
        {needsNote ? (
          <BottomSheetTextInput
            style={styles.input}
            value={note}
            onChangeText={setNote}
            placeholder="Опиши, что произошло"
            placeholderTextColor={color.muted}
            multiline
            maxLength={NOTE_MAX}
          />
        ) : null}
        <Button
          label="Отправить жалобу"
          onPress={() => reason && onSubmit(reason, note.trim() || undefined)}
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
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 8 },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  option: {
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: radius.md,
    paddingVertical: 11,
    paddingHorizontal: 14,
    backgroundColor: color.surface,
  },
  optionActive: { borderColor: color.primary, backgroundColor: color.surfaceSunk },
  optionText: { fontFamily: font.medium, fontSize: 15, color: color.ink },
  optionTextActive: { fontFamily: font.semibold, color: color.primaryDeep },
  input: {
    minHeight: 72,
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
  cta: { marginTop: 6 },
});
