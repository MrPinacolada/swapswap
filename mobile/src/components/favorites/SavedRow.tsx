import { memo, useCallback, useEffect, useRef } from 'react';
import { StyleSheet, View } from 'react-native';
import Animated, {
  Easing,
  FadeIn,
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

import { dur, easeOut } from '../../theme';
import type { FavoriteItem } from '../../types/favorite';
import { FavoriteFeedCard, SentClaimRow } from './FavoriteFeedCard';

/** Зазор списка между строками. Держать равным `gap` у `styles.list` в FavoritesTray. */
export const LIST_GAP = 12;

/** Положение строки в окне (из `measureInWindow`); хост переводит в координаты контейнера. */
export interface RowFrame {
  x: number;
  y: number;
  w: number;
  h: number;
}

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
/** Появление корешка на месте карточки. У карточек `entering` нет намеренно: оно сработало бы и
 *  на первом рендере, и на каждом монтировании ячейки при прокрутке. */
const ARRIVE = FadeIn.duration(dur.d1).easing(EASING).reduceMotion(ReduceMotion.System);
/** Угасание призрака: чуть дольше переезда соседей, чтобы уходящая вещь растворялась, пока они
 *  подъезжают, а не исчезала раньше них. */
const GHOST_MS = 300;

interface Props {
  item: FavoriteItem;
  /** Заявка отправлена из карточки: на месте карточки корешок, пока не пройдёт срок. */
  claim: { cancelling: boolean } | null;
  onPress: (item: FavoriteItem) => void;
  onRequest: (item: FavoriteItem) => void;
  onRemove: (item: FavoriteItem) => void;
  onCancel: (item: FavoriteItem) => void;
  onExpire: (item: FavoriteItem) => void;
  /** Строка отдаёт хосту функцию своего замера: перед уходом хост ставит на её место призрак. */
  registerMeasure: (itemId: number, measure: (() => Promise<RowFrame | null>) | null) => void;
}

/**
 * Строка сохранённой вещи: карточка, а с отправленной заявкой корешок на её месте (один ключ,
 * ячейка та же). Сама ничего не анимирует: уход строки это призрак поверх списка (`GhostRow`),
 * который гаснет на её месте, пока `itemLayoutAnimation` списка подвозит соседей; корешок
 * проявляется `entering`.
 *
 * Почему так (owner 2026-09-16, четыре захода): высота руками это полный layout FlatList на
 * каждый кадр, на Android рывки; RN `LayoutAnimation` на новой архитектуре молчит, потому что
 * reanimated подменяет её драйвер; `exiting` держит снимок с тенью (серый след) и ячейку с
 * зазором до конца анимации (сосед доезжал вторым прыжком); два такта «сначала гаснет, потом
 * уходит» оставляли пустое место на время переезда. Призрак вне потока списка снимает всё это:
 * данные меняются сразу, соседи и призрак едут одновременно.
 */
function SavedRowBase({
  item,
  claim,
  onPress,
  onRequest,
  onRemove,
  onCancel,
  onExpire,
  registerMeasure,
}: Props) {
  const rootRef = useRef<View>(null);
  const measure = useCallback(
    () =>
      new Promise<RowFrame | null>((resolve) => {
        const node = rootRef.current;
        if (!node) {
          resolve(null);
          return;
        }
        node.measureInWindow((x, y, w, h) => resolve(w > 0 && h > 0 ? { x, y, w, h } : null));
      }),
    [],
  );
  useEffect(() => {
    registerMeasure(item.item_id, measure);
    return () => registerMeasure(item.item_id, null);
  }, [item.item_id, measure, registerMeasure]);

  return (
    <View ref={rootRef} collapsable={false}>
      {claim ? (
        <Animated.View key="sent" entering={ARRIVE}>
          <SentClaimRow
            item={item}
            cancelling={claim.cancelling}
            onCancel={onCancel}
            onExpire={onExpire}
          />
        </Animated.View>
      ) : (
        <FavoriteFeedCard item={item} onPress={onPress} onRequest={onRequest} onRemove={onRemove} />
      )}
    </View>
  );
}

/** Мемо: список перерисовывается на каждую заявку и уход, а меняется одна строка. */
export const SavedRow = memo(SavedRowBase);

interface GhostProps {
  item: FavoriteItem;
  /** Что гаснет: корешок (по сроку) или карточка. */
  claim: { cancelling: boolean } | null;
  /** Место строки в координатах контейнера списка. */
  frame: RowFrame;
  onDone: () => void;
}

/**
 * Призрак уходящей строки: та же разметка абсолютом на месте строки, гаснет с лёгкой усадкой в
 * UI-потоке и размонтируется. Растеризуется на время жизни (`shouldRasterizeIOS`,
 * `renderToHardwareTextureAndroid`), чтобы тень карточки гасла одним слоем с фото, без серого
 * следа. Тапы не ловит; корешок внутри заморожен (без таймера и без «Отменить»).
 */
export function GhostRow({ item, claim, frame, onDone }: GhostProps) {
  const reduceMotion = useReducedMotion();
  const alpha = useSharedValue(1);
  const doneRef = useRef(onDone);
  useEffect(() => {
    doneRef.current = onDone;
  }, [onDone]);

  useEffect(() => {
    const done = () => doneRef.current();
    if (reduceMotion) {
      done();
      return;
    }
    alpha.value = withTiming(0, { duration: GHOST_MS, easing: EASING }, (finished) => {
      if (finished) runOnJS(done)();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- один раз на монтирование призрака
  }, []);

  const style = useAnimatedStyle(() => ({
    opacity: alpha.value,
    transform: [{ scale: 0.96 + 0.04 * alpha.value }],
  }));

  return (
    <Animated.View
      style={[
        styles.ghost,
        { left: frame.x, top: frame.y, width: frame.w, height: frame.h },
        style,
      ]}
      pointerEvents="none"
      shouldRasterizeIOS
      renderToHardwareTextureAndroid
    >
      {claim ? (
        <SentClaimRow
          item={item}
          cancelling={claim.cancelling}
          frozen
          onCancel={noop}
          onExpire={noop}
        />
      ) : (
        <FavoriteFeedCard item={item} onPress={noop} onRequest={noop} onRemove={noop} />
      )}
    </Animated.View>
  );
}

const noop = () => undefined;

const styles = StyleSheet.create({
  ghost: { position: 'absolute', zIndex: 10 },
});
