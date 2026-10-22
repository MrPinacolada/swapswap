/**
 * «Что замечаю сама» (волна 4, 7.3; холст 10г″ v95): что подбор знает о ней из поведения —
 * лента, «Сегодня», полка, примерки, переходы в магазины. То же видит Нить (`taste_context`).
 * Строки не правятся: меняются сами, когда она листает и отмечает.
 */
import {
  BottomSheetBackdrop,
  type BottomSheetBackdropProps,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import { forwardRef } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font } from '../../theme';
import type { StyleTasteRow } from '../../types/style';

interface Props {
  rows: StyleTasteRow[];
  onClose: () => void;
}

export const TasteSheet = forwardRef<BottomSheetModal, Props>(function TasteSheet({ rows, onClose }, ref) {
  const insets = useSafeAreaInsets();
  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      backdropComponent={(p: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.5} />
      )}
      handleIndicatorStyle={styles.handle}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.body, { paddingBottom: insets.bottom + 12 }]}>
        <Text style={styles.title} accessibilityRole="header">
          Что замечаю сама
        </Text>
        <Text style={styles.sub}>Меняется само, когда ты листаешь ленту и отмечаешь образы. Это видит и Нить.</Text>
        {rows.map((r, i) => (
          <View key={r.key} style={[styles.row, i > 0 && styles.rowLine]}>
            <Text style={styles.rowTitle}>{r.title}</Text>
            <Text style={styles.rowWords}>{r.words.join(r.key === 'today' || r.key === 'shelf' || r.key === 'tryons' ? ' · ' : ', ')}</Text>
          </View>
        ))}
        <Pressable onPress={onClose} accessibilityRole="button" style={({ pressed }) => [styles.ok, pressed && styles.pressed]}>
          <Text style={styles.okText}>Понятно</Text>
        </Pressable>
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.surface, borderTopLeftRadius: 24, borderTopRightRadius: 24 },
  handle: { width: 36, height: 4, backgroundColor: '#d8c9cf' },
  body: { paddingHorizontal: 24, paddingTop: 4 },
  pressed: { opacity: 0.85 },
  title: { fontFamily: font.bold, fontSize: 20, lineHeight: 26, color: color.ink },
  sub: { marginTop: 6, marginBottom: 4, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  row: { gap: 2, paddingVertical: 10 },
  rowLine: { borderTopWidth: 1, borderTopColor: color.line },
  rowTitle: { fontFamily: font.semibold, fontSize: 13, lineHeight: 17, color: color.muted },
  rowWords: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.ink },
  ok: {
    marginTop: 14,
    height: 48,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: color.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  okText: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
});
