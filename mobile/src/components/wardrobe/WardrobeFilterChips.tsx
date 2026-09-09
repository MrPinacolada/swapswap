import { useEffect } from 'react';
import { Pressable, ScrollView, StyleSheet, Text } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  interpolateColor,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

import { haptics } from '../../lib/haptics';
import {
  BUCKET_LABEL,
  WARDROBE_PICKER_BUCKETS,
  type WardrobeBucket,
} from '../../lib/wardrobe';
import type { WardrobeFilter } from '../../lib/wardrobeHome';
import { color, dur, easeOut, font, radius, space } from '../../theme';
import type { WardrobeCustomCategory } from '../../types/wardrobe';

/** Тип фильтра переехал в `lib/wardrobeHome` (чистый модуль под jest) — здесь реэкспорт, чтобы
 *  прежние импорты из компонента продолжали работать. */
export type { WardrobeFilter };

interface Props {
  counts: Record<WardrobeBucket, number>;
  /** D-94: полки юзера — свои бирки со счётчиками, после базовых. */
  customs: WardrobeCustomCategory[];
  customCounts: Record<number, number>;
  total: number;
  /** Сколько в шкафу снимков из избранного. 0 — бирки «Избранное» нет вовсе: это не пустая
   *  категория, а срез, которого у человека может не быть в принципе. */
  feedCount: number;
  selected: WardrobeFilter;
  onSelect: (f: WardrobeFilter) => void;
  /** «+ Свой шкаф» в конце бара (на месте вечной бирки «Другое», owner 2026-08-15). */
  onCreate: () => void;
}

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const TIMING = { duration: dur.d1, easing: EASING, reduceMotion: ReduceMotion.System } as const;

// Rest-фон бирки прозрачный, но интерполируем НЕ через 'transparent' (= rgba(0,0,0,0) —
// середина фейда уходила бы в грязно-серый), а через primaryDeep с нулевой альфой.
const REST_BG = 'rgba(155,58,87,0)';

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

interface ChipProps {
  label: string;
  count: number;
  active: boolean;
  onPress: () => void;
}

/** One filter «швейная бирка» (Ателье): прямоугольник radius.btn с пробитой ДЫРОЧКОЙ слева и
 * лёгким наклоном, будто бирки развешаны на рейле. Rest — прозрачная с line-кантом; active —
 * заливка primaryDeep + белый текст (B-44 ≥6.5:1), бирка доворачивается к −2°. Всё едет на одном
 * progress через dur.d1; ReduceMotion.System collapses the timing to an instant swap. Every chip
 * is tappable — even a 0-count bucket still selects and shows the «пока пусто» grid state, because
 * a non-reactive chip reads as broken, which is worse than an honest empty view. The count is the
 * empty cue; we don't grey/disable (that's what made taps feel dead). */
function FilterChip({ label, count, active, onPress }: ChipProps) {
  const progress = useSharedValue(active ? 1 : 0);
  const pressed = useSharedValue(0);

  useEffect(() => {
    progress.value = withTiming(active ? 1 : 0, TIMING);
  }, [active, progress]);

  // Без наклона (owner 2026-07-23): на маленьких фильтр-бирках rotate читался как «криво», не как
  // шарм — бирочность несут форма radius.btn + дырочка, этого достаточно.
  const containerStyle = useAnimatedStyle(() => ({
    backgroundColor: interpolateColor(progress.value, [0, 1], [REST_BG, color.primaryDeep]),
    borderColor: interpolateColor(progress.value, [0, 1], [color.line, color.primaryDeep]),
    transform: [{ scale: 1 - pressed.value * 0.04 }],
  }));
  const labelStyle = useAnimatedStyle(() => ({
    color: interpolateColor(progress.value, [0, 1], [color.ink, color.onAccent]),
  }));
  const countStyle = useAnimatedStyle(() => ({
    color: interpolateColor(progress.value, [0, 1], [color.muted, color.onAccent]),
  }));

  return (
    <AnimatedPressable
      onPress={onPress}
      onPressIn={() => {
        pressed.value = withTiming(1, { duration: 90, easing: EASING, reduceMotion: ReduceMotion.System });
      }}
      onPressOut={() => {
        pressed.value = withTiming(0, TIMING);
      }}
      style={[styles.chip, containerStyle]}
      accessibilityRole="button"
      accessibilityState={{ selected: active }}
      accessibilityLabel={`${label}, ${count}`}
    >
      {/* «Дырочки» бирки больше нет (owner 2026-09-08: «убрать точку из чипа»): на главном
          экране без комода бирочность не нужна, точка читалась как радио-кнопка. */}
      <Animated.Text style={[styles.label, labelStyle]}>{label}</Animated.Text>
      <Animated.Text style={[styles.count, countStyle]}> · {count}</Animated.Text>
    </AnimatedPressable>
  );
}

