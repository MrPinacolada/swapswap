import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
  TouchableOpacity,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getCities } from '../../api/geo';
import { updateDistrict } from '../../api/users';
import { color, font, space } from '../../theme';

interface Props {
  onPicked: (city: string) => void;
}

/** Manual city choice (D-17, top-30 RF). Imperative: the parent holds the ref and calls
 * `ref.present()` on tap. Drag-to-close + backdrop fade + scrollable list. */
export const GeoPicker = forwardRef<BottomSheetModal, Props>(function GeoPicker({ onPicked }, ref) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  useImperativeHandle(ref, () => sheet.current as BottomSheetModal, []);
  const [cities, setCities] = useState<string[]>([]);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    getCities()
      .then(setCities)
      .catch(() => setCities([]));
  }, []);

  const pick = async (city: string) => {
    setBusy(city);
    try {
      await updateDistrict(city);
      onPicked(city);
      sheet.current?.dismiss();
    } catch {
      // keep the sheet open; the user can retry
    } finally {
      setBusy(null);
    }
  };

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={['70%']}
      enableDynamicSizing={false}
      topInset={insets.top}
      enablePanDownToClose
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.sheetBg}
    >
      {/* Pinned header — stays put while the list scrolls (pattern for all sheets). */}
      <View style={styles.header}>
        <Text style={styles.title}>Выбери город</Text>
        <Text style={styles.body}>Покажем вещи в твоём городе.</Text>
      </View>
      <BottomSheetScrollView
        style={styles.scroll}
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + space.lg }]}
      >
        {cities.map((c) => (
          // gorhom touchable (not RN Pressable): taps inside BottomSheetScrollView are
          // otherwise swallowed by the sheet's gesture handler on Android → "не реагирует".
          <TouchableOpacity
            key={c}
            style={styles.row}
            onPress={() => pick(c)}
            disabled={busy != null}
            accessibilityRole="button"
          >
            <Text style={styles.rowText}>{c}</Text>
            {busy === c ? <ActivityIndicator color={color.primary} /> : null}
          </TouchableOpacity>
        ))}
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  sheetBg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  header: { paddingHorizontal: space.gutter, paddingTop: 2, paddingBottom: 10 },
  scroll: { flex: 1 },
  content: { paddingHorizontal: space.gutter },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, color: color.muted, marginTop: 2 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 16,
    borderTopWidth: 1,
    borderTopColor: color.line,
  },
  rowText: { fontFamily: font.semibold, fontSize: 17, color: color.ink },
});
