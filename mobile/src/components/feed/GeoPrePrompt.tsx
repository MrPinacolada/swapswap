import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, radius, space } from '../../theme';
import { Button } from '../ui/Button';

interface Props {
  /** Primary — explains, then hands off to the OS geolocation dialog (wired when expo-location lands). */
  onAllowGeo: () => void;
  /** Ghost — skip the OS prompt, choose a district by hand (D-17 fallback). */
  onPickManually: () => void;
}

/**
 * Pre-prompt shown once before the OS geolocation dialog (first Feed entry). The rationale
 * here must match the Privacy Policy: we use the district to build a feed of nearby things,
 * and the data is stored on servers in Russia (152-ФЗ). Soft-asking before the hard OS dialog
 * lifts grant rates and gives an honest «why» the OS sheet can't.
 */
export const GeoPrePrompt = forwardRef<BottomSheetModal, Props>(function GeoPrePrompt(
  { onAllowGeo, onPickManually },
  ref,
) {
  const insets = useSafeAreaInsets();
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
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
        <View style={styles.pin}>
          <View style={styles.pinDot} />
        </View>
        <Text style={styles.title}>Вещи рядом с тобой</Text>
        {/* «Никому не передаём» здесь было неточно: карты рендерит Яндекс, и он указан
            процессором в политике (§7.1). Расхождение между тем, что человек читает в
            приложении, и списком процессоров — ровно то, на чём режут при разборе жалоб
            (legal-гейт перед подачей в Google Play, 2026-08-13). */}
        <Text style={styles.body}>
          По геолокации соберём ленту из вещей в твоём районе и соседнем, чтобы за находкой было
          легко дойти. Точный адрес другим людям не показываем - только район. Данные храним на
          серверах в России.
        </Text>
        <Button label="Разрешить геолокацию" onPress={onAllowGeo} style={styles.cta} />
        <Button label="Выбрать район вручную" variant="ghost" onPress={onPickManually} />
        <Text style={styles.foot} onPress={dismiss}>
          Позже
        </Text>
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: space.sm, gap: 10, alignItems: 'stretch' },
  pin: {
    width: 52,
    height: 52,
    borderRadius: 26,
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 2,
  },
  pinDot: { width: 16, height: 16, borderRadius: 8, borderWidth: 5, borderColor: color.accentDeep },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted, marginBottom: 4 },
  cta: { marginTop: 4 },
  foot: {
    fontFamily: font.medium,
    fontSize: 14,
    color: color.muted,
    textAlign: 'center',
    paddingVertical: 10,
    marginTop: 2,
    borderRadius: radius.btn,
  },
});
