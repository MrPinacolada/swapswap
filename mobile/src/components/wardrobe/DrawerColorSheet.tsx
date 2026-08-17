import { BottomSheetBackdrop, BottomSheetModal, BottomSheetView } from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { AccessibilityInfo, Pressable, StyleSheet, Text, View } from 'react-native';
import type { ImageSourcePropType } from 'react-native';
import Animated, {
  Extrapolation,
  interpolate,
  interpolateColor,
  runOnJS,
  useAnimatedRef,
  useAnimatedScrollHandler,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  type SharedValue,
} from 'react-native-reanimated';

import { Image } from 'expo-image';

import { haptics } from '../../lib/haptics';
import { artOf, DEFAULT_ART_ID, STACK_ARTS } from '../../lib/stackArts';
import { color, font, radius, space } from '../../theme';
import { Button } from '../ui/Button';
import { WardrobeDrawerTile } from './WardrobeDrawerTile';

export interface DrawerColorHandle {
  open: (drawer: { key: string; label: string; count: number | null; colorway: string }) => void;
}

interface Props {
  /** Коммит по «Готово» — экран сохраняет выбор на сервер. */
  onSave: (key: string, colorway: string) => void;
}

const SWATCH_W = 56;
const SWATCH_H = 66;
const GAP = 12;
const STEP = SWATCH_W + GAP;
const CHANNEL_H = 92;
const DETENT_DEADZONE = 0.15;
const TICK_THROTTLE_MS = 60;

/**
 * D-101 «Картинка»: шторка выбора иллюстрации для одного ящика. Механика — та же рулетка
 * «позиция = выбор», что в композере образов (SlotReel): второй жестовый словарь в одном
 * приложении заводить нельзя. Выбор ЛОКАЛЬНЫЙ (превью меняется вживую), сервер трогает только
 * «Готово» — иначе случайный свайп по барабану переодевал бы полку молча (UX-гейт 2026-08-16).
 *
 * Было «Расцветкой» (D-99): барабан крутил лестницы светлот, которыми красилась одна процедурная
 * стопка. Владелец принёс готовые иллюстрации (2026-08-17) — перекрасить их нельзя, цвет вшит в
 * тысячи контуров, поэтому выбирают теперь картинку целиком. Ручка API (`drawer_colors`) и
 * форма хранения не тронуты: там как лежал `{ключ ящика: id}`, так и лежит.
 */
export const DrawerColorSheet = forwardRef<DrawerColorHandle, Props>(
  function DrawerColorSheet({ onSave }, ref) {
    const sheet = useRef<BottomSheetModal>(null);
    const [drawer, setDrawer] = useState<{
      key: string;
      label: string;
      count: number | null;
    } | null>(null);
    const [picked, setPicked] = useState(DEFAULT_ART_ID);
    const scrollRef = useAnimatedRef<Animated.ScrollView>();
    const scrollX = useSharedValue(0);
    const [channelW, setChannelW] = useState(0);
    const reduce = useReducedMotion();
    const lastTickAt = useRef(0);
    const suppressUntil = useRef(0);
    const screenReader = useRef(false);
    const initialIdx = useRef(0);

    useImperativeHandle(
      ref,
      () => ({
        open: (d) => {
          const idx = Math.max(
            0,
            STACK_ARTS.findIndex((c) => c.id === d.colorway),
          );
          initialIdx.current = idx;
          setDrawer({ key: d.key, label: d.label, count: d.count });
          setPicked(STACK_ARTS[idx]?.id ?? DEFAULT_ART_ID);
          void AccessibilityInfo.isScreenReaderEnabled().then((v) => {
            screenReader.current = v;
          });
          sheet.current?.present();
        },
      }),
      [],
    );

    const renderBackdrop = useCallback(
      (props: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop
          {...props}
          appearsOnIndex={0}
          disappearsOnIndex={-1}
          pressBehavior="close"
        />
      ),
      [],
    );

    // Детент: центрированный образец И ЕСТЬ выбор (контракт SlotReel).
    const onDetent = (idx: number) => {
      const now = Date.now();
      const next = STACK_ARTS[idx];
      if (next == null) return;
      setPicked(next.id);
      if (now < suppressUntil.current) return;
      if (now - lastTickAt.current >= TICK_THROTTLE_MS) {
        lastTickAt.current = now;
        haptics.tick(); // detent, а не решение: commit/moment здесь запрещены гаптик-грамматикой
      }
    };
    const nearest = useSharedValue(0);
    const onScroll = useAnimatedScrollHandler({
      onScroll: (e) => {
        scrollX.value = e.contentOffset.x;
        const raw = e.contentOffset.x / STEP;
        const cand = Math.round(raw);
        if (cand !== nearest.value && Math.abs(raw - cand) < 0.5 - DETENT_DEADZONE) {
          nearest.value = cand;
          runOnJS(onDetent)(Math.max(0, Math.min(cand, STACK_ARTS.length - 1)));
        }
      },
    });

    // Встаём на текущую картинку, как только канал измерен (программный скролл не тикает).
    const onChannelLayout = (w: number) => {
      setChannelW(w);
      if (initialIdx.current > 0) {
        suppressUntil.current = Date.now() + 400;
        scrollRef.current?.scrollTo({ x: initialIdx.current * STEP, animated: false });
      }
    };

    const assistScroll = (index: number) => {
      if (screenReader.current) {
        // Крутить барабан вслепую бессмысленно — тап выбирает сразу (путь из SlotReel).
        const next = STACK_ARTS[index];
        if (next != null) setPicked(next.id);
      }
      scrollRef.current?.scrollTo({ x: index * STEP, animated: true });
    };

    const done = useCallback(() => {
      if (drawer != null) onSave(drawer.key, picked);
      sheet.current?.dismiss();
    }, [drawer, picked, onSave]);

    const sidePad = Math.max(0, (channelW - SWATCH_W) / 2);
    // Через `artOf`, а не через `find(...) ?? ''`: превью рисует неизвестный id дефолтом, и
    // подпись обязана говорить то же самое. Точный поиск оставлял её ПУСТОЙ ровно тогда, когда
    // набор картинок сменился — то есть в единственном случае, где она и нужна.
    const pickedName = artOf(picked).name;

    return (
      <BottomSheetModal
        ref={sheet}
        enableDynamicSizing
        enablePanDownToClose
        // Android: шторка перехватывала горизонтальный жест рулетки — её собственный pan
        // выигрывал у ScrollView'а внутри (owner 2026-08-16). Отключаем панорамирование ПО
        // КОНТЕНТУ: тянуть шторку вниз можно за ручку, закрывать — тапом по подложке, а
        // барабан внутри получает жесты целиком.
        enableContentPanningGesture={false}
        backdropComponent={renderBackdrop}
        handleIndicatorStyle={styles.indicator}
        backgroundStyle={styles.bg}
      >
        <BottomSheetView style={styles.content}>
          {/* owner 2026-08-16: под заголовком ничего не остаётся — превью и так показывает,
              какую именно полку меняем. */}
          <Text style={styles.title}>Картинка</Text>

          {drawer != null ? (
            <View style={styles.previewWrap}>
              <WardrobeDrawerTile
                label={drawer.label}
                count={drawer.count}
                colorway={picked}
                onPress={() => undefined}
              />
            </View>
          ) : null}

          <View style={styles.channel} onLayout={(e) => onChannelLayout(e.nativeEvent.layout.width)}>
            <Animated.ScrollView
              ref={scrollRef}
              horizontal
              showsHorizontalScrollIndicator={false}
              snapToInterval={STEP}
              decelerationRate="fast"
              onScroll={onScroll}
              scrollEventThrottle={16}
              contentContainerStyle={[styles.reel, { paddingHorizontal: sidePad }]}
            >
              {STACK_ARTS.map((art, i) => (
                <Swatch
                  key={art.id}
                  index={i}
                  source={art.source}
                  name={art.name}
                  selected={art.id === picked}
                  scrollX={scrollX}
                  reduceMotion={reduce}
                  onPress={assistScroll}
                />
              ))}
            </Animated.ScrollView>
          </View>
          <Text style={styles.pickedName}>{pickedName}</Text>

          <View style={styles.action}>
            <Button label="Готово" onPress={done} />
          </View>
        </BottomSheetView>
      </BottomSheetModal>
    );
  },
);

