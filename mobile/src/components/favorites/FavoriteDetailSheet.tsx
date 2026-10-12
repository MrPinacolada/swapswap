import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as ImagePicker from 'expo-image-picker';
import { forwardRef, useCallback, useImperativeHandle, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { runTryOn } from '../../api/tryon';
import { addFeedItemToWardrobe } from '../../api/wardrobe';
import { pointsLabel } from '../../lib/format';
import { tryOnPhotoPickedProps } from '../../lib/funnelEvents';
import { conditionLabel, distanceLabel, sizeChipLabel } from '../../lib/itemText';
import { MAPS_ENABLED } from '../../lib/maps';
import { photoRecyclingKey } from '../../lib/photoPager';
import { assetToJpegFile } from '../../lib/pickItemPhotos';
import { track } from '../../lib/telemetry';
import { canTryOnGroup } from '../../lib/tryon';
import { canImportFavorite, WARDROBE_ENABLED } from '../../lib/wardrobe';
import type { RootStackParamList } from '../../navigation/types';
import { PinchZoom } from '../ui/PinchZoom';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { FavoriteItem } from '../../types/favorite';
import { WardrobeSaveRow } from '../wardrobe/WardrobeSaveRow';
import { wardrobeRowState } from '../wardrobe/wardrobeRow';
import { ItemDefects } from '../items/ItemDefects';
import { PhotoDashes } from '../feed/PhotoDashes';
import { CARD_CHIP_MAX_FONT_SCALE, windowFit } from '../../lib/narrowLayout';
import { TryOnBadge } from '../feed/TryOnBadge';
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
  /** B-80: вещь уехала в гардероб — зовущий чинит СВОЙ снимок списка, из которого шторку и
   * открывают. Без этого честное состояние появлялось бы только после перечитывания списка (фокус
   * экрана / pull-to-refresh), а до тех пор повторное открытие снова звало добавить. */
  onSavedToWardrobe?: (itemId: number) => void;
}

/** Try-on stage: idle CTA → busy → done (result + retry). Consent isn't a stage anymore — D-46
 * folds it into the entry trans-border consent (no per-use step). */
