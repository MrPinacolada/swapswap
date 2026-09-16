/* eslint-disable react-hooks/immutability -- shared values высоты и прозрачности пишутся из
   эффектов по замыслу (Reanimated); правило React Compiler этого не моделирует (как в
   FloatingTabBar). */
import { memo, useEffect, useRef, useState } from 'react';
import { StyleSheet } from 'react-native';
import type { LayoutChangeEvent } from 'react-native';
import Animated, {
  Easing,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

import { dur, easeOut } from '../../theme';
import type { FavoriteItem } from '../../types/favorite';
import { FavoriteFeedCard, SENT_ROW_H, SentClaimRow } from './FavoriteFeedCard';

/** Зазор списка между строками: уходящая строка съедает и его, иначе после удаления соседи
 *  прыгают на эти 12 pt. Держать равным `gap` у `styles.list` в FavoritesTray. */
export const LIST_GAP = 12;

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
/** Сжатие и переезд соседей. */
const MOVE_MS = 260;
/** Угасание прежнего содержимого. */
const FADE_MS = dur.d1;

type Mode = 'card' | 'sent';

interface Props {
  item: FavoriteItem;
  /** Заявка отправлена из карточки: на месте карточки корешок, пока не пройдёт срок. */
  claim: { cancelling: boolean } | null;
  /** Строка уходит: сжимается с угасанием, соседи подтягиваются, потом хост убирает её из данных
   *  (`onLeft`). Ставит хост: по мусорке и по сроку корешка. */
  leaving: boolean;
  onPress: (item: FavoriteItem) => void;
  onRequest: (item: FavoriteItem) => void;
  onRemove: (item: FavoriteItem) => void;
  onCancel: (item: FavoriteItem) => void;
  onExpire: (item: FavoriteItem) => void;
  /** Анимация ухода закончилась: теперь строку можно убрать из данных без прыжка. */
  onLeft: (item: FavoriteItem) => void;
}

/**
 * Обёртка строки сохранённой вещи, которая ведёт все её переходы (owner 2026-09-16: «на «Хочу
 * забрать» и на удаление нормальная анимация изменения списка, а не моргание»):
 *
 * - карточка → корешок: высота едет от карточки к корешку (соседи подтягиваются каждым кадром,
 *   потому что едет настоящая `height`, а не трансформ), поверх нового содержимого гаснет
 *   призрак прежнего;
 * - корешок → карточка (отмена): то же в обратную сторону, без призрака (призрак корешка завёл
 *   бы второй таймер, а отмена и так редкий путь);
 * - уход (мусорка, срок корешка): высота к нулю вместе с зазором списка, прозрачность к нулю,
 *   в конце `onLeft`, и только тогда хост убирает строку из данных.
 *
 * Высота задаётся явно только с первого перехода: до него строка авто-высоты, а после остаётся
 * фиксированной (карточка 4:3 от ширины, корешок `SENT_ROW_H`), потому что снять ключ `height`
 * с анимированного стиля reanimated не даёт. Приложение портретное, ширина не меняется.
 *
 * Без `exiting`/`itemLayoutAnimation` reanimated осознанно: `exiting` срабатывает и на
 * виртуализационных размонтированиях FlatList, и при уходе с экрана (снимки «дотаивали» в
 * комоде, см. WardrobeAnimatedGrid), а явная высота даёт соседям честную раскладку.
 */
function SavedRowBase({
  item,
  claim,
  leaving,
  onPress,
  onRequest,
  onRemove,
  onCancel,
  onExpire,
  onLeft,
}: Props) {
  const reduceMotion = useReducedMotion();
  const mode: Mode = claim ? 'sent' : 'card';
  // −1 = авто-высота (до первого перехода).
  const h = useSharedValue(-1);
  const alpha = useSharedValue(1);
  const gapEat = useSharedValue(0);
  const ghostFade = useSharedValue(0);
  const measured = useRef({ w: 0, h: 0 });
  const leftRef = useRef(onLeft);
  useEffect(() => {
    leftRef.current = onLeft;
  }, [onLeft]);

  // Переход содержимого выводится из смены пропа прямо в рендере (паттерн «состояние от пропа»,
  // а не setState в эффекте): пока `transition` не null, обёртка клипует и, если уходит карточка,
  // держит её призрак поверх корешка.
  const [seenMode, setSeenMode] = useState<Mode>(mode);
  const [transition, setTransition] = useState<{ from: Mode; to: Mode } | null>(null);
  if (seenMode !== mode) {
    setSeenMode(mode);
    setTransition({ from: seenMode, to: mode });
  }
  const ghost = transition?.from === 'card' && transition.to === 'sent' && !reduceMotion;
  const clipping = transition != null || leaving;

  const onLayout = (e: LayoutChangeEvent) => {
    // Пока высота едет явно, замер это промежуточный кадр, его не запоминаем.
    if (h.value >= 0) return;
    measured.current = { w: e.nativeEvent.layout.width, h: e.nativeEvent.layout.height };
  };

  const cardHeight = () => Math.round(measured.current.w * 0.75);
  const currentHeight = () =>
    h.value >= 0 ? h.value : measured.current.h || (mode === 'sent' ? SENT_ROW_H : cardHeight());

  // Смена содержимого: карточка ↔ корешок.
  useEffect(() => {
    if (!transition) return;
    const target = transition.to === 'sent' ? SENT_ROW_H : cardHeight();
    if (reduceMotion || measured.current.w === 0) {
      h.value = target;
      setTransition(null);
      return;
    }
    h.value = currentHeight();
    if (transition.from === 'card') {
      ghostFade.value = 1;
      ghostFade.value = withTiming(0, { duration: FADE_MS, easing: EASING });
    }
    h.value = withTiming(target, { duration: MOVE_MS, easing: EASING }, (finished) => {
      if (finished) runOnJS(setTransition)(null);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- переход запускается сменой transition
  }, [transition]);

  // Уход строки.
  useEffect(() => {
    if (!leaving) return;
    const left = () => leftRef.current(item);
    if (reduceMotion) {
      left();
      return;
    }
    h.value = currentHeight();
    alpha.value = withTiming(0, { duration: FADE_MS, easing: EASING });
    gapEat.value = withTiming(1, { duration: MOVE_MS, easing: EASING });
    h.value = withTiming(0, { duration: MOVE_MS, easing: EASING }, (finished) => {
      if (finished) runOnJS(left)();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- уход запускается флагом leaving
  }, [leaving]);

  const wrapStyle = useAnimatedStyle(() =>
    h.value < 0
      ? { opacity: alpha.value, marginBottom: -LIST_GAP * gapEat.value }
      : { height: h.value, opacity: alpha.value, marginBottom: -LIST_GAP * gapEat.value },
  );
  const ghostStyle = useAnimatedStyle(() => ({ opacity: ghostFade.value }));

  return (
    <Animated.View
      // Клип только пока едет высота: постоянный `overflow: hidden` срезал бы тень карточки.
      style={[wrapStyle, clipping && styles.clip]}
      onLayout={onLayout}
      pointerEvents={leaving ? 'none' : 'auto'}
    >
      {mode === 'sent' ? (
        <SentClaimRow
          item={item}
          cancelling={claim?.cancelling ?? false}
          onCancel={onCancel}
          onExpire={onExpire}
        />
      ) : (
        <FavoriteFeedCard item={item} onPress={onPress} onRequest={onRequest} onRemove={onRemove} />
      )}
      {ghost ? (
        <Animated.View style={[styles.ghost, ghostStyle]} pointerEvents="none">
          <FavoriteFeedCard item={item} onPress={onPress} onRequest={onRequest} onRemove={onRemove} />
        </Animated.View>
      ) : null}
    </Animated.View>
  );
}

/** Мемо: список перерисовывается на каждую заявку и уход, а меняется одна строка. */
export const SavedRow = memo(SavedRowBase);

const styles = StyleSheet.create({
  clip: { overflow: 'hidden' },
  ghost: { position: 'absolute', top: 0, left: 0, right: 0 },
});
