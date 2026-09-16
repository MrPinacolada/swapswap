import { Ionicons } from '@expo/vector-icons';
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

import { getItem } from '../../api/items';
import { pointsLabel } from '../../lib/format';
import { MAPS_ENABLED } from '../../lib/maps';
import { conditionLabel } from '../../lib/itemText';
import { photoRecyclingKey } from '../../lib/photoPager';
import type { RootStackParamList } from '../../navigation/types';
import { useProfile } from '../../store/profile';
import { color, font, radius, space } from '../../theme';
import type { Deal } from '../../types/deal';
import type { Item } from '../../types/item';
import { PhotoDashes } from '../feed/PhotoDashes';
import { ItemDefects } from '../items/ItemDefects';
import { Button } from '../ui/Button';
import { Img, prefetchImages } from '../ui/Img';

// B-55: lazy — PickupZoneMap статически тянет react-native-yamap-plus, чей barrel роняет Expo Go
// на импорте. Требуем только когда карты включены (dev-client + ключ); в Expo Go — null.
const PickupZoneMap: typeof import('../favorites/PickupZoneMap').PickupZoneMap | null = MAPS_ENABLED
  ? // eslint-disable-next-line @typescript-eslint/no-require-imports
    require('../favorites/PickupZoneMap').PickupZoneMap
  : null;

export interface DealItemHandle {
  open: (deal: Deal) => void;
}

/**
 * #3 (owner 2026-07-25): tapping the PHOTO in a «Сделки» row opens this sheet — the item, как в
 * избранном (photo slider + facts) + a tap-through to the OTHER participant's public profile.
 * Tapping the rest of the row still opens the chat / accept-card (handled in DealRow).
 *
 * The row carries only one photo, so we fetch the full item for the whole set — falling back to the
 * row's single thumb if that fetch is unavailable (e.g. a non-owner item), so the sheet always works.
 */
export const DealItemSheet = forwardRef<DealItemHandle>(function DealItemSheet(_props, ref) {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const { width } = useWindowDimensions();
  const sheet = useRef<BottomSheetModal>(null);
  const userId = useProfile((s) => s.userId);
  const [deal, setDeal] = useState<Deal | null>(null);
  const [item, setItem] = useState<Item | null>(null);
  const [idx, setIdx] = useState(0);

  useImperativeHandle(
    ref,
    () => ({
      open: (next) => {
        setDeal(next);
        setItem(null);
        setIdx(0);
        sheet.current?.present();
        getItem(next.item_id)
          .then((it) => {
            setItem(it);
            prefetchImages(it.photos);
          })
          .catch(() => setItem(null)); // fall back to the single row photo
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

  const photos =
    item?.photos.length ? item.photos : deal?.item_photo_url ? [deal.item_photo_url] : [];
  const step = useCallback(
    (d: number) => setIdx((i) => Math.min(Math.max(i + d, 0), Math.max(photos.length - 1, 0))),
    [photos.length],
  );

  // The OTHER participant — giver if I'm the receiver, receiver if I'm the giver.
  const counterpartyId =
    deal != null && userId != null
      ? deal.giver_id === userId
        ? deal.receiver_id
        : deal.giver_id
      : null;

  const openProfile = useCallback(() => {
    if (counterpartyId == null) return;
    dismiss();
    nav.navigate('PublicProfile', { userId: counterpartyId });
  }, [counterpartyId, dismiss, nav]);

  const heroH = Math.round((width - space.gutter * 2) * 1.05);
  const shownIdx = Math.min(idx, Math.max(photos.length - 1, 0));
  const title = item?.title ?? deal?.item_title ?? 'Вещь';

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={['88%']}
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
        {deal == null ? null : (
          <>
            <View style={[styles.hero, { height: heroH }]}>
              {photos[shownIdx] ? (
                <Img
                  uri={photos[shownIdx]!}
                  style={styles.photo}
                  // B-82: ключ вещи, БЕЗ номера кадра — иначе expo-image стирает вьюху на
                  // каждом тапе и кадр моргает через фон (см. lib/photoPager).
                  recyclingKey={photoRecyclingKey(deal.item_id)}
                />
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
              <PhotoDashes count={photos.length} index={shownIdx} />
            </View>

            <View style={styles.headRow}>
              <Text style={styles.title} numberOfLines={2}>
                {title}
              </Text>
              {item?.price_points != null ? (
                <View style={styles.pricePill}>
                  <Text style={styles.priceText}>{pointsLabel(item.price_points)}</Text>
                </View>
              ) : null}
            </View>

            {/* Район рядом с состоянием: в СДЕЛКЕ вопрос «где вещь» — рабочий, по нему
                договариваются о встрече, а шторка не показывала о месте ничего (owner
                2026-08-21). `district` приходит с getItem и до сих пор не показывался нигде. */}
            {item?.condition || item?.district ? (
              <View style={styles.chips}>
                {item?.condition ? (
                  <View style={styles.chip}>
                    <Text style={styles.chipText}>{conditionLabel[item.condition]}</Text>
                  </View>
                ) : null}
                {item?.district ? (
                  <View style={styles.chip}>
                    <Ionicons name="location-outline" size={13} color={color.muted} />
                    <Text style={styles.chipText}>{item.district}</Text>
                  </View>
                ) : null}
              </View>
            ) : null}

            {/* B-84: изъяны вещи. Поля приезжают с `getItem` (ItemRead) и до сих пор не рисовались
                нигде, кроме ленты. В сделке это уже не помощь в выборе, а общая память двоих: на
                встрече «а мне не сказали про пятно» решается не спором, а тем, что оба видят одну и
                ту же строку. Блок и правило — общие (../items/ItemDefects). */}
            <ItemDefects flags={item?.defect_flags} note={item?.condition_note} />

            {/* B-55/D-43: зона «примерно здесь» — тот же компонент и те же условия, что в шторке
                избранного. Центр круга сдвинут сервером, точный адрес не отдаётся никогда, в том
                числе внутри сделки: место встречи участники согласуют в чате. */}
            {PickupZoneMap &&
            item?.has_precise_location &&
            item.approx_lat != null &&
            item.approx_lon != null ? (
              <PickupZoneMap
                approxLat={item.approx_lat}
                approxLon={item.approx_lon}
                radiusM={item.approx_radius_m ?? 400}
              />
            ) : null}

            {counterpartyId != null ? (
              <Pressable
                style={styles.ownerRow}
                onPress={openProfile}
                accessibilityRole="button"
                accessibilityLabel="Профиль участника"
              >
                <View style={styles.ownerIcon}>
                  <Ionicons name="person-outline" size={20} color={color.primaryDeep} />
                </View>
                <View style={styles.ownerText}>
                  <Text style={styles.ownerTitle}>Профиль участника</Text>
                  <Text style={styles.ownerSub}>Рейтинг, отзывы, что ещё отдаёт</Text>
                </View>
                <Ionicons name="chevron-forward" size={20} color={color.muted} />
              </Pressable>
            ) : null}

            <Button label="Закрыть" variant="ghost" onPress={dismiss} />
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
  chip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingVertical: 6,
    paddingHorizontal: 12,
  },
  chipText: { color: color.muted, fontFamily: font.medium, fontSize: 13 },
  // Profile tap-through — a neutral row (contact-utility idiom, like the wardrobe row).
  ownerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.lg,
    padding: 14,
  },
  ownerIcon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surface,
  },
  ownerText: { flex: 1, gap: 2 },
  ownerTitle: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  ownerSub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
});
