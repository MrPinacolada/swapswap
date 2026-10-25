/**
 * Мерки «Пока примеряю» (холст `WaitFigure`, `08-wave1-spec.md` §3): силуэты фигуры (без «Не знаю»,
 * владелец 19.10), лента роста с числом, чипы размеров. Без выбора по умолчанию; каждый ответ уходит сразу.
 * Профиль (волна 7) возьмёт эти же куски.
 */
import { useRef, useState } from 'react';
import type { NativeScrollEvent, NativeSyntheticEvent } from 'react-native';
import {
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';

import { haptics } from '../../lib/haptics';
import { color, font } from '../../theme';
import type { Figure } from '../../types/onboarding';

const FIGURES: { key: Exclude<Figure, 'unknown'>; label: string; img: number }[] = [
  { key: 'shoulders', label: 'Плечи шире бёдер', img: require('../../../assets/figures/figure-shoulders.png') },
  { key: 'hips', label: 'Бёдра шире плеч', img: require('../../../assets/figures/figure-hips.png') },
  {
    key: 'hourglass',
    label: 'Плечи и бёдра равны, талия заметна',
    img: require('../../../assets/figures/figure-hourglass.png'),
  },
  {
    key: 'straight',
    label: 'Плечи и бёдра равны, талия мягкая',
    img: require('../../../assets/figures/figure-straight.png'),
  },
  { key: 'round', label: 'Округлая линия в талии', img: require('../../../assets/figures/figure-round.png') },
];

export function FigureTiles({
  value,
  onChange,
  bare = false,
}: {
  value: Figure | null;
  onChange: (f: Figure) => void;
  /** Без своей шапки — в шторке профиля заголовок «Фигура» уже есть (холст `ProfileEdit`). */
  bare?: boolean;
}) {
  const picked = FIGURES.find((f) => f.key === value);
  return (
    <View>
      {bare ? null : (
        <View style={styles.sectionHead}>
          <Text style={styles.sectionTitle}>Фигура</Text>
          <Text style={styles.sectionNote}>точность не нужна</Text>
        </View>
      )}
      <View style={styles.figures} accessibilityRole="radiogroup" accessibilityLabel="Фигура">
        {FIGURES.map((f) => {
          const on = value === f.key;
          return (
            <Pressable
              key={f.key}
              onPress={() => {
                haptics.tick();
                onChange(f.key);
              }}
              accessibilityRole="radio"
              accessibilityState={{ checked: on }}
              accessibilityLabel={f.label}
              style={[styles.figure, on && styles.figureOn]}
            >
              <Image source={f.img} style={styles.figureImg} resizeMode="contain" />
            </Pressable>
          );
        })}
      </View>
      <View style={styles.figureFoot}>
        <Text style={styles.figureCaption} numberOfLines={1}>
          {picked?.label ?? ' '}
        </Text>
      </View>
    </View>
  );
}

const H_MIN = 140;
const H_MAX = 200;
const TICK = 10;
const H_START = 165;

/** Лента роста: 1 см = 10 точек, метка каждые 10 см, риска по центру. */
export function HeightRuler({ value, onChange }: { value: number | null; onChange: (cm: number) => void }) {
  const { width } = useWindowDimensions();
  const ref = useRef<ScrollView>(null);
  const [shown, setShown] = useState<number>(value ?? H_START);
  // Без выбора по умолчанию: число появляется, когда ленту тронули (или рост уже сохранён).
  const [touched, setTouched] = useState(value != null);
  const side = width / 2 - TICK / 2;
  const values = Array.from({ length: H_MAX - H_MIN + 1 }, (_, i) => H_MIN + i);

  const atOffset = (x: number) => Math.min(H_MAX, Math.max(H_MIN, H_MIN + Math.round(x / TICK)));
  const onScroll = (e: NativeSyntheticEvent<NativeScrollEvent>) => {
    const v = atOffset(e.nativeEvent.contentOffset.x);
    if (v !== shown) {
      setShown(v);
      if (v % 5 === 0) haptics.tick();
    }
  };
  const settle = (e: NativeSyntheticEvent<NativeScrollEvent>) => onChange(atOffset(e.nativeEvent.contentOffset.x));
  const step = (d: number) => {
    const v = Math.min(H_MAX, Math.max(H_MIN, (value ?? shown) + d));
    setShown(v);
    setTouched(true);
    ref.current?.scrollTo({ x: (v - H_MIN) * TICK, animated: true });
    onChange(v);
  };

  return (
    <View>
      <View style={styles.sectionHead}>
        <Text style={styles.sectionTitle}>Рост</Text>
        <View style={styles.heightValue}>
          <Text style={styles.heightNum}>{touched ? shown : '—'}</Text>
          <Text style={styles.heightUnit}>см</Text>
        </View>
      </View>
      <View
        style={[styles.ruler, { marginHorizontal: -24 }]}
        accessible
        accessibilityRole="adjustable"
        accessibilityLabel="Рост"
        accessibilityValue={{ min: H_MIN, max: H_MAX, now: value ?? undefined, text: value ? `${value} сантиметров` : 'не указан' }}
        accessibilityActions={[{ name: 'increment' }, { name: 'decrement' }]}
        onAccessibilityAction={(e) => step(e.nativeEvent.actionName === 'increment' ? 1 : -1)}
      >
        <ScrollView
          ref={ref}
          horizontal
          showsHorizontalScrollIndicator={false}
          snapToInterval={TICK}
          decelerationRate="fast"
          scrollEventThrottle={16}
          onScroll={onScroll}
          onScrollBeginDrag={() => setTouched(true)}
          onMomentumScrollEnd={settle}
          onScrollEndDrag={(e) => {
            if (Math.abs(e.nativeEvent.velocity?.x ?? 0) < 0.05) settle(e);
          }}
          contentOffset={{ x: ((value ?? H_START) - H_MIN) * TICK, y: 0 }}
          contentContainerStyle={{ paddingHorizontal: side }}
          importantForAccessibility="no-hide-descendants"
        >
          {values.map((cm) => (
            <View key={cm} style={styles.tickBox}>
              <View style={[styles.tick, cm % 10 === 0 ? styles.tickMajor : cm % 5 === 0 ? styles.tickMid : null]} />
              {cm % 10 === 0 ? (
                <Text style={styles.tickLabel} numberOfLines={1}>
                  {cm}
                </Text>
              ) : null}
            </View>
          ))}
        </ScrollView>
        {/* Края гаснут в фон экрана (холст `WaitFigure`: 48 pt). */}
        <View pointerEvents="none" style={[styles.rulerFade, styles.rulerFadeLeft]} />
        <View pointerEvents="none" style={[styles.rulerFade, styles.rulerFadeRight]} />
        <View pointerEvents="none" style={[styles.needle, { left: width / 2 - 1 }]} />
      </View>
    </View>
  );
}

export interface SizeOption {
  label: string;
  /** Код шкалы D-52 (`ItemSize`): бэк принимает только его, «XS» или «40» как есть — 422. */
  code: string;
}

/** Буква → российский размер по той же таблице, что `category_service._APPAREL_LETTER`. */
export const SIZES_TOP: readonly SizeOption[] = [
  { label: 'XS', code: 'APPAREL_42' },
  { label: 'S', code: 'APPAREL_44' },
  { label: 'M', code: 'APPAREL_46' },
  { label: 'L', code: 'APPAREL_48' },
  { label: 'XL', code: 'APPAREL_50' },
  { label: 'XXL', code: 'APPAREL_52' },
];
export const SIZES_BOTTOM: readonly SizeOption[] = ['40', '42', '44', '46', '48', '50'].map((n) => ({
  label: n,
  code: `APPAREL_${n}`,
}));

export function SizeRow({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: readonly SizeOption[];
  value: string | null;
  onChange: (code: string) => void;
}) {
  return (
    <View style={styles.sizeRow} accessibilityRole="radiogroup" accessibilityLabel={label}>
      <Text style={styles.sizeLabel}>{label}</Text>
      {options.map((o) => {
        const on = value === o.code;
        return (
          <Pressable
            key={o.code}
            onPress={() => {
              haptics.tick();
              onChange(o.code);
            }}
            accessibilityRole="radio"
            accessibilityState={{ checked: on }}
            style={[styles.size, on && styles.sizeOn]}
          >
            <Text style={[styles.sizeText, on && styles.sizeTextOn]} maxFontSizeMultiplier={1.2}>
              {o.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  sectionHead: {
    marginTop: 18,
    flexDirection: 'row',
    alignItems: 'baseline',
    justifyContent: 'space-between',
  },
  sectionTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  sectionNote: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  figures: { flexDirection: 'row', gap: 8, marginTop: 8 },
  figure: {
    flex: 1,
    height: 100,
    borderRadius: 14,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  figureOn: { borderWidth: 2, borderColor: color.ink },
  figureImg: { width: 30, height: 90 },
  figureFoot: {
    marginTop: 6,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
  },
  figureCaption: { flex: 1, fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.ink },
  heightValue: { flexDirection: 'row', alignItems: 'baseline', gap: 4 },
  heightNum: { fontFamily: font.display, fontSize: 22, lineHeight: 26, letterSpacing: -0.4, color: color.ink },
  heightUnit: { fontFamily: font.semibold, fontSize: 14, lineHeight: 20, color: color.muted },
  ruler: {
    marginTop: 8,
    height: 56,
    backgroundColor: color.surface,
    borderTopWidth: 1,
    borderBottomWidth: 1,
    borderColor: color.line,
  },
  tickBox: { width: TICK, alignItems: 'center' },
  tick: { width: 1.5, height: 9, backgroundColor: color.ink },
  tickMid: { height: 16 },
  tickMajor: { height: 24 },
  tickLabel: {
    position: 'absolute',
    top: 30,
    width: 40,
    textAlign: 'center',
    fontFamily: font.semibold,
    fontSize: 12,
    color: color.muted,
  },
  rulerFade: { position: 'absolute', top: 0, bottom: 0, width: 48 },
  rulerFadeLeft: { left: 0, experimental_backgroundImage: `linear-gradient(90deg, ${color.bg}, rgba(244,235,239,0))` },
  rulerFadeRight: { right: 0, experimental_backgroundImage: `linear-gradient(270deg, ${color.bg}, rgba(244,235,239,0))` },
  needle: {
    position: 'absolute',
    top: 0,
    bottom: 0,
    width: 2,
    borderRadius: 1,
    backgroundColor: color.accentDeep,
  },
  sizeRow: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: 8 },
  sizeLabel: { width: 38, fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.muted },
  size: {
    flex: 1,
    minWidth: 44,
    height: 44,
    borderRadius: 999,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sizeOn: { backgroundColor: color.ink, borderColor: color.ink },
  sizeText: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  sizeTextOn: { color: color.white },
});
