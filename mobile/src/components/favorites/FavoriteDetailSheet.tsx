import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import * as ImagePicker from 'expo-image-picker';
import { forwardRef, useCallback, useImperativeHandle, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { grantTryOnConsent, runTryOn } from '../../api/tryon';
import { pointsLabel } from '../../lib/format';
import { conditionLabel, distanceLabel } from '../../lib/itemText';
import { MAPS_ENABLED } from '../../lib/maps';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { FavoriteItem } from '../../types/favorite';
import { SegmentBar } from '../feed/SegmentBar';
import { Button } from '../ui/Button';
import { Img, prefetchImages } from '../ui/Img';

// B-55: lazy — PickupZoneMap statically imports react-native-yamap-plus, whose barrel crashes Expo
// Go on import. Require it only when maps are enabled (dev-client + key); null in Expo Go.
const PickupZoneMap: typeof import('./PickupZoneMap').PickupZoneMap | null = MAPS_ENABLED
  ? // eslint-disable-next-line @typescript-eslint/no-require-imports
    require('./PickupZoneMap').PickupZoneMap
  : null;

export interface FavoriteDetailHandle {
  open: (item: FavoriteItem) => void;
}

interface Props {
  onRequest: (itemId: number) => void;
  onRemove: (itemId: number) => void;
}

/** Try-on stage: idle CTA → (consent step if Цель 5 missing) → busy → done (result + retry). */
type Stage = 'idle' | 'consent' | 'busy' | 'done';

interface Slide {
  uri: string;
  tryon: boolean;
}

/**
 * B-13: the detail shutter for a saved item. Replaces the cramped B-11 row actions (and its
 * un-tappable corner ✕) with a roomy sheet: a photo pager, the item facts, the virtual-try-on
 * entry (the new home for the feature, per the ux/PM gate), and full-width «Хочу забрать» /
 * «Убрать» actions. Try-on captures Цель 5 consent inline on first use (D-37).
 */
export const FavoriteDetailSheet = forwardRef<FavoriteDetailHandle, Props>(
  function FavoriteDetailSheet({ onRequest, onRemove }, ref) {
    const insets = useSafeAreaInsets();
    const { width } = useWindowDimensions();
    const sheet = useRef<BottomSheetModal>(null);
    const tryonConsent = useProfile((s) => s.tryonConsent);
    const applyUser = useProfile((s) => s.applyUser);
    const showToast = useToast((s) => s.show);

    const [item, setItem] = useState<FavoriteItem | null>(null);
    const [stage, setStage] = useState<Stage>('idle');
    const [resultUri, setResultUri] = useState<string | null>(null);
    const [remaining, setRemaining] = useState<number | null>(null);
    const [slideIdx, setSlideIdx] = useState(0);

    useImperativeHandle(
      ref,
      () => ({
        open: (next) => {
          setItem(next);
          setStage('idle');
          setResultUri(null);
          setRemaining(null);
          setSlideIdx(0);
          // B-14: warm all photos so the tap-nav inside the sheet is instant.
          prefetchImages(next.photos);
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

    // The try-on result, when present, leads the pager (labeled «Примерка»), then the item photos.
    const slides: Slide[] = useMemo(() => {
      const photos: Slide[] = (item?.photos ?? []).map((uri) => ({ uri, tryon: false }));
      return resultUri ? [{ uri: resultUri, tryon: true }, ...photos] : photos;
    }, [item, resultUri]);

    const heroH = Math.round((width - space.gutter * 2) * 1.05);
    const stepSlide = useCallback(
      (delta: number) => setSlideIdx((i) => Math.min(Math.max(i + delta, 0), slides.length - 1)),
      [slides.length],
    );

    const runWithPhoto = useCallback(async () => {
      if (item == null) return;
      const res = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.9 });
      if (res.canceled || !res.assets[0]) {
        setStage(resultUri ? 'done' : 'idle');
        return;
      }
      setStage('busy');
      try {
        const out = await runTryOn(item.item_id, {
          uri: res.assets[0].uri,
          name: 'body.jpg',
          type: 'image/jpeg',
        });
        setResultUri(out.result_url);
        setRemaining(out.remaining_today);
        setSlideIdx(0);
        setStage('done');
      } catch (e) {
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось примерить. Попробуй ещё раз.');
        setStage(resultUri ? 'done' : 'idle');
      }
    }, [item, resultUri, showToast]);

    const onTryOnPress = useCallback(() => {
      if (!tryonConsent) {
        setStage('consent');
        return;
      }
      void runWithPhoto();
    }, [tryonConsent, runWithPhoto]);

    const onConsentAllow = useCallback(async () => {
      try {
        applyUser(await grantTryOnConsent(Platform.OS));
        await runWithPhoto();
      } catch (e) {
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
        setStage('idle');
      }
    }, [applyUser, runWithPhoto, showToast]);

    const onClaim = useCallback(() => {
      if (item == null) return;
      onRequest(item.item_id);
      dismiss();
    }, [item, onRequest, dismiss]);

    const onRemovePress = useCallback(() => {
      if (item == null) return;
      onRemove(item.item_id);
      dismiss();
    }, [item, onRemove, dismiss]);

    const available = item?.state === 'available';

    return (
      <BottomSheetModal
        ref={sheet}
        snapPoints={['90%']}
        enablePanDownToClose
        backdropComponent={renderBackdrop}
        handleIndicatorStyle={styles.indicator}
        backgroundStyle={styles.bg}
      >
        <BottomSheetScrollView
          contentContainerStyle={[
            styles.content,
            // Guarantee clearance even on devices with no home-indicator (insets.bottom ≈ 0), so
            // the ghost «Убрать» button never tucks into the rounded screen/​sheet corner.
            { paddingBottom: Math.max(insets.bottom, space.md) + space.xl },
          ]}
          showsVerticalScrollIndicator={false}
        >
          {item == null ? null : (
            <>
              {/* Hero photo — Tinder-style tap-nav (left=prev, right=next) + segment bar (B-13,
                  ux gate R-3). No horizontal pager → no axis conflict with the sheet's drag. */}
              <View style={[styles.hero, { height: heroH }]}>
                {slides[Math.min(slideIdx, slides.length - 1)] ? (
                  <Img
                    uri={slides[Math.min(slideIdx, slides.length - 1)]!.uri}
                    style={styles.photo}
                    recyclingKey={`${item.item_id}-${slideIdx}`}
                  />
                ) : (
                  <View style={[styles.photo, styles.photoEmpty]} />
                )}
                {slides.length > 1 ? (
                  <View style={styles.zones} pointerEvents="box-none">
                    <Pressable
                      style={styles.zone}
                      onPress={() => stepSlide(-1)}
                      accessibilityRole="button"
                      accessibilityLabel="Предыдущее фото"
                    />
                    <Pressable
                      style={styles.zone}
                      onPress={() => stepSlide(1)}
                      accessibilityRole="button"
                      accessibilityLabel="Следующее фото"
                    />
                  </View>
                ) : null}
                {slides[Math.min(slideIdx, slides.length - 1)]?.tryon ? (
                  <View style={styles.tryonChip} pointerEvents="none">
                    <Ionicons name="sparkles" size={13} color={color.onAccent} />
                    <Text style={styles.tryonChipText}>Примерка</Text>
                  </View>
                ) : null}
                <SegmentBar count={slides.length} index={Math.min(slideIdx, slides.length - 1)} />
              </View>

              {/* Title + price */}
              <View style={styles.headRow}>
                <Text style={styles.title} numberOfLines={2}>
                  {item.title}
                </Text>
                <View style={styles.pricePill}>
                  <Text style={styles.priceText}>{pointsLabel(item.price_points)}</Text>
                </View>
              </View>

              {/* Facts */}
              <View style={styles.chips}>
                {item.condition ? (
                  <View style={styles.chip}>
                    <Text style={styles.chipText}>{conditionLabel[item.condition]}</Text>
                  </View>
                ) : null}
                <View style={styles.chip}>
                  <Text style={styles.chipText}>{distanceLabel[item.distance_bucket]}</Text>
                </View>
                <View style={styles.chip}>
                  <Text style={styles.chipText}>{item.category_name}</Text>
                </View>
              </View>

              {/* B-55: obfuscated pickup zone («примерно здесь»). Only when the giver dropped a pin
                  AND the native map is available (a dev-client/EAS build with the MapKit key). The
                  circle centre is the server-shifted point — never the true address. */}
              {PickupZoneMap &&
              item.has_precise_location &&
              item.approx_lat != null &&
              item.approx_lon != null ? (
                <PickupZoneMap
                  approxLat={item.approx_lat}
                  approxLon={item.approx_lon}
                  radiusM={item.approx_radius_m ?? 400}
                />
              ) : null}

              {/* Try-on (available items only — it supports the decision to claim) */}
              {available ? <TryOnRegion
                stage={stage}
                remaining={remaining}
                onPress={onTryOnPress}
                onConsentAllow={() => void onConsentAllow()}
                onConsentDismiss={() => setStage('idle')}
              /> : null}

              {/* Primary actions */}
              {available ? (
                <View style={styles.actions}>
                  <Button label="Хочу забрать" onPress={onClaim} />
                  <Button label="Убрать из сохранённого" variant="ghost" onPress={onRemovePress} />
                </View>
              ) : (
                <View style={styles.actions}>
                  <Text style={styles.statusNote}>{statusNote(item.state)}</Text>
                  <Button label="Закрыть" variant="ghost" onPress={dismiss} />
                </View>
              )}
            </>
          )}
        </BottomSheetScrollView>
      </BottomSheetModal>
    );
  },
);

function statusNote(state: FavoriteItem['state']): string {
  switch (state) {
    case 'pending':
      return 'Вещь ещё на проверке. Загляни попозже.';
    case 'reserved':
      return 'Эту вещь уже забронировали.';
    case 'gone':
      return 'Эту вещь уже отдали.';
    case 'mine':
      return 'Ты запросила эту вещь. Загляни в «Сделки».';
    default:
      return '';
  }
}

/** The try-on entry, rendered by stage. Idle CTA → inline Цель 5 consent → busy → done note. */
function TryOnRegion({
  stage,
  remaining,
  onPress,
  onConsentAllow,
  onConsentDismiss,
}: {
  stage: Stage;
  remaining: number | null;
  onPress: () => void;
  onConsentAllow: () => void;
  onConsentDismiss: () => void;
}) {
  if (stage === 'consent') {
    return (
      <View style={styles.consent}>
        <Text style={styles.consentTitle}>Примерка через ИИ</Text>
        <Text style={styles.consentBody}>
          Чтобы показать вещь на тебе, твоё фото отправится сервису fashn.ai (США). Перед отправкой
          удаляются твои данные (имя, телефон, геолокация), а само фото удаляется сразу после
          примерки.
        </Text>
        <Button label="Разрешить и выбрать фото" onPress={onConsentAllow} style={styles.consentCta} />
        <Button label="Не сейчас" variant="ghost" onPress={onConsentDismiss} />
      </View>
    );
  }
  if (stage === 'busy') {
    return (
      <View style={[styles.tryonRow, styles.tryonBusy]}>
        <ActivityIndicator color={color.accentDeep} />
        <Text style={styles.tryonTitle}>Подбираем образ…</Text>
      </View>
    );
  }
  if (stage === 'done') {
    return (
      <Pressable style={styles.tryonRow} onPress={onPress} accessibilityRole="button">
        <View style={styles.tryonIcon}>
          <Ionicons name="sparkles" size={20} color={color.accentDeep} />
        </View>
        <View style={styles.tryonLabel}>
          <Text style={styles.tryonTitle}>Примерить другое фото</Text>
          <Text style={styles.tryonSub}>
            {remaining != null && remaining > 0
              ? `Осталось примерок сегодня: ${remaining}`
              : 'На сегодня примерки закончились'}
          </Text>
        </View>
        <Ionicons name="chevron-forward" size={20} color={color.muted} />
      </Pressable>
    );
  }
  return (
    <Pressable style={styles.tryonRow} onPress={onPress} accessibilityRole="button">
      <View style={styles.tryonIcon}>
        <Ionicons name="shirt-outline" size={20} color={color.accentDeep} />
      </View>
      <View style={styles.tryonLabel}>
        <Text style={styles.tryonTitle}>Примерить на себе</Text>
        <Text style={styles.tryonSub}>Посмотри, как вещь сядет на тебе</Text>
      </View>
      <Ionicons name="chevron-forward" size={20} color={color.muted} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 18 },
  hero: { borderRadius: radius.lg, overflow: 'hidden', backgroundColor: color.surfaceSunk },
  photo: { flex: 1 },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  zones: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, flexDirection: 'row' },
  zone: { flex: 1 },
  tryonChip: {
    position: 'absolute',
    top: 26,
    left: 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    backgroundColor: color.primaryDeep,
    borderRadius: radius.pill,
    paddingVertical: 5,
    paddingHorizontal: 11,
  },
  tryonChipText: { color: color.onAccent, fontFamily: font.semibold, fontSize: 12 },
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
  // Try-on entry — rose/accent side (desire/«беру»), never the green «отдаю» tint.
  tryonRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.accentTint,
    borderRadius: radius.lg,
    padding: 14,
  },
  tryonBusy: { justifyContent: 'center' },
  tryonIcon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surface,
  },
  tryonLabel: { flex: 1, gap: 2 },
  tryonTitle: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  tryonSub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  consent: {
    backgroundColor: color.accentTint,
    borderRadius: radius.lg,
    padding: 16,
    gap: 8,
  },
  consentTitle: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  consentBody: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  consentCta: { marginTop: 4 },
  actions: { gap: 12, marginTop: 2 },
  statusNote: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
});