interface SwatchProps {
  index: number;
  source: ImageSourcePropType;
  name: string;
  selected: boolean;
  scrollX: SharedValue<number>;
  reduceMotion: boolean;
  onPress: (index: number) => void;
}

/** Образец — сама иллюстрация в миниатюре. Абстрактный чип (кружок, полосы светлот) врал бы:
 *  выбирают КАРТИНКУ, и по трём полоскам не угадать, стопка это свитеров или джинсы. */
function Swatch({ index, source, name, selected, scrollX, reduceMotion, onPress }: SwatchProps) {
  const drum = useAnimatedStyle(() => {
    const d = Math.min(Math.abs(scrollX.value / STEP - index), 1);
    const borderColor = interpolateColor(d, [0, 0.5], [color.accentDeep, 'rgba(168,66,95,0)']);
    if (reduceMotion) return { borderColor, opacity: 1, transform: [] };
    return {
      borderColor,
      opacity: interpolate(d, [0, 1], [1, 0.78], Extrapolation.CLAMP),
      transform: [
        { scale: interpolate(d, [0, 1], [1.06, 0.92], Extrapolation.CLAMP) },
        { translateY: interpolate(d, [0, 1], [-2, 0], Extrapolation.CLAMP) },
      ],
    };
  });
  return (
    <Animated.View style={[styles.swatch, drum]}>
      <Pressable
        onPress={() => onPress(index)}
        style={styles.swatchPress}
        accessibilityRole="button"
        accessibilityState={{ selected }}
        accessibilityLabel={`Картинка «${name}»`}
      >
        <Image source={source} style={styles.swatchArt} contentFit="contain" transition={0} />
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingBottom: 28 },
  title: {
    fontFamily: font.display,
    fontSize: 20,
    letterSpacing: -0.5,
    color: color.ink,
    paddingHorizontal: space.gutter,
  },
  previewWrap: { width: 140, alignSelf: 'center', marginTop: 12, marginBottom: 20 },
  channel: {
    height: CHANNEL_H,
    borderRadius: radius.md,
    backgroundColor: color.surfaceSunk,
    marginHorizontal: space.gutter,
    justifyContent: 'center',
  },
  reel: { alignItems: 'center', gap: GAP },
  swatch: {
    width: SWATCH_W,
    height: SWATCH_H,
    borderRadius: 14,
    borderWidth: 2,
    overflow: 'hidden',
    backgroundColor: color.surface,
  },
  swatchPress: { flex: 1, padding: 5 },
  swatchArt: { flex: 1 },
  pickedName: {
    fontFamily: font.semibold,
    fontSize: 15,
    color: color.ink,
    textAlign: 'center',
    marginTop: 10,
  },
  action: { paddingHorizontal: space.gutter, marginTop: 18 },
});