/**
 * Есть ли ещё такая бирка в ряду. D-142 (владелец 2026-09-09: «надо кидать на первый чип массива»).
 *
 * Три бирки условные и умеют исчезнуть под выбранным фильтром: полка (её удалили), «Другое»
 * (последнюю вещь перенесли) и «Избранное» (последний импорт удалили или отдали). Сетка тогда
 * пустела, и НИ ОДИН чип не был подсвечен — шкаф выглядел потерянным, а причина не читалась ниоткуда.
 *
 * Правило одно на оба конца: ряд рисует бирку ровно тогда, когда эта функция возвращает true, а
 * экран по ней же откатывает выбор на «Все». Разъедься они — вернётся ровно тот же баг.
 */
export function chipStillExists(
  filter: WardrobeFilter,
  ctx: {
    counts: Partial<Record<string, number>>;
    customs: readonly { id: number }[];
    feedCount: number;
  },
): boolean {
  if (filter === 'ALL') return true;
  if (filter === 'FEED') return ctx.feedCount > 0;
  if (filter === 'OTHER') return (ctx.counts.OTHER ?? 0) > 0;
  if (filter.startsWith('c')) {
    const id = Number(filter.slice(1));
    return ctx.customs.some((c) => c.id === id);
  }
  return true; // базовые бакеты рисуются всегда, даже с нулём
}

export function WardrobeFilterChips({
  counts,
  customs,
  customCounts,
  total,
  feedCount,
  selected,
  onSelect,
  onCreate,
}: Props) {
  const pick = (f: WardrobeFilter) => {
    if (f === selected) return;
    haptics.tick();
    onSelect(f);
  };

  return (
    <ScrollView
      horizontal
      showsHorizontalScrollIndicator={false}
      contentContainerStyle={styles.row}
      // flexGrow:0 + maxHeight: a horizontal ScrollView in a flex column otherwise stretches to fill
      // the vertical space and centres its chips in the middle of the screen — pin it to one line.
      style={styles.bar}
      keyboardShouldPersistTaps="always"
    >
      <FilterChip
        label="Все"
        count={total}
        active={selected === 'ALL'}
        onPress={() => pick('ALL')}
      />
      {WARDROBE_PICKER_BUCKETS.map((b) => (
        <FilterChip
          key={b}
          label={BUCKET_LABEL[b]}
          count={counts[b] ?? 0}
          active={selected === b}
          onPress={() => pick(b)}
        />
      ))}
      {customs.map((c) => (
        <FilterChip
          key={`c${c.id}`}
          label={c.name}
          count={customCounts[c.id] ?? 0}
          active={selected === `c${c.id}`}
          onPress={() => pick(`c${c.id}`)}
        />
      ))}
      {/* «Другое» — только когда там реально что-то лежит (промахи детекта / легаси): вечная
          бирка с нулём и была поводом D-94 (owner 2026-08-15). */}
      {chipStillExists('OTHER', { counts, customs, feedCount }) ? (
        <FilterChip
          label={BUCKET_LABEL.OTHER}
          count={counts.OTHER ?? 0}
          active={selected === 'OTHER'}
          onPress={() => pick('OTHER')}
        />
      ) : null}
      {/* Импорт из «Сохранённого» — ПОПЕРЕЧНЫЙ срез, а не шестой шкаф: чужой снимок лежит в
          «Верхе» ровно как свой, и от бирки требуется ответ на другой вопрос — «что из этого
          вообще моё». Отсюда и слово: «Избранное», никогда не «из ленты» (то занято лентой
          образов — «Скрыть из ленты»). Сумма бирок из-за среза больше total; инвариант уже
          сломан полками (D-94) и сломан осознанно. */}
      {chipStillExists('FEED', { counts, customs, feedCount }) ? (
        <FilterChip
          label="Избранное"
          count={feedCount}
          active={selected === 'FEED'}
          onPress={() => pick('FEED')}
        />
      ) : null}
      <Pressable
        onPress={() => {
          haptics.tick();
          onCreate();
        }}
        style={({ pressed }) => [styles.createChip, pressed ? styles.createPressed : null]}
        accessibilityRole="button"
        accessibilityLabel="Свой шкаф"
      >
        <Text style={styles.createText}>+ Свой шкаф</Text>
      </Pressable>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  bar: { flexGrow: 0, maxHeight: 60 },
  row: { paddingHorizontal: space.gutter, paddingVertical: 6, gap: 8, alignItems: 'center' },
  chip: {
    flexDirection: 'row',
    alignItems: 'center',
    minHeight: 40,
    paddingVertical: 8,
    paddingHorizontal: 13,
    borderRadius: radius.btn,
    borderWidth: 1,
  },
  label: { fontFamily: font.semibold, fontSize: 14 },
  count: { fontFamily: font.medium, fontSize: 14 },
  // «+ Свой шкаф»: не бирка-фильтр, а действие — без дырочки и счётчика, пунктирный кант
  // (как shelfEmpty), чтобы не спутать с плавающей пилюлей «+ Добавить вещь» (гейт UX).
  createChip: {
    minHeight: 40,
    justifyContent: 'center',
    paddingVertical: 8,
    paddingHorizontal: 13,
    borderRadius: radius.btn,
    borderWidth: 1,
    borderColor: color.line,
    borderStyle: 'dashed',
  },
  createPressed: { opacity: 0.55 },
  createText: { fontFamily: font.semibold, fontSize: 14, color: color.primaryDeep },
});
