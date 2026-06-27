import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useCallback, useEffect, useRef, useState } from 'react';

import { getFeed } from '../../api/items';
import { swipeLeft, swipeRight } from '../../api/swipes';
import { FeedSkeleton } from '../../components/feed/FeedSkeleton';
import { GeoPicker } from '../../components/feed/GeoPicker';
import { SwipeDeck } from '../../components/feed/SwipeDeck';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import type { FeedItem } from '../../types/item';

export function FeedScreen() {
  const [items, setItems] = useState<FeedItem[] | null>(null);
  const district = useProfile((s) => s.district);
  const profileLoaded = useProfile((s) => s.loaded);
  const refreshProfile = useProfile((s) => s.refresh);
  const setDistrict = useProfile((s) => s.setDistrict);
  const showToast = useToast((s) => s.show);
  const geoRef = useRef<BottomSheetModal>(null);
  // Cursor-paginated feed: the deck holds only what's loaded, fetched in pages of 20 as the
  // user nears the end. Right-swipe = favorite (zero-cost, D-18) — no balance gate.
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
  }, []);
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
      // take = «в избранное» (favorite); skip = «мимо». Both are fire-and-forget + idempotent.
      const call = dir === 'take' ? swipeRight(item.id) : swipeLeft(item.id);
      call.catch(() => showToast('Нет связи. Попробуй ещё раз.'));
    },
    [showToast],
  );

  return (
    <Screen title="Рядом">
      {items === null ? (
        <FeedSkeleton />
      ) : profileLoaded && district === null ? (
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
        <SwipeDeck items={items} onSwipe={onSwipe} onNeedMore={loadMore} />
      )}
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
