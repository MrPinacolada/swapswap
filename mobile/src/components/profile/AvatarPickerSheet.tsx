import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback } from 'react';
import { Pressable, StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, space } from '../../theme';
import { Button } from '../ui/Button';

interface Props {
  hasAvatar: boolean;
  onGallery: () => void;
  onCamera: () => void;
  onRemove: () => void;
}

/** Avatar source picker (B-04). Gallery + camera; «Удалить» only when a photo is set. The nudge
 * line addresses female-persona safety (UX R-1): a non-face photo is welcome, and the photo is
 * only ever shown to deal participants. The parent dismisses before launching the native picker. */
export const AvatarPickerSheet = forwardRef<BottomSheetModal, Props>(function AvatarPickerSheet(
  { hasAvatar, onGallery, onCamera, onRemove },
  ref,
) {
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
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        <Text style={styles.title}>Фото профиля</Text>
        <Text style={styles.nudge}>
          Можно поставить не своё лицо — предмет, питомца, иллюстрацию. Фото видят только участники
          твоей сделки.
        </Text>
        <Button label="Выбрать из галереи" onPress={onGallery} style={styles.cta} />
        <Button label="Сделать фото" variant="ghost" onPress={onCamera} />
        {hasAvatar ? (
          <Pressable onPress={onRemove} hitSlop={8} style={styles.remove} accessibilityRole="button">
            <Text style={styles.removeText}>Удалить фото</Text>
          </Pressable>
        ) : null}
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, gap: 10 },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  nudge: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  cta: { marginTop: 4 },
  remove: { minHeight: 44, alignItems: 'center', justifyContent: 'center', marginTop: 2 },
  removeText: { color: color.accentDeep, fontFamily: font.medium, fontSize: 15 },
});
