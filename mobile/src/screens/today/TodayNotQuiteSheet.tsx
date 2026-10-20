/**
 * «Не очень» на «Сегодня» (холст `TodayNotQuite`, 9г, `08-wave1-spec.md` §5.5): «Что не так?»,
 * чипы без выбора, «Другие сочетания» раскладкой из её вещей (только чтение). У бесплатного тарифа
 * примерки «этого сочетания» нет — кнопка появится у платных с волной 6.
 *
 * Тот же лист открывает 8а «Другое сочетание ›» — без чипов (`chips=false`).
 */
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getOnboardingAlternatives } from '../../api/onboarding';
import { getTodayAlternatives } from '../../api/today';
import { Img } from '../../components/ui/Img';
import { haptics } from '../../lib/haptics';
import { color, font } from '../../theme';
import type { OnboardingAlternative } from '../../types/onboarding';
import type { TodayAlternative } from '../../types/today';
import { ItemsGrid } from './ItemsGrid';

export type TodayMehReason = 'not_my_style' | 'not_weather' | 'too_bold' | 'no_such_items';

const CHIPS: { key: TodayMehReason; label: string }[] = [
  { key: 'not_my_style', label: 'Не мой стиль' },
  { key: 'not_weather', label: 'Не по погоде' },
  { key: 'too_bold', label: 'Слишком смело' },
  { key: 'no_such_items', label: 'Нет таких вещей' },
];

interface Props {
  chips: boolean;
  /** 8а: сочетания из отмеченного в колоде — в шкафу на первый день только вещи образа входа. */
  onboarding?: boolean;
  reasons: TodayMehReason[];
  onReasons: (next: TodayMehReason[]) => void;
}

export const TodayNotQuiteSheet = forwardRef<BottomSheetModal, Props>(function TodayNotQuiteSheet(
  { chips, onboarding = false, reasons, onReasons },
  ref,
) {
  const insets = useSafeAreaInsets();
  const [alts, setAlts] = useState<TodayAlternative[] | null>(null);
  const [onbAlts, setOnbAlts] = useState<OnboardingAlternative[] | null>(null);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    setFailed(false);
    if (onboarding) {
      getOnboardingAlternatives()
        .then((a) => {
          setOnbAlts(a);
          setAlts([]);
        })
        .catch(() => setFailed(true));
      return;
    }
    getTodayAlternatives()
      .then(setAlts)
      .catch(() => setFailed(true));
  }, [onboarding]);

  const renderBackdrop = useCallback(
    (p: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.42} />
    ),
    [],
  );

  const toggle = (r: TodayMehReason) => {
    haptics.tick();
    onReasons(reasons.includes(r) ? reasons.filter((x) => x !== r) : [...reasons, r]);
  };

  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
      onChange={(i) => {
        if (i >= 0 && alts == null) load();
      }}
    >
      <BottomSheetScrollView contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 24 }]}>
        {chips ? (
          <>
            <Text style={styles.title}>Что не так?</Text>
            <Text style={styles.body}>Можно не отвечать, завтра учту.</Text>
            <View style={styles.chips}>
              {CHIPS.map((c) => {
                const on = reasons.includes(c.key);
                return (
                  <Pressable
                    key={c.key}
                    onPress={() => toggle(c.key)}
                    accessibilityRole="button"
                    accessibilityState={{ selected: on }}
                    style={[styles.chip, on && styles.chipOn]}
                  >
                    <Text style={[styles.chipText, on && styles.chipTextOn]}>{c.label}</Text>
                  </Pressable>
                );
              })}
            </View>
          </>
        ) : null}
        <Text style={[styles.altHead, !chips && styles.altHeadTop]}>Другие сочетания</Text>
        {failed ? (
          <Pressable onPress={load} accessibilityRole="button" style={styles.state}>
            <Text style={styles.body}>Не загрузилось. Нажми, чтобы повторить.</Text>
          </Pressable>
        ) : alts == null ? (
          <View style={styles.state}>
            <ActivityIndicator color={color.primaryDeep} />
          </View>
        ) : onbAlts && onbAlts.length ? (
          <View style={styles.alts}>
            {onbAlts.map((a) => (
              <View key={a.caption + a.items.map((i) => i.product_id).join('-')} style={styles.alt}>
                <View style={[styles.altGrid, styles.onbGrid]} accessibilityLabel={a.caption}>
                  <Img uri={a.items[0]?.photo} style={styles.onbBig} contentFit="cover" />
                  <View style={styles.onbCol}>
                    {a.items.slice(1, 3).map((it) => (
                      <Img key={it.product_id} uri={it.photo} style={styles.onbSmall} contentFit="cover" />
                    ))}
                  </View>
                </View>
                <Text style={styles.altCaption} numberOfLines={2}>
                  {a.caption}
                </Text>
              </View>
            ))}
          </View>
        ) : alts.length === 0 ? (
          <Text style={styles.body}>Пока не из чего. Сними ещё пару своих вещей.</Text>
        ) : (
          <View style={styles.alts}>
            {alts.map((a) => (
              // Сочетания временные, у всех `look.id = 0`: ключ — состав (красная ошибка ключей 20.10).
              <View key={a.look.items.map((li) => li.item.id).join('-')} style={styles.alt}>
                <ItemsGrid
                  items={a.look.items.map((li) => li.item)}
                  limit={3}
                  style={styles.altGrid}
                  radius={9}
                  gap={4}
                  tile={color.surface}
                />
              </View>
            ))}
          </View>
        )}
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.surface },
  indicator: { backgroundColor: '#d9c6ce', width: 36 },
  content: { paddingHorizontal: 24, paddingTop: 8 },
  title: { fontFamily: font.bold, fontSize: 22, lineHeight: 28, color: color.ink },
  body: { marginTop: 4, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 12 },
  chip: {
    height: 44,
    paddingHorizontal: 14,
    borderRadius: 999,
    backgroundColor: color.surface,
    borderWidth: 1.5,
    borderColor: color.line,
    justifyContent: 'center',
  },
  chipOn: { backgroundColor: color.ink, borderColor: color.ink },
  chipText: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  chipTextOn: { color: color.white },
  altHead: { marginTop: 20, fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: color.ink },
  altHeadTop: { marginTop: 8 },
  state: { paddingVertical: 20, alignItems: 'center' },
  alts: { flexDirection: 'row', gap: 10, marginTop: 10 },
  alt: { flex: 1, maxWidth: '33%' },
  altGrid: { height: 132, padding: 5, borderRadius: 14, backgroundColor: color.surfaceSunk },
  onbGrid: { flexDirection: 'row', gap: 4 },
  onbBig: { flex: 1.2, borderRadius: 9 },
  onbCol: { flex: 1, gap: 4 },
  onbSmall: { flex: 1, borderRadius: 9 },
  altCaption: { marginTop: 6, fontFamily: font.semibold, fontSize: 12, lineHeight: 16, color: color.ink },
});
