import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { requestItem } from '../../api/deals';
import { pointsLabel } from '../../lib/format';
import { conditionLabel, distanceLabel } from '../../lib/itemText';
import type { RootStackParamList } from '../../navigation/types';
import { usePoints } from '../../store/points';
import { confirmDialog } from '../../store/dialog';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { FeedItem } from '../../types/item';
import { SegmentBar } from '../feed/SegmentBar';
import { Button } from '../ui/Button';
import { Img, prefetchImages } from '../ui/Img';

export interface ItemPreviewHandle {
  open: (item: FeedItem) => void;
}

/** #41 / B-62: tap a card in someone's public profile → this sheet shows the item's photos in a
 * Tinder-style tap-nav slider (left=prev, right=next, segment bar — same as the swipe card, no
 * horizontal pager so it doesn't fight the sheet drag) + facts + a «Хочу забрать» action. */
export const ItemPreviewSheet = forwardRef<ItemPreviewHandle>(function ItemPreviewSheet(_props, ref) {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const { width } = useWindowDimensions();
  const sheet = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);
  const [item, setItem] = useState<FeedItem | null>(null);
  const [idx, setIdx] = useState(0);

  useImperativeHandle(
    ref,
    () => ({
      open: (next) => {
        setItem(next);
        setIdx(0);
        prefetchImages(next.photos); // warm all photos so tap-nav is instant
        sheet.current?.present();
      },
    }),
    [],
  );

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );
  const dismiss = useCallback(() => sheet.current?.dismiss(), []);

  const photos = item?.photos ?? [];
  const step = useCallback(
    (d: number) => setIdx((i) => Math.min(Math.max(i + d, 0), Math.max(photos.length - 1, 0))),
    [photos.length],
  );

  const onClaim = useCallback(async () => {
    if (item == null) return;
    try {
      await requestItem(item.id);
      dismiss();
      showToast('Заявка отправлена — ждём ответа.');
      void usePoints.getState().refresh(); // D-97: заявка заняла баллы → пилюля committed
    } catch (e) {
      if (e instanceof ApiClientError && e.code === 'profile_name_required') {
        // Owner 2026-07-24: «Хочу забрать» без имени — объясняем и ведём в профиль.
        dismiss();
        void confirmDialog({
          title: 'Как тебя зовут?',
          body: e.message,
          confirmLabel: 'В профиль',
          danger: false,
        }).then((go) => {
          if (go) nav.navigate('Tabs', { screen: 'Profile' });
        });
        return;
      }
      showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
    }
  }, [item, dismiss, showToast, nav]);

  const heroH = Math.round((width - space.gutter * 2) * 1.05);
  const shownIdx = Math.min(idx, Math.max(photos.length - 1, 0));

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={['88%']}
      // gorhom v5: dynamic sizing по умолчанию добавляет snap по высоте контента → шторка
      // «уезжает в потолок» вместо скролла (тот же баг, что в FavoriteDetailSheet, 2026-07-17).
      enableDynamicSizing={false}
      enablePanDownToClose
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetScrollView
        contentContainerStyle={[
          styles.content,
          { paddingBottom: Math.max(insets.bottom, space.md) + space.xl },
        ]}
        showsVerticalScrollIndicator={false}
      >
        {item == null ? null : (
          <>
            <View style={[styles.hero, { height: heroH }]}>
              {photos[shownIdx] ? (
                <Img uri={photos[shownIdx]!} style={styles.photo} recyclingKey={`${item.id}-${shownIdx}`} />
              ) : (
                <View style={[styles.photo, styles.photoEmpty]} />
              )}
              {photos.length > 1 ? (
                <View style={styles.zones} pointerEvents="box-none">
                  <Pressable
                    style={styles.zone}
                    onPress={() => step(-1)}
                    accessibilityRole="button"
                    accessibilityLabel="Предыдущее фото"
                  />
                  <Pressable
                    style={styles.zone}
                    onPress={() => step(1)}
                    accessibilityRole="button"
                    accessibilityLabel="Следующее фото"
                  />
                </View>
              ) : null}
              <SegmentBar count={photos.length} index={shownIdx} />
            </View>

            <View style={styles.headRow}>
              <Text style={styles.title} numberOfLines={2}>
                {item.title}
              </Text>
              <View style={styles.pricePill}>
                <Text style={styles.priceText}>{pointsLabel(item.price_points)}</Text>
              </View>
            </View>

            <View style={styles.chips}>
              {item.condition ? (
                <View style={styles.chip}>
                  <Text style={styles.chipText}>{conditionLabel[item.condition]}</Text>
                </View>
              ) : null}
              {/* B-45: distance chip only for a neighbouring area — «твой город» (own) is redundant. */}
              {item.distance_bucket === 'neighbor' ? (
                <View style={styles.chip}>
                  <Text style={styles.chipText}>{distanceLabel[item.distance_bucket]}</Text>
                </View>
              ) : null}
              <View style={styles.chip}>
                <Text style={styles.chipText}>{item.category_name}</Text>
              </View>
            </View>

            <View style={styles.actions}>
              <Button label="Хочу забрать" onPress={() => void onClaim()} />
              <Button label="Закрыть" variant="ghost" onPress={dismiss} />
            </View>
          </>
        )}
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 18 },
  hero: { borderRadius: radius.lg, overflow: 'hidden', backgroundColor: color.surfaceSunk },
  photo: { flex: 1 },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  zones: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, flexDirection: 'row' },
  zone: { flex: 1 },
  headRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
  title: { flex: 1, fontFamily: font.display, fontSize: 22, letterSpacing: -0.5, color: color.ink },
  pricePill: {
    backgroundColor: color.primaryDeep,
    borderRadius: radius.pill,
    paddingVertical: 7,
    paddingHorizontal: 14,
  },
  priceText: { color: color.onAccent, fontFamily: font.bold, fontSize: 14 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: { backgroundColor: color.surfaceSunk, borderRadius: radius.pill, paddingVertical: 6, paddingHorizontal: 12 },
  chipText: { color: color.muted, fontFamily: font.medium, fontSize: 13 },
  actions: { gap: 10, marginTop: 2 },
});