type Stage = 'idle' | 'busy' | 'done';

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
  function FavoriteDetailSheet({ onRequest, onRemove, onSavedToWardrobe }, ref) {
    const insets = useSafeAreaInsets();
    const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
    const { width } = useWindowDimensions();
    const fit = windowFit(width); // M-04: метрики чипов на фото в узком окне
    const sheet = useRef<BottomSheetModal>(null);
    const showToast = useToast((s) => s.show);

    const [item, setItem] = useState<FavoriteItem | null>(null);
    const [stage, setStage] = useState<Stage>('idle');
    const [resultUri, setResultUri] = useState<string | null>(null);
    const [remaining, setRemaining] = useState<number | null>(null);
    const [slideIdx, setSlideIdx] = useState(0);
    // B-80: ТОЛЬКО оптимистичный отклик на тап в этой сессии шторки. Постоянный факт «вещь в
    // гардеробе» живёт на сервере (`item.in_wardrobe`) — раньше его роль играл вот этот флаг,
    // и он умирал вместе со шторкой, поэтому добавить можно было дважды. Правило сложения
    // серверного и оптимистичного — в ../wardrobe/wardrobeRow (под тестом).
    const [justSavedToWardrobe, setJustSavedToWardrobe] = useState(false);
    const [savingWardrobe, setSavingWardrobe] = useState(false);
    // Вещь забрали или сняли, пока шторка открыта (404 от from-feed): строку «В гардероб» убираем,
    // чтобы повторный тап не бил в ту же мёртвую ручку.
    const [raceGone, setRaceGone] = useState(false);

    useImperativeHandle(
      ref,
      () => ({
        open: (next) => {
          setItem(next);
          setStage('idle');
          setResultUri(null);
          setRemaining(null);
          setSlideIdx(0);
          setJustSavedToWardrobe(false);
          setSavingWardrobe(false);
          setRaceGone(false);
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

    const shownIdx = Math.min(slideIdx, Math.max(slides.length - 1, 0));
    const shownSlide = slides[shownIdx];
    // B-80: размер — та же строка и тот же чип, что в ленте (см. lib/itemText.sizeChipLabel).
    const sizeLabel = sizeChipLabel(item?.size);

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
      // Аналитика v2, волна 2: «выбрала фото» воронки примерки (§5), вещь Даром из сохранённых.
      track('client:tryon_photo_picked', tryOnPhotoPickedProps('gallery', 'item'));
      setStage('busy');
      try {
        // iOS-галерея отдаёт HEIC — бэк принимает только JPEG/PNG; пере-кодируем перед отправкой.
        const body = await assetToJpegFile(res.assets[0]);
        const out = await runTryOn(item.item_id, body);
        setResultUri(out.result_url);
        setRemaining(out.remaining_today);
        setSlideIdx(0);
        setStage('done');
      } catch (e) {
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось примерить. Попробуй ещё раз.');
        setStage(resultUri ? 'done' : 'idle');
      }
    }, [item, resultUri, showToast]);

    // D-46: no separate try-on consent step — it rides the entry trans-border consent (owner
    // override). A missing grant surfaces as the backend's 403 toast inside runWithPhoto.
    const onTryOnPress = useCallback(() => void runWithPhoto(), [runWithPhoto]);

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

    // D-66: save this feed item's photo into the personal wardrobe (idempotent — a repeat tap just
    // re-confirms). A save, not a claim → neutral row, never the rose «беру» tint nor green «отдаю».
    const onSaveToWardrobe = useCallback(() => {
      if (item == null || item.in_wardrobe === true || justSavedToWardrobe || savingWardrobe) return;
      const itemId = item.item_id;
      setSavingWardrobe(true);
      addFeedItemToWardrobe(itemId)
        .then(() => {
          setJustSavedToWardrobe(true);
          // Чиним снимок списка у зовущего — из него шторку открывают повторно (B-80).
          onSavedToWardrobe?.(itemId);
          showToast('Добавлено в гардероб');
        })
        .catch((e: unknown) => {
          // Страховка на гонку: вещь могли забрать или снять, пока шторка открыта. Бэк отвечает на
          // это 404 item_not_found (security review 2026-08-19: снапшотить в гардероб можно только
          // то, что человек реально видит), но дословное «Вещь не найдена» про карточку, которая у
          // него прямо перед глазами, читается как поломка приложения. Переводим только этот код —
          // остальные ответы ручки (полный гардероб, нечитаемое фото) сформулированы по-людски.
          if (e instanceof ApiClientError && e.code === 'item_not_found') {
            setRaceGone(true);
            showToast('Эту вещь уже забрали.');
            return;
          }
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось добавить в гардероб.');
        })
        .finally(() => setSavingWardrobe(false));
    }, [item, justSavedToWardrobe, savingWardrobe, showToast, onSavedToWardrobe]);

    // Правило «что примет from-feed» — общее с ImportFavoritesSheet, живёт в lib/wardrobe
    // и покрыто тестами (ревью правок 2026-08-20: две копии разошлись бы молча).
    const available = canImportFavorite(item?.state ?? '');

    // B-80: одно правило на видимость и на состояние строки «В гардероб» — в
    // ../wardrobe/wardrobeRow, под тестом. Серверный факт и оптимистичный отклик складываются там,
    // а не тернарниками в разметке: именно размазанность этого решения и дала «добавить дважды».
    const wardrobeState = wardrobeRowState({
      enabled: WARDROBE_ENABLED,
      available,
      raceGone,
      inWardrobe: item?.in_wardrobe,
      justSaved: justSavedToWardrobe,
      saving: savingWardrobe,
    });

    return (
      <BottomSheetModal
        ref={sheet}
        snapPoints={['90%']}
        // Баг «шторка уходит в потолок» (owner, 2026-07-17): в gorhom v5 enableDynamicSizing
        // включён ПО УМОЛЧАНИЮ и добавляет второй snap-point по высоте контента — драг тянул
        // всю шторку выше 90% вместо скролла внутри. Единственный snap = 90%, контент скроллится.
        enableDynamicSizing={false}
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
                {shownSlide ? (
                  // Пинч-зум фото/результата примерки (owner) — peek, отпустил → назад.
                  <PinchZoom style={styles.photo}>
                    <Img
                      uri={shownSlide.uri}
                      style={StyleSheet.absoluteFill}
                      // B-82: ключ вещи, БЕЗ номера кадра — с номером expo-image стирал вьюху на
                      // каждом тапе, и кадр моргал через фон. Фото и результат примерки разведены
                      // вариантом ключа намеренно: перетекание вещи в надетую вещь читается как
                      // глюк, ровно как в TryOnSheet (подробности — lib/photoPager).
                      recyclingKey={photoRecyclingKey(item.item_id, shownSlide.tryon ? 'tryon' : null)}
                    />
                  </PinchZoom>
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
                {shownSlide?.tryon ? (
                  <View style={styles.tryonChip} pointerEvents="none">
                    <Ionicons name="body-outline" size={13} color={color.onAccent} />
                    <Text style={styles.tryonChipText}>Примерка</Text>
                  </View>
                ) : null}
                {/* Баллы — левый-верхний угол фото, вровень с чипом примерки справа: тот же
                    приём, что на карточке деки (owner 2026-08-29). Рядом с заголовком пилюля
                    конкурировала с названием вещи за первый взгляд; на фото она читается как
                    факт о вещи, а не как акцент заголовка. `pointerEvents="none"` обязателен —
                    под ней живёт левая зона тапа «предыдущее фото».
                    M-04: обе пилюли — ОДИН ряд, как на карточке деки. Двумя абсолютами они не
                    знали друг о друге и в узком окне наезжали; координаты при этом прежние. */}
                <View
                  style={[styles.chipRow, { left: fit.cardChipInset, right: fit.cardChipInset }]}
                  pointerEvents="none"
                >
                  <View style={styles.pricePill}>
                    <Text
                      style={styles.priceText}
                      numberOfLines={1}
                      maxFontSizeMultiplier={CARD_CHIP_MAX_FONT_SCALE}
                    >
                      {pointsLabel(item.price_points)}
                    </Text>
                  </View>
                  {/* Try-on — бейдж в правом-верхнем углу фото, как на свайп-карточке (owner
                      2026-07-25). Визуал TryOnBadge (pointerEvents none) + прозрачный хит-слой
                      ниже ловит тап (поверх zones). Гейт: доступная вещь + fit-группа (D-57). */}
                  {available && canTryOnGroup(item.group_key) && stage !== 'busy' ? (
                    <TryOnBadge compact={fit.tryOnCompact} />
                  ) : null}
                </View>
                <PhotoDashes count={slides.length} index={shownIdx} />

                {available && canTryOnGroup(item.group_key) && stage !== 'busy' ? (
                  <Pressable
                    style={[styles.tryonBadgeHit, { minWidth: fit.tryOnCompact ? 56 : 150 }]}
                    onPress={onTryOnPress}
                    accessibilityRole="button"
                    accessibilityLabel="Примерить на себе"
                  />
                ) : null}
                {stage === 'busy' ? (
                  <View style={styles.tryonBusyOverlay} pointerEvents="none">
                    <ActivityIndicator color={color.white} />
                    <Text style={styles.tryonBusyText}>Подбираем образ…</Text>
                    {/* Тот же текст, что в WaitingLine, и по той же причине (TestFlight 19.08). */}
                    <Text style={styles.tryonBusySub}>Обычно до пары минут — экран можно не сторожить.</Text>
                  </View>
                ) : null}
              </View>

              <Text style={styles.title} numberOfLines={2}>
                {item.title}
              </Text>

              {/* Facts */}
              <View style={styles.chips}>
                {/* B-80: размер первым — по данным продукта он при выборе одежды обычно фактор
                    №1, и в ряду фактов свайп-карточки он тоже стоит первым. Тот же текст
                    («р. 44»), тот же чип: второго визуального языка для размера не заводим. */}
                {sizeLabel ? (
                  <View style={styles.chip}>
                    <Text style={styles.chipText}>{sizeLabel}</Text>
                  </View>
                ) : null}
                {item.condition ? (
                  <View style={styles.chip}>
                    <Text style={styles.chipText}>{conditionLabel[item.condition]}</Text>
                  </View>
                ) : null}
                {/* B-45: distance only for a neighbouring area — «твой город» (own) is redundant. */}
                {item.distance_bucket === 'neighbor' ? (
                  <View style={styles.chip}>
                    <Text style={styles.chipText}>{distanceLabel[item.distance_bucket]}</Text>
                  </View>
                ) : null}
                <View style={styles.chip}>
                  <Text style={styles.chipText}>{item.category_name}</Text>
                </View>
              </View>

              {/* B-84: изъяны вещи — сразу после фактов, ДО кнопки «Хочу забрать». В избранном их
                  не было ни в данных, ни в разметке; между «увидела в ленте» и «прошу вещь»
                  проходят дни, и всё это время человек помнит карточку, а не изъяны на ней. Блок,
                  правило и стили — общие с лентой и остальными шторками (../items/ItemDefects). */}
              <ItemDefects flags={item.defect_flags} note={item.condition_note} />

              {/* UX-gate (item 4): владелец вещи → переход в профиль отдающего (паритет с feed-
                  карточкой #41). Скрыт opt-out'ом public_hidden → owner_id null → строки нет. */}
              {item.owner_id != null ? (
                <Pressable
                  style={styles.ownerRow}
                  onPress={() => {
                    const ownerId = item.owner_id;
                    if (ownerId == null) return;
                    dismiss();
                    nav.navigate('PublicProfile', { userId: ownerId });
                  }}
                  accessibilityRole="button"
                  accessibilityLabel="Профиль отдающего"
                >
                  {item.owner_avatar_url ? (
                    <Img
                      uri={item.owner_avatar_url}
                      style={styles.ownerAvatar}
                      recyclingKey={`owner-${item.owner_id}`}
                    />
                  ) : (
                    <View style={[styles.ownerAvatar, styles.ownerAvatarEmpty]}>
                      <Text style={styles.ownerInitial}>
                        {(item.owner_name ?? '?').slice(0, 1).toUpperCase()}
                      </Text>
                    </View>
                  )}
                  <View style={styles.ownerText}>
                    <Text style={styles.ownerName} numberOfLines={1}>
                      {item.owner_name ?? 'Профиль'}
                    </Text>
                    {/* D-86: пометки «сервисный профиль» здесь НЕТ намеренно (owner 2026-08-10).
                        Строка — часть кнопки перехода в профиль, и пометка на ней дублировала
                        то, что человек увидит через одно нажатие, забирая внимание у цены и
                        состояния вещи. Раскрытие живёт в профиле и в карточке участника сделки —
                        там, где оно меняет решение. */}
                    <Text style={styles.ownerSub}>Профиль отдающего</Text>
                  </View>
                  <Ionicons name="chevron-forward" size={20} color={color.muted} />
                </Pressable>
              ) : null}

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

              {/* Try-on note — только СОСТОЯНИЯ, без объяснения механики (owner 2026-08-10):
                  done — остаток примерок, не-студийное фото — дисклеймер о точности.
                  Подсказки «что делает бейдж» здесь нет намеренно: вход в примерку — бейдж на
                  самом фото, и абзац под карточкой объяснял кнопку, которой рядом не видно. */}
              {available && canTryOnGroup(item.group_key) ? (
                stage === 'done' && remaining != null ? (
                  <Text style={styles.tryonNote}>
                    {remaining > 0
                      ? `Осталось примерок: ${remaining}`
                      : 'Примерки закончились'}
                  </Text>
                ) : item.tryon_photo_ok === false ? (
                  <Text style={styles.tryonNote}>
                    Фото вещи не студийное — примерка может быть неточной.
                  </Text>
                ) : null
              ) : null}

              {/* D-66: «В гардероб» — сохранение кадра как референса. Показываем только у доступной
                  вещи: security review 2026-08-19 (H-1) закрыл на бэке снапшот чужой не-ACTIVE вещи,
                  и from-feed теперь отвечает на неё 404. На забронированной/обновляемой/отданной
                  кнопка была мёртвой — человек жал её и получал «Вещь не найдена» про карточку,
                  которую в этот момент разглядывает. Строку прячем, а не гасим: для не-available
                  внизу уже стоит statusNote(state), и второе объяснение рядом было бы дублем.
                  B-80: само правило (что прячем, что показываем, откуда берём «уже в гардеробе»)
                  живёт в `wardrobe/wardrobeRow`, B-83: сам рендер — в `wardrobe/WardrobeSaveRow`,
                  общий со шторкой вещи из чужого профиля. Для человека это одна и та же вещь и
                  одно и то же действие, второго визуального языка для него быть не должно. */}
              <WardrobeSaveRow state={wardrobeState} onPress={onSaveToWardrobe} />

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
    case 'paused':
      return 'Хозяйка обновляет вещь — скоро вернётся.';
    case 'gone':
      return 'Эту вещь уже отдали.';
    case 'mine':
      return 'Ты запросила эту вещь. Загляни в «Сделки».';
    default:
      return '';
  }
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
    // ПОД пилюлей баллов (та занимает 22…54): на слайде примерки оба чипа видны одновременно,
    // и в одной точке они бы наложились. Стопка читается как «вещь за 10 баллов, это примерка».
    top: 62,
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
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.5, color: color.ink },
  // Зеркало `SwipeCard.chipRow`: та же точка (top 22, поля 14) — чипы стоят вровень.
  chipRow: {
    position: 'absolute',
    top: 22,
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: 8,
    zIndex: 3,
  },
  pricePill: {
    backgroundColor: color.primaryDeep,
    flexShrink: 1,
    borderRadius: radius.pill,
    paddingVertical: 7,
    paddingHorizontal: 14,
  },
  priceText: { color: color.onAccent, fontFamily: font.bold, fontSize: 14 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: { backgroundColor: color.surfaceSunk, borderRadius: radius.pill, paddingVertical: 6, paddingHorizontal: 12 },
  chipText: { color: color.muted, fontFamily: font.medium, fontSize: 13 },
  // Owner row — tap-through to the giver's public profile (contact-row idiom, no card).
  ownerRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  ownerAvatar: { width: 40, height: 40, borderRadius: 20, backgroundColor: color.surfaceSunk },
  ownerAvatarEmpty: { backgroundColor: color.accentTint, alignItems: 'center', justifyContent: 'center' },
  ownerInitial: { fontFamily: font.bold, fontSize: 17, color: color.accentDeep },
  ownerText: { flex: 1 },
  ownerName: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  ownerSub: { fontFamily: font.regular, fontSize: 13, color: color.muted, marginTop: 1 },
  // Try-on — бейдж на фото (owner 2026-07-25). Прозрачный хит-слой над визуальным TryOnBadge (тот
  // pointerEvents none) ловит тап; поверх zones/PhotoDashes. Покрывает бейдж (top:22 right:14).
  tryonBadgeHit: { position: 'absolute', top: 14, right: 8, height: 46, zIndex: 4 },
  tryonBusyOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 10,
    backgroundColor: 'rgba(31,25,30,0.55)',
    zIndex: 5,
  },
  tryonBusyText: { color: color.white, fontFamily: font.semibold, fontSize: 15 },
  tryonBusySub: {
    color: 'rgba(255,255,255,0.82)',
    fontFamily: font.regular,
    fontSize: 13,
    textAlign: 'center',
    paddingHorizontal: 28,
  },
  tryonNote: { fontFamily: font.regular, fontSize: 13, lineHeight: 19, color: color.muted },
  actions: { gap: 12, marginTop: 2 },
  statusNote: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
});
