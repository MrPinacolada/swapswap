import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import React, { useCallback, useRef } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, radius, space } from '../../theme';

/**
 * D-86: пометка сервисного профиля платформы.
 *
 * Такие профили публикуют вещи, собранные на выездном расхламлении, и на встречу приезжает
 * представитель сервиса, а не человек с аватарки.
 *
 * ЧТО ЗДЕСЬ НЕЛЬЗЯ УБРАТЬ. Сама пометка обязана быть видна ДО того, как человек договорился о
 * встрече — на этом условии legal-гейт и пропустил всю конструкцию (ст. 152.1 ГК, правила
 * магазинов про имперсонацию). Раскрытие, спрятанное в пользовательском соглашении, не защищает
 * никого. А вот ОБЪЯСНЕНИЕ прятать можно и нужно: два серых предложения в шапке профиля никто не
 * читает, зато они отодвигают вещи вниз (owner 2026-08-09). Поэтому ярлык + шторка по тапу.
 *
 * Два веса намеренно:
 * `plain` (по умолчанию) — плоская подпись с иконкой для шапок профиля и карточки контрагента.
 *   Не заливка-пилюля: ниже по экрану идут чипы размера и состояния той же формы, и пометка
 *   идентичности, неотличимая от них, перестаёт читаться как сигнал доверия (ux-гейт).
 * `compact` — заливка для плотных строк, где рядом и так подписи (шит избранного).
 *
 * Цвет нейтральный: зелёный в палитре занят под «отдаю», роза — под «беру». Сервисный профиль
 * не действие, а свойство собеседника, и чужой семантический цвет занимать не должен.
 */
const LABEL = 'Сервисный профиль SWAP';
const EXPLAIN =
  'Вещи для этого профиля собраны на выездном расхламлении — их привозят люди, ' +
  'которые расхламляли гардероб. Передаёт вещь представитель сервиса.';

export function ServiceBadge({ compact = false }: { compact?: boolean }): React.ReactElement {
  const sheet = useRef<BottomSheetModal>(null);
  const insets = useSafeAreaInsets();
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      // pressBehavior задан явно: шторка открывается поверх другой, и «ткнуть мимо» — первое, что
      // человек пробует, чтобы вернуться назад. Молчащий тап читается как зависание.
      <BottomSheetBackdrop
        {...props}
        appearsOnIndex={0}
        disappearsOnIndex={-1}
        pressBehavior="close"
      />
    ),
    [],
  );

  return (
    <>
      <Pressable
        style={({ pressed }) => [
          compact ? styles.pill : styles.plain,
          pressed && styles.pressed,
        ]}
        onPress={() => sheet.current?.present()}
        accessibilityRole="button"
        accessibilityLabel={`${LABEL}. Нажми, чтобы узнать подробнее`}
        hitSlop={8}
      >
        {compact ? null : (
          <Ionicons name="storefront-outline" size={14} color={color.muted} />
        )}
        <Text style={compact ? styles.pillText : styles.plainText} numberOfLines={1}>
          {compact ? 'сервис SWAP' : LABEL}
        </Text>
      </Pressable>

      {/* stackBehavior по умолчанию — 'switch': открывая эту шторку, gorhom ЗАКРЫВАЕТ ту, из
          которой её позвали. А зовут её как раз изнутри двух других шторок (карточка участника
          сделки, шит избранного) — и на симуляторе это выглядело так: тап по ярлыку схлопывает
          карточку собеседника и не показывает ничего. Объяснения нет, да ещё и потерян экран, на
          котором человек был. 'push' кладёт шторку ПОВЕРХ родительской и возвращает её при
          закрытии. */}
      <BottomSheetModal
        ref={sheet}
        stackBehavior="push"
        enableDynamicSizing
        backdropComponent={renderBackdrop}
        backgroundStyle={styles.sheetBg}
      >
        <BottomSheetView style={[styles.sheet, { paddingBottom: insets.bottom + space.lg }]}>
          <View style={styles.sheetHead}>
            <Ionicons name="storefront-outline" size={18} color={color.ink} />
            <Text style={styles.sheetTitle}>{LABEL}</Text>
          </View>
          <Text style={styles.sheetBody}>{EXPLAIN}</Text>
        </BottomSheetView>
      </BottomSheetModal>
    </>
  );
}

const styles = StyleSheet.create({
  // Выравнивание задаёт РОДИТЕЛЬ: `alignSelf` здесь перебивал центрированную шапку профиля.
  plain: { flexDirection: 'row', alignItems: 'center', gap: 5, paddingVertical: 4 },
  plainText: { color: color.muted, fontSize: 13, fontFamily: font.medium },
  pill: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingVertical: 4,
    paddingHorizontal: 9,
  },
  // ink на surfaceSunk ≈ 11:1 — читается и на бледном фоне.
  pillText: { color: color.ink, fontSize: 11.5, fontFamily: font.semibold },
  pressed: { opacity: 0.55 },

  sheetBg: { backgroundColor: color.surface },
  sheet: { paddingHorizontal: space.lg, paddingTop: space.sm },
  sheetHead: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 10 },
  sheetTitle: { color: color.ink, fontSize: 17, fontFamily: font.semibold },
  sheetBody: { color: color.muted, fontSize: 15, lineHeight: 21 },
});
