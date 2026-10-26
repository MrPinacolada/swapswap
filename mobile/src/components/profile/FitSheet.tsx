import { BottomSheetBackdrop, BottomSheetModal, BottomSheetView } from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { patchFit } from '../../api/onboarding';
import { haptics } from '../../lib/haptics';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import type { Figure, Fit } from '../../types/onboarding';
import { FigureTiles, HeightRuler, SIZES_BOTTOM, SIZES_TOP } from '../onboarding2/FitParts';
import type { SizeOption } from '../onboarding2/FitParts';
import { Button } from '../ui/Button';

/**
 * Правка мерок в профиле 2.0 (холст v111, `ProfileEdit*`): одна шторка на пять мерок. Каждый тап
 * сохраняет сразу (`PATCH /users/me/fit`), «Не знаю» — значение `unknown`. Плитки, лента роста и
 * ряды размеров — те же, что на входе (`onboarding2/FitParts`): одна мерка выглядит одинаково везде.
 */
export type FitField = 'figure' | 'height_cm' | 'size_top' | 'size_bottom' | 'size_shoe';

export interface FitSheetHandle {
  open: (field: FitField, fit: Fit | null) => void;
}

/** Обувь 35–46 — вся шкала `SHOE_*` бэка (владелец 26.10: «размеры обуви в профиле пишем»). */
const SIZES_SHOE: readonly SizeOption[] = Array.from({ length: 12 }, (_, i) => String(35 + i)).map((n) => ({
  label: n,
  code: `SHOE_${n}`,
}));

/** Низ до 52; на входе ряд короче, ему тесно в строку. Ячейка профиля читает подпись отсюда же. */
export const SIZES_BOTTOM_FULL: readonly SizeOption[] = [...SIZES_BOTTOM, { label: '52', code: 'APPAREL_52' }];

const TITLES: Record<FitField, string> = {
  figure: 'Фигура',
  height_cm: 'Рост',
  size_top: 'Размер верха',
  size_bottom: 'Размер низа',
  size_shoe: 'Размер обуви',
};

export const FitSheet = forwardRef<FitSheetHandle, { onSaved: (fit: Fit) => void }>(function FitSheet(
  { onSaved },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);
  const [field, setField] = useState<FitField>('figure');
  const [fit, setFit] = useState<Fit | null>(null);
  const [height, setHeight] = useState<number | null>(null);

  useImperativeHandle(
    ref,
    () => ({
      open: (f, current) => {
        setField(f);
        setFit(current);
        setHeight(current?.height_cm ?? 165);
        sheet.current?.present();
      },
    }),
    [],
  );

  const save = useCallback(
    (patch: Partial<Fit>, close: boolean) => {
      patchFit(patch)
        .then((next) => {
          setFit(next);
          onSaved(next);
          if (close) sheet.current?.dismiss();
        })
        .catch(() => showToast('Не получилось сохранить. Попробуй ещё раз.'));
    },
    [onSaved, showToast],
  );

  const backdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );

  // Четыре в ряд: четверть ряда за вычетом трёх зазоров (холст `ProfileEditTop`).
  const chipW = Math.floor((useWindowDimensions().width - 2 * space.gutter - 3 * GAP) / 4);
  const sizes = field === 'size_top' ? SIZES_TOP : field === 'size_bottom' ? SIZES_BOTTOM_FULL : SIZES_SHOE;

  return (
    <BottomSheetModal
      ref={sheet}
      enableDynamicSizing
      backdropComponent={backdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        <Text style={styles.title}>{TITLES[field]}</Text>
        {field === 'figure' ? (
          <>
            <FigureTiles
              bare
              value={fit?.figure && fit.figure !== 'unknown' ? fit.figure : null}
              onChange={(f: Figure) => save({ figure: f }, false)}
            />
            <Unknown onPress={() => save({ figure: 'unknown' }, true)} />
          </>
        ) : field === 'height_cm' ? (
          <>
            <HeightRuler value={height} onChange={setHeight} />
            <Unknown onPress={() => save({ height_cm: null }, true)} />
            <Button label="Готово" onPress={() => save({ height_cm: height }, true)} />
          </>
        ) : (
          <View style={styles.grid} accessibilityRole="radiogroup" accessibilityLabel={TITLES[field]}>
            {[...sizes, { label: 'Не знаю', code: 'unknown' }].map((o) => {
              const on = fit?.[field] === o.code;
              const unknown = o.code === 'unknown';
              return (
                <Pressable
                  key={o.code}
                  onPress={() => {
                    haptics.tick();
                    save({ [field]: o.code } as Partial<Fit>, true);
                  }}
                  accessibilityRole="radio"
                  accessibilityState={{ checked: on }}
                  style={({ pressed }) => [
                    styles.chip,
                    { width: chipW },
                    unknown && styles.chipWide,
                    on && styles.chipOn,
                    pressed && styles.pressed,
                  ]}
                >
                  <Text
                    style={[styles.chipText, unknown && styles.chipTextUnknown, on && styles.chipTextOn]}
                    maxFontSizeMultiplier={1.2}
                  >
                    {o.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        )}
      </BottomSheetView>
    </BottomSheetModal>
  );
});

/** «Не знаю» — тихой ссылкой справа, как в холсте (`ProfileEdit`, `ProfileEditHeight`). */
function Unknown({ onPress }: { onPress: () => void }) {
  return (
    <View style={styles.footer}>
      <Pressable
        onPress={() => {
          haptics.tick();
          onPress();
        }}
        accessibilityRole="button"
        hitSlop={6}
        style={({ pressed }) => [styles.unknown, pressed && styles.pressed]}
      >
        <Text style={styles.unknownText}>Не знаю</Text>
      </Pressable>
    </View>
  );
}

const GAP = 8;

const styles = StyleSheet.create({
  bg: { backgroundColor: color.surface, borderTopLeftRadius: 24, borderTopRightRadius: 24 },
  indicator: { backgroundColor: '#d8c9cf', width: 36 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 12 },
  title: { fontFamily: font.bold, fontSize: 20, lineHeight: 26, color: color.ink },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: GAP, marginTop: 2 },
  chip: {
    height: 48,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  chipWide: { width: '100%' },
  chipOn: { backgroundColor: color.ink, borderColor: color.ink },
  chipText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  chipTextUnknown: { fontSize: 15, color: color.muted },
  chipTextOn: { color: color.white },
  footer: { flexDirection: 'row', justifyContent: 'flex-end', marginTop: -4 },
  unknown: { minHeight: 44, justifyContent: 'center' },
  unknownText: { fontFamily: font.semibold, fontSize: 14, color: color.muted },
  pressed: { opacity: 0.6 },
});
