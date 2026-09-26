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
import { MIN_PRICE, parsePrice, priceCeiling } from '../../lib/itemPrice';
import type { Item } from '../../types/item';
import { Button } from '../ui/Button';

interface Props {
  /** Вещь, чью цену снижаем; `null` — шторка закрыта. */
  item: Item | null;
  busy: boolean;
  onSubmit: (item: Item, price: number) => void;
}

/**
 * D-150: отдающий снижает цену своей вещи числом — от 1 до цены по шкале. Открывается из меню
 * «•••» только у вещи в ленте без заявок (ACTIVE); получателю никаких пометок о снижении
 * (владелец), он видит просто цену.
 *
 * `key` снаружи по id вещи: поле ввода стартует с текущей цены при каждом открытии.
 */
export const LowerPriceSheet = forwardRef<BottomSheetModal, Props>(function LowerPriceSheet(
  { item, busy, onSubmit },
  ref,
) {
  const insets = useSafeAreaInsets();
  const [raw, setRaw] = useState(item?.price_points != null ? String(item.price_points) : '');
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );
  const ceiling = item ? priceCeiling(item) : MIN_PRICE;
  const price = parsePrice(raw, ceiling);
  const unchanged = item != null && price === item.price_points;

  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      enablePanDownToClose
      // Режим клавиатуры Android — по умолчанию (adjustPan): шторка поднимается сама. С
      // `adjustResize` gorhom ждёт, что окно ужмёт система, а при edge-to-edge (Expo SDK 54) оно
      // не ужимается — клавиатура ложилась поверх поля (owner 26.09, промокод на Android).
      keyboardBehavior="interactive"
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        <Text style={styles.title}>Снизить баллы</Text>
        <Text style={styles.body}>
          Сколько баллов ты получишь, когда вещь заберут. Можно от {MIN_PRICE} до {ceiling}.
        </Text>
        <BottomSheetTextInput
          style={styles.input}
          value={raw}
          onChangeText={(t) => setRaw(t.replace(/\D/g, ''))}
          keyboardType="number-pad"
          maxLength={6}
          selectTextOnFocus
          accessibilityLabel="Цена в баллах"
        />
        {raw !== '' && price == null ? (
          <Text style={styles.error}>
            Нужно целое число от {MIN_PRICE} до {ceiling}.
          </Text>
        ) : null}
        <Button
          label="Сохранить"
          onPress={() => item && price != null && onSubmit(item, price)}
          loading={busy}
          disabled={busy || item == null || price == null || unchanged}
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
    minHeight: 52,
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    fontSize: 22,
    fontFamily: font.semibold,
    color: color.ink,
    fontVariant: ['tabular-nums'],
  },
  error: { fontFamily: font.regular, fontSize: 13, color: color.danger },
  cta: { marginTop: 4 },
});
