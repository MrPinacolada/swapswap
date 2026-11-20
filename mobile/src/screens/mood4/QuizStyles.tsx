/**
 * Анкета v4, Г2 «Стиль n из 28» и Г3 «Половина позади» (холст Mb4Style, Mb4StyleMarked, Mb4Half).
 * Название, палитра, картинка «четыре образа» (220 в высоту, листается вбок, точки по четвертям,
 * тап — на весь экран с зумом), слова «да / нет / снято», пять ответов. «Дальше» — когда есть ответ.
 * Каждый ответ сразу в стор анкеты; продолжение — с первого неотвеченного.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  type NativeScrollEvent,
  type NativeSyntheticEvent,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Img, prefetchImages } from '../../components/ui/Img';
import { PhotoViewer } from '../../components/ui/PhotoViewer';
import { haptics } from '../../lib/haptics';
import { CORE_N, nextMark, resumeIndex } from '../../lib/mood4';
import { useMood4 } from '../../store/mood4';
import { color, font } from '../../theme';
import type { Mood4React } from '../../types/style';
import { M4Bar, M4Chip, M4Chips, M4Dots, M4Main, M4Progress, M4Sub, M4Title, PAPER } from './parts';

const STRIP_H = 220;
/** Картинки стилей ~1000×520. */
const STRIP_RATIO = 1000 / 520;

