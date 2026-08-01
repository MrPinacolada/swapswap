import { BottomSheetBackdrop, BottomSheetModal, BottomSheetView } from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback } from 'react';
import { StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, space } from '../../theme';
import { Button } from '../ui/Button';

interface Props {
  onGallery: () => void;
  onCamera: () => void;
}

/** Откуда взять кадр для чата (D-80). Камера первой строкой, а не второй: половина сценариев —
 *  «вот подъезд» и «вот пакет у двери», снятые прямо сейчас на месте.
 *
 *  Строка про приватность стоит здесь, а не всплывает после отправки: правила полезны до
 *  действия, а не как упрёк после. Она же задаёт язык, на котором потом пишется жалоба. */
export const ChatPhotoSourceSheet = forwardRef<BottomSheetModal, Props>(
  function ChatPhotoSourceSheet({ onGallery, onCamera }, ref) {
    const insets = useSafeAreaInsets();
    const renderBackdrop = useCallback(
      (props: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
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
          <Text style={styles.title}>Отправить фото</Text>
          <Text style={styles.nudge}>
            Фото увидит только второй участник сделки. Покажи вещь или место встречи — личные фото
            и документы отправлять не нужно.
          </Text>
          <Button label="Снять фото" onPress={onCamera} style={styles.cta} />
          <Button label="Выбрать из галереи" variant="ghost" onPress={onGallery} />
        </BottomSheetView>
      </BottomSheetModal>
    );
  },
);

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, gap: 10 },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  nudge: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  cta: { marginTop: 4 },
});
