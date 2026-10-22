/**
 * Жалоба на ответ Нити (волна 4, шаг 5; холст 12м″ / 12м‴ v95): пять причин списком, «Другое»
 * открывает поле до 300 знаков, «Отправить» → «Спасибо, разберём» в той же шторке.
 */
import {
  BottomSheetBackdrop,
  type BottomSheetBackdropProps,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { reportStylistAnswer } from '../../api/stylist';
import { haptics } from '../../lib/haptics';
import { REPORT_COMMENT_MAX, REPORT_REASONS } from '../../lib/stylist';
import { track } from '../../lib/telemetry';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { StylistReportReason } from '../../types/stylist';

export interface ReportSheetHandle {
  open: (answerId: number) => void;
}

interface Props {
  /** Жалоба принята — пузырь получает отметку «Ты пожаловалась». */
  onReported: (answerId: number) => void;
}

export const ReportSheet = forwardRef<ReportSheetHandle, Props>(function ReportSheet({ onReported }, ref) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);
  const [answerId, setAnswerId] = useState<number | null>(null);
  const [reason, setReason] = useState<StylistReportReason | null>(null);
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  useImperativeHandle(ref, () => ({
    open: (id) => {
      setAnswerId(id);
      setReason(null);
      setComment('');
      setDone(false);
      sheet.current?.present();
    },
  }));

  const send = useCallback(() => {
    if (answerId == null || reason == null || busy) return;
    setBusy(true);
    reportStylistAnswer(answerId, reason, reason === 'other' ? comment.trim() || null : null)
      .then(() => {
        haptics.commit();
        track('client:stylist_report', { reason });
        onReported(answerId);
        setDone(true);
      })
      .catch((e: unknown) => showToast(e instanceof ApiClientError ? e.message : 'Не отправилось. Попробуй ещё раз.'))
      .finally(() => setBusy(false));
  }, [answerId, reason, comment, busy, onReported, showToast]);

  return (
    <BottomSheetModal
      ref={sheet}
      enableDynamicSizing
      keyboardBehavior="interactive"
      keyboardBlurBehavior="restore"
      backdropComponent={(p: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.5} />
      )}
      handleIndicatorStyle={styles.handle}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.body, { paddingBottom: insets.bottom + 12 }]}>
        {done ? (
          <>
            <Text style={styles.title} accessibilityRole="header">
              Спасибо, разберём
            </Text>
            <Text style={styles.thanks}>Такие ответы помогают Нити стать точнее.</Text>
            <Pressable
              onPress={() => sheet.current?.dismiss()}
              accessibilityRole="button"
              style={({ pressed }) => [styles.ghost, pressed && styles.pressed]}
            >
              <Text style={styles.ghostText}>Готово</Text>
            </Pressable>
          </>
        ) : (
          <>
            <Text style={styles.title} accessibilityRole="header">
              Что не так с ответом?
            </Text>
            <Text style={styles.sub}>Отправлю нам вопрос и этот ответ, чтобы разобраться. Фото не отправляю.</Text>
            <View accessibilityRole="radiogroup">
              {REPORT_REASONS.map((r, i) => {
                const on = reason === r.key;
                return (
                  <Pressable
                    key={r.key}
                    onPress={() => setReason(r.key)}
                    accessibilityRole="radio"
                    accessibilityState={{ checked: on }}
                    style={[styles.row, i > 0 && styles.rowLine]}
                  >
                    <View style={[styles.radio, on && styles.radioOn]} />
                    <Text style={styles.rowText}>{r.label}</Text>
                  </Pressable>
                );
              })}
            </View>
            {reason === 'other' ? (
              <>
                <BottomSheetTextInput
                  value={comment}
                  onChangeText={setComment}
                  maxLength={REPORT_COMMENT_MAX}
                  multiline
                  placeholder="Что не так?"
                  placeholderTextColor={color.muted}
                  style={styles.field}
                />
                <Text style={styles.count}>{`${comment.length} / ${REPORT_COMMENT_MAX}`}</Text>
              </>
            ) : null}
            <Pressable
              onPress={send}
              disabled={reason == null || busy}
              accessibilityRole="button"
              style={({ pressed }) => [styles.cta, (reason == null || busy) && styles.off, pressed && styles.pressed]}
            >
              <Text style={styles.ctaText}>Отправить</Text>
            </Pressable>
          </>
        )}
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.surface, borderTopLeftRadius: 24, borderTopRightRadius: 24 },
  handle: { width: 36, height: 4, backgroundColor: '#d8c9cf' },
  body: { paddingHorizontal: 24, paddingTop: 4 },
  pressed: { opacity: 0.85 },
  off: { opacity: 0.35 },
  title: { fontFamily: font.bold, fontSize: 20, lineHeight: 26, color: color.ink },
  sub: { marginTop: 6, marginBottom: 6, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  thanks: { marginTop: 6, fontFamily: font.regular, fontSize: 16, lineHeight: 23, color: color.ink },
  row: { minHeight: 52, flexDirection: 'row', alignItems: 'center', gap: 12 },
  rowLine: { borderTopWidth: 1, borderTopColor: color.line },
  radio: { width: 22, height: 22, borderRadius: 11, borderWidth: 1.5, borderColor: '#b9aab1' },
  radioOn: { borderWidth: 7, borderColor: color.ink },
  rowText: { flex: 1, fontFamily: font.regular, fontSize: 16, lineHeight: 21, color: color.ink },
  field: {
    marginTop: 4,
    minHeight: 84,
    paddingVertical: 10,
    paddingHorizontal: 14,
    borderWidth: 1.5,
    borderColor: color.ink,
    borderRadius: 14,
    backgroundColor: color.bg,
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.ink,
    textAlignVertical: 'top',
  },
  count: { alignSelf: 'flex-end', marginTop: 4, fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted },
  cta: {
    marginTop: 12,
    height: 56,
    borderRadius: 14,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ctaText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  ghost: {
    marginTop: 20,
    height: 48,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: color.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ghostText: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
});
