/**
 * Выбор слоя ленты (D-83 §5.1) — две строки, открывается нажатием на заголовок ленты.
 * С флагом `SHOP_FEED` (D-0.26) строк три: SWAP Shop · SWAP Kids · SWAP Даром, та же механика.
 *
 * ПОЧЕМУ ШИТ, А НЕ КОНТРОЛ В ШАПКЕ. D-58 дословно: «owner: сегмент в шапке слишком бросается в
 * глаза; изначальную пилюлю ux-гейт тоже завернул». Оба отказа были про ГРОМКОСТЬ постоянно
 * висящего элемента, а не про наличие входа. Шеврон у заголовка не добавляет в шапку ничего
 * нового — он расширяет то, что там и так есть, а сам выбор живёт на поверхности, которая
 * появляется только по запросу.
 *
 * Словарь взят у `ConfirmSheet`: тот же backdrop, та же ручка, тот же фон. Заводить второй тип
 * поверхности ради двух строк незачем.
 */
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import type { ReactNode } from 'react';
import { forwardRef, useCallback } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../../lib/haptics';
import {
  LAYER_CAPTION,
  LAYER_SHEET_ORDER,
  LAYER_SIZE,
  layerWordmarkLabel,
} from '../../lib/layerWordmark';
import { SHOP_FEED } from '../../lib/shopFeed';
import type { FeedPosition } from '../../lib/shopFeed';
import { color, font, space } from '../../theme';
import { KidsWordmark } from '../kids/KidsIdentity';
import { LayerWordmark } from './LayerWordmark';

interface Props {
  /** Текущая позиция. Отмечается галочкой — состояние читается до нажатия, а не после. */
  position: FeedPosition;
  onPick: (next: FeedPosition) => void;
  /** Лента Shop жива (REL: клиентский флаг И сервер). По умолчанию — клиентский флаг; экран
   * передаёт `useShopLive()`, чтобы при выключенном на сервере Shop шторка была прежней. */
  shopFeed?: boolean;
}

export const KidsLayerSheet = forwardRef<BottomSheetModal, Props>(function KidsLayerSheet(
  { position, onPick, shopFeed = SHOP_FEED },
  ref,
) {
  const insets = useSafeAreaInsets();
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );
  const pick = useCallback(
    (next: FeedPosition) => {
      // tick, а не commit: выбор ленты — детент, а не решение со ставкой (см. грамматику в
      // lib/haptics). Щёлкает и когда слой не изменился — палец нажал, отклик обязан быть.
      haptics.tick();
      if (ref && typeof ref !== 'function') ref.current?.dismiss();
      onPick(next);
    },
    [onPick, ref],
  );

  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.md }]}>
        {shopFeed ? (
          // Три ленты по именам (D-0.27): строка показывает сама, куда ведёт, тем же вордмарком,
          // что стоит в шапке.
          LAYER_SHEET_ORDER.map((p, i) => (
            <View key={p}>
              {i > 0 ? <View style={styles.rule} /> : null}
              <Row
                selected={position === p}
                caption={LAYER_CAPTION[p]}
                onPress={() => pick(p)}
                a11yLabel={layerWordmarkLabel(p)}
              >
                <LayerWordmark position={p} size={LAYER_SIZE.sheet} />
              </Row>
            </View>
          ))
        ) : (
          <>
            <Row
              selected={position !== 'kids'}
              caption="Вещи для себя"
              onPress={() => pick('free')}
              a11yLabel="Общая лента"
            >
              <Text style={styles.rowTitle}>Общая лента</Text>
            </Row>
            <View style={styles.rule} />
            <Row
              selected={position === 'kids'}
              caption="Детские вещи"
              onPress={() => pick('kids')}
              a11yLabel="SWAP Kids"
            >
              <KidsWordmark size={19} />
            </Row>
          </>
        )}
      </BottomSheetView>
    </BottomSheetModal>
  );
});

interface RowProps {
  selected: boolean;
  caption: string;
  onPress: () => void;
  a11yLabel: string;
  /** Название слоя: у общей ленты — текст, у детской — вордмарк. Строка сама показывает, куда
   * ведёт: выбор слоя, у которого есть свой визуал, странно подписывать нейтральным шрифтом. */
  children: ReactNode;
}

function Row({ selected, caption, onPress, a11yLabel, children }: RowProps) {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.row, pressed && styles.rowPressed]}
      accessibilityRole="radio"
      accessibilityState={{ selected }}
      accessibilityLabel={a11yLabel}
    >
      <View style={styles.rowText}>
        {children}
        <Text style={styles.rowCaption}>{caption}</Text>
      </View>
      {selected ? <Ionicons name="checkmark" size={22} color={color.primary} /> : null}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    // 44pt+ по высоте набирается контентом (две строки) и этими отступами.
    paddingVertical: 14,
  },
  rowPressed: { opacity: 0.55 },
  rowText: { flex: 1, gap: 2 },
  rowTitle: {
    fontFamily: font.display,
    fontSize: 19,
    lineHeight: 24,
    letterSpacing: -0.5,
    color: color.ink,
  },
  rowCaption: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  rule: { height: StyleSheet.hairlineWidth, backgroundColor: color.line },
});
