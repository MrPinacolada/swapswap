import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { forwardRef, useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, space } from '../../theme';
import { Button } from '../ui/Button';

interface Props {
  /** Primary — explains, then fires the OS notification-permission dialog (Android; B-30). */
  onAllow: () => void;
  /** Ghost — skip for now; nothing changes, the app keeps using in-app WS. */
  onNotNow: () => void;
}

/**
 * Pre-prompt shown ONCE EVER before the OS notification dialog, the first time the user would
 * benefit from a push (first entry to «Активные сделки»). Mirrors GeoPrePrompt: a soft, honest
 * «why» the OS sheet can't give, which lifts grant rates. B-30: «Разрешить» now fires the real
 * Android OS permission (`requestPushPermission`) — a warm-up; actual push DELIVERY still lands in
 * Sprint 8 with the push SDK + backend token registration (D-10).
 */
export const PushPrePrompt = forwardRef<BottomSheetModal, Props>(function PushPrePrompt(
  { onAllow, onNotNow },
  ref,
) {
  const insets = useSafeAreaInsets();
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        {/* Колокольчик был нарисован двумя View — купол и точка, без основания, — и не читался
            как колокольчик (TestFlight 19.08: «иконка не читается, колокольчик не распознан»).
            Берём тот же примитив, что и весь остальной проект (Ionicons, 44 файла), и ту же
            обёртку-диск, что у TgConnectSheet. */}
        <View style={styles.bell}>
          <Ionicons name="notifications-outline" size={26} color={color.accentDeep} />
        </View>
        <Text style={styles.title}>Не пропусти ответ</Text>
        <Text style={styles.body}>
          Хозяйка вещи отвечает в течение нескольких часов. Разрешишь уведомления, пришлём, когда
          она ответит.
        </Text>
        <Button label="Разрешить уведомления" onPress={onAllow} style={styles.cta} />
        <Button label="Не сейчас" variant="ghost" onPress={onNotNow} />
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: space.sm, gap: 10, alignItems: 'stretch' },
  // Диск под иконку — та же фигура, что у TgConnectSheet.
  bell: {
    width: 52,
    height: 52,
    borderRadius: 26,
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 2,
  },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted, marginBottom: 4 },
  cta: { marginTop: 4 },
});
