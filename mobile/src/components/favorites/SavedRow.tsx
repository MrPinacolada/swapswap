import { memo } from 'react';
import Animated, { Easing, FadeIn, FadeOut, ReduceMotion } from 'react-native-reanimated';

import { dur, easeOut } from '../../theme';
import type { FavoriteItem } from '../../types/favorite';
import { FavoriteFeedCard, SentClaimRow } from './FavoriteFeedCard';

/** Зазор списка между строками. Держать равным `gap` у `styles.list` в FavoritesTray. */
export const LIST_GAP = 12;

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
/** Уход содержимого (карточка под корешком, корешок по сроку, строка по мусорке). */
const LEAVE = FadeOut.duration(dur.d1).easing(EASING).reduceMotion(ReduceMotion.System);
/** Появление корешка на месте карточки. У карточек `entering` нет намеренно: оно сработало бы и на
 *  первом рендере, и на каждом монтировании ячейки при прокрутке. */
const ARRIVE = FadeIn.duration(dur.d1).easing(EASING).reduceMotion(ReduceMotion.System);

interface Props {
  item: FavoriteItem;
  /** Заявка отправлена из карточки: на месте карточки корешок, пока не пройдёт срок. */
  claim: { cancelling: boolean } | null;
  onPress: (item: FavoriteItem) => void;
  onRequest: (item: FavoriteItem) => void;
  onRemove: (item: FavoriteItem) => void;
  onCancel: (item: FavoriteItem) => void;
  onExpire: (item: FavoriteItem) => void;
}

/**
 * Строка сохранённой вещи: карточка, а с отправленной заявкой корешок на её месте. Один ключ на
 * оба состояния (ячейка та же), поэтому смена содержимого это смена детей ячейки: уходящее гаснет
 * `exiting`, корешок проявляется `entering`, а высоту ячейки и переезд соседей ведёт
 * `itemLayoutAnimation` списка (FavoritesTray). Уход строки по мусорке и по сроку корешка тем же
 * `exiting` на корне: reanimated держит снимок уходящего поддерева, пока соседи подъезжают.
 *
 * Всё это в UI-потоке reanimated. Первый OTA D-147 вёл `height` строки руками (owner 2026-09-16:
 * «нормальная анимация изменения списка, а не моргание»): на Android каждый кадр это полный
 * layout FlatList, удаление шло рывками. RN `LayoutAnimation` не вариант: на новой архитектуре
 * reanimated подменяет её драйвер, и `configureNext` молча ничего не делает.
 *
 * `exiting` срабатывает и на виртуализационных размонтированиях FlatList, но те происходят за
 * экраном (снимок невидим), а сам экран живёт в табах и не размонтируется при переключении.
 */
function SavedRowBase({ item, claim, onPress, onRequest, onRemove, onCancel, onExpire }: Props) {
  return (
    <Animated.View exiting={LEAVE}>
      {claim ? (
        <Animated.View key="sent" entering={ARRIVE} exiting={LEAVE}>
          <SentClaimRow
            item={item}
            cancelling={claim.cancelling}
            onCancel={onCancel}
            onExpire={onExpire}
          />
        </Animated.View>
      ) : (
        <Animated.View key="card" exiting={LEAVE}>
          <FavoriteFeedCard item={item} onPress={onPress} onRequest={onRequest} onRemove={onRemove} />
        </Animated.View>
      )}
    </Animated.View>
  );
}

/** Мемо: список перерисовывается на каждую заявку и уход, а меняется одна строка. */
export const SavedRow = memo(SavedRowBase);
