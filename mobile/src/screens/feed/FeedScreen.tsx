import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useNavigation } from '@react-navigation/native';
import type { NavigationProp } from '@react-navigation/native';
import { useCallback, useEffect, useRef, useState } from 'react';

import { getFeed } from '../../api/items';
import { swipeLeft, swipeRight } from '../../api/swipes';
import { FeedSkeleton } from '../../components/feed/FeedSkeleton';
import { GeoPicker } from '../../components/feed/GeoPicker';
import { InsufficientSheet } from '../../components/feed/InsufficientSheet';
import { SwipeDeck } from '../../components/feed/SwipeDeck';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import type { TabParamList } from '../../navigation/types';
import { usePoints } from '../../store/points';
import { useProfile } from '../../store/profile';
import type { FeedItem } from '../../types/item';

export function FeedScreen() {
  const nav = useNavigation<NavigationProp<TabParamList>>();
  const [items, setItems] = useState<FeedItem[] | null>(null);
  const available = usePoints((s) => s.available);
  const held = usePoints((s) => s.held);
  const setBalance = usePoints((s) => s.setBalance);
  const refreshBalance = usePoints((s) => s.refresh);
  const district = useProfile((s) => s.district);
  const profileLoaded = useProfile((s) => s.loaded);
  const refreshProfile = useProfile((s) => s.refresh);
  const setDistrict = useProfile((s) => s.setDistrict);
  const [shortfall, setShortfall] = useState<FeedItem | null>(null);
  const geoRef = useRef<BottomSheetModal>(null);
  const insufficientRef = useRef<BottomSheetModal>(null);
  // Cursor-paginated feed: the deck holds only what's loaded, fetched in pages of 20 as the
  // user nears the end. The backend caps each page at 50 and pages by `id < cursor`, so the
  // feed scales to thousands of items without ever shipping them all at once.
  const cursor = useRef<number | undefined>(undefined);
  const loadingMore = useRef(false);
  const exhausted = useRef(false);

  const load = useCallback(() => {
    loadingMore.current = false;
    exhausted.current = false;
    cursor.current = undefined;
    getFeed()
      .then((first) => {
        exhausted.current = first.length === 0;
        cursor.current = first.at(-1)?.id;
        setItems(first);
      })
      .catch(() => setItems([]));
    void refreshBalance();
  }, [refreshBalance]);
  useEffect(load, [load]);
  useEffect(() => void refreshProfile(), [refreshProfile]);

  const loadMore = useCallback(() => {
    if (loadingMore.current || exhausted.current) return;
    loadingMore.current = true;
    getFeed(cursor.current)
      .then((more) => {
        exhausted.current = more.length === 0;
        if (more.length > 0) {
          cursor.current = more.at(-1)?.id;
          setItems((cur) => [...(cur ?? []), ...more]);
        }
      })
      .catch(() => undefined)
      .finally(() => {
        loadingMore.current = false;
      });
  }, []);

  const onSwipe = useCallback(
    (item: FeedItem, dir: 'take' | 'skip') => {
      if (dir === 'take') {
        // Right = «беру»: hold points. The response carries the fresh balance.
        swipeRight(item.id)
          .then((res) => setBalance(res.balance))
          .catch(() => void refreshBalance()); // race (item gone / rate-limit): re-sync header
      } else {
        swipeLeft(item.id).catch(() => undefined);
      }
    },
    [setBalance, refreshBalance],
  );

  const canTake = useCallback(
    (item: FeedItem) => available != null && available >= item.price_points,
    [available],
  );

  return (
    <Screen title="Рядом">
      {items === null ? (
        <FeedSkeleton />
      ) : profileLoaded && district === null ? (
        // Geo denied / not set → offer a manual city pick (D-17, F-07/F-08).
        <EmptyState
          title="Не вижу твой город"
          body="Включи геолокацию или выбери город вручную — покажем вещи рядом."
          cta="Выбрать город"
          onCta={() => geoRef.current?.present()}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title="В твоём городе пока тихо"
          body="Можешь первой добавить вещь — или выбрать другой город."
          cta="Сменить город"
          onCta={() => geoRef.current?.present()}
        />
      ) : (
        // Balance is intentionally NOT shown here (owner decision) — it lives in Profile.
        // We still track it to gate «беру» and feed the insufficient sheet.
        <SwipeDeck
          items={items}
          onSwipe={onSwipe}
          canTake={canTake}
          onInsufficient={(item) => {
            setShortfall(item);
            insufficientRef.current?.present();
          }}
          onNeedMore={loadMore}
        />
      )}
      <InsufficientSheet
        ref={insufficientRef}
        needed={shortfall?.price_points ?? 0}
        available={available ?? 0}
        held={held}
        onGive={() => {
          insufficientRef.current?.dismiss();
          nav.navigate('Upload');
        }}
      />
      <GeoPicker
        ref={geoRef}
        onPicked={(c) => {
          setDistrict(c);
          load(); // refresh the feed for the chosen city
        }}
      />
    </Screen>
  );
}