export function QuizStyles({
  onDone,
  onExit,
  onSave,
  startAt,
}: {
  onDone: () => void;
  onExit?: () => void;
  /** Вкладка «Стиль»: «Готово» в шапке — сохранить и выйти. */
  onSave?: () => void;
  /** С какого стиля начать (вкладка, «Изменить ответы» — с первого). Нет — первый неотвеченный. */
  startAt?: number;
}) {
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const state = useMood4((s) => s.state);
  const patch = useMood4((s) => s.patch);
  const answers = state?.answers;
  const styles4 = state?.catalog.styles;
  const total = answers?.order.length || 28;
  const [i, setI] = useState(() => startAt ?? (answers ? resumeIndex(answers) : 0));
  const [half, setHalf] = useState(false);
  const [quarter, setQuarter] = useState(0);
  const [zoom, setZoom] = useState<string | null>(null);
  const strip = useRef<ScrollView>(null);
  const body = useRef<ScrollView>(null);

  const id = answers?.order[i];
  const style = useMemo(() => styles4?.find((s) => s.id === id) ?? null, [styles4, id]);
  const verdict = id ? answers?.r[id] : undefined;
  const marks = (id && answers?.tok[id]) || {};

  // Следующая картинка — заранее: листают быстро.
  useEffect(() => {
    if (!answers || !styles4) return;
    const next = answers.order[i + 1];
    const img = styles4.find((s) => s.id === next)?.img;
    if (img) prefetchImages([img]);
  }, [answers, styles4, i]);

  const go = useCallback(
    (to: number) => {
      setI(to);
      setQuarter(0);
      strip.current?.scrollTo({ x: 0, animated: false });
      body.current?.scrollTo({ y: 0, animated: false });
    },
    [],
  );

  const next = useCallback(() => {
    if (!verdict) return;
    haptics.tick();
    if (i + 1 >= total) {
      onDone();
      return;
    }
    if (i + 1 === CORE_N) setHalf(true);
    go(i + 1);
  }, [go, i, onDone, total, verdict]);

  const back = useCallback(() => {
    if (half) {
      setHalf(false);
      go(CORE_N - 1);
      return;
    }
    if (i > 0) go(i - 1);
    else onExit?.();
  }, [go, half, i, onExit]);

  const imgW = STRIP_H * STRIP_RATIO;
  const onStrip = (e: NativeSyntheticEvent<NativeScrollEvent>) => {
    const max = Math.max(1, e.nativeEvent.contentSize.width - e.nativeEvent.layoutMeasurement.width);
    setQuarter(Math.min(3, Math.round((e.nativeEvent.contentOffset.x / max) * 3)));
  };

  if (!answers || !style || !id) return <View style={[styles.root, { paddingTop: insets.top }]} />;

  if (half) {
    return (
      <View style={[styles.root, { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 16 }]}>
        <M4Bar step={`Стиль ${CORE_N} из ${total}`} onBack={back} right={onSave ? 'Готово' : undefined} onRight={onSave} />
        <M4Progress frac={CORE_N / total} />
        <View style={styles.center}>
          <M4Title top={0}>Половина позади</M4Title>
          <M4Sub>
            {`Ещё ${total - CORE_N} стилей, около двух минут. Чем больше отметишь, тем точнее мудборды попадут в тебя.`}
          </M4Sub>
        </View>
        <M4Main label="Продолжить" onPress={() => setHalf(false)} />
      </View>
    );
  }

  const react = (v: Mood4React) => {
    haptics.tick();
    patch({ r: { [id]: v } });
  };

  return (
    <View style={[styles.root, { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 12 }]}>
      <M4Bar
        step={`Стиль ${i + 1} из ${total}`}
        onBack={i > 0 || onExit ? back : undefined}
        right={onSave ? 'Готово' : undefined}
        onRight={onSave}
      />
      <M4Progress frac={(i + 1) / total} />
      <ScrollView ref={body} style={styles.flex} contentContainerStyle={styles.body} showsVerticalScrollIndicator={false}>
        <M4Title top={14}>{style.name}</M4Title>
        <View style={styles.pal} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
          {style.pal.map((c, k) => (
            <View key={k} style={[styles.palDot, { backgroundColor: c }]} />
          ))}
        </View>
        <ScrollView
          ref={strip}
          horizontal
          showsHorizontalScrollIndicator={false}
          onScroll={onStrip}
          scrollEventThrottle={32}
          style={[styles.strip, { width }]}
          contentContainerStyle={styles.stripIn}
        >
          <Pressable
            onPress={() => setZoom(style.img)}
            accessibilityRole="imagebutton"
            accessibilityLabel={`Четыре образа в стиле «${style.name}». Открыть крупно`}
          >
            <Img uri={style.img} style={[styles.looks, { width: imgW }]} contentFit="cover" priority="high" />
          </Pressable>
        </ScrollView>
        <M4Dots n={4} cur={quarter} top={8} />
        <M4Chips top={10} gap={6}>
          {style.words.map((w) => (
            <M4Chip
              key={w}
              label={w}
              state={marks[w] === 'yes' ? 'on' : marks[w] === 'no' ? 'no' : ''}
              onPress={() => {
                haptics.tick();
                patch({ tok: { [id]: { [w]: nextMark(marks[w]) } } });
              }}
            />
          ))}
        </M4Chips>
        <Text style={styles.ask}>Это твой стиль?</Text>
        <M4Chips top={8} gap={6}>
          {state.catalog.react.map((r) => (
            <M4Chip
              key={r.key}
              label={r.label}
              role="radio"
              state={verdict === r.key ? 'pick' : ''}
              onPress={() => react(r.key)}
            />
          ))}
        </M4Chips>
      </ScrollView>
      <M4Main label="Дальше" disabled={!verdict} onPress={next} />
      <PhotoViewer
        uri={zoom}
        onClose={() => setZoom(null)}
        accessibilityLabel={`Четыре образа в стиле «${style.name}»`}
        hint="Щипок приближает"
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: 24, backgroundColor: PAPER },
  flex: { flex: 1 },
  body: { paddingBottom: 12 },
  center: { flex: 1, justifyContent: 'center' },
  pal: { flexDirection: 'row', gap: 8, marginTop: 10 },
  palDot: {
    width: 24,
    height: 24,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: 'rgba(39,33,40,0.15)',
  },
  strip: { marginTop: 14, marginLeft: -24, flexGrow: 0 },
  stripIn: { paddingHorizontal: 24 },
  looks: { height: STRIP_H, borderRadius: 16, backgroundColor: color.surfaceSunk },
  ask: { marginTop: 12, fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: color.ink },
});
