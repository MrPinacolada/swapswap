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
import { addFeedItemToWardrobe } from '../../api/wardrobe';
import { pointsLabel } from '../../lib/format';
import { conditionLabel, distanceLabel, sizeChipLabel } from '../../lib/itemText';
import { photoRecyclingKey } from '../../lib/photoPager';
import {
  canImportFavorite,
  PUBLIC_PROFILE_ITEM_STATE,
  WARDROBE_ENABLED,
} from '../../lib/wardrobe';
import type { RootStackParamList } from '../../navigation/types';
import { usePoints } from '../../store/points';
import { confirmDialog } from '../../store/dialog';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { FeedItem } from '../../types/item';
import { PhotoDashes } from '../feed/PhotoDashes';
import { Button } from '../ui/Button';
import { Img, prefetchImages } from '../ui/Img';
import { WardrobeSaveRow } from '../wardrobe/WardrobeSaveRow';
import { wardrobeRowState } from '../wardrobe/wardrobeRow';
import { ItemDefects } from './ItemDefects';

export interface ItemPreviewHandle {
  open: (item: FeedItem) => void;
}

interface Props {
  /** B-83: вещь уехала в гардероб — зовущий чинит СВОЙ снимок списка, из которого шторку и
   * открывают. Без этого честное состояние появилось бы только после перечитывания профиля, а до
   * тех пор повторное открытие снова звало бы добавить — ровно баг B-80, только на этом экране. */
  onSavedToWardrobe?: (itemId: number) => void;
}

/** #41 / B-62: tap a card in someone's public profile → this sheet shows the item's photos in a
 * Tinder-style tap-nav slider (left=prev, right=next, segment bar — same as the swipe card, no
 * horizontal pager so it doesn't fight the sheet drag) + facts + «В гардероб» (B-83) + a
 * «Хочу забрать» action. */
export const ItemPreviewSheet = forwardRef<ItemPreviewHandle, Props>(function ItemPreviewSheet(
  { onSavedToWardrobe },
  ref,
) {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const { width, height } = useWindowDimensions();
  const sheet = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);
  const [item, setItem] = useState<FeedItem | null>(null);
  const [idx, setIdx] = useState(0);
  // B-83, зеркало FavoriteDetailSheet: ТОЛЬКО оптимистичный отклик на тап в этой сессии шторки.
  // Постоянный факт «вещь в гардеробе» живёт на сервере (`item.in_wardrobe`); локальный флаг,
  // назначенный носителем факта, и был корнем «добавить можно дважды» (B-80).
  const [justSavedToWardrobe, setJustSavedToWardrobe] = useState(false);
  const [savingWardrobe, setSavingWardrobe] = useState(false);
  // Вещь забрали или сняли, пока шторка открыта (404 от from-feed).
  const [raceGone, setRaceGone] = useState(false);

  useImperativeHandle(
    ref,
    () => ({
      open: (next) => {
        setItem(next);
        setIdx(0);
        setJustSavedToWardrobe(false);
        setSavingWardrobe(false);
        setRaceGone(false);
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
      // Шторку открывает ТОЛЬКО чужой публичный профиль (`PublicProfileScreen`) — отсюда `profile`.
      await requestItem(item.id, 'profile');
      // Первая заявка сделана: корешок в ленте больше не показывает состояние «первая заявка»
      // (сервер ставит request_hint_seen сам; здесь — защёлка на сессию против гонки refresh).
      useProfile.getState().markRequestHintSeen();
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

  // D-66/B-83: снимок кадра чужой вещи в личный гардероб. Идемпотентно на сервере (повтор
  // возвращает ту же строку), но интерфейс обязан отвечать сразу — отсюда оптимистичный флаг.
  const onSaveToWardrobe = useCallback(() => {
    if (item == null || item.in_wardrobe === true || justSavedToWardrobe || savingWardrobe) return;
    const itemId = item.id;
    setSavingWardrobe(true);
    addFeedItemToWardrobe(itemId)
      .then(() => {
        setJustSavedToWardrobe(true);
        onSavedToWardrobe?.(itemId); // чиним снимок списка у зовущего — из него шторку и открывают
        showToast('Добавлено в гардероб');
      })
      .catch((e: unknown) => {
        // Гонка: вещь могли забрать или снять, пока шторка открыта. Бэк отвечает 404
        // item_not_found (снапшотить можно только то, что человек реально видит), но дословное
        // «Вещь не найдена» про карточку прямо перед глазами читается как поломка приложения.
        if (e instanceof ApiClientError && e.code === 'item_not_found') {
          setRaceGone(true);
          showToast('Эту вещь уже забрали.');
          return;
        }
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось добавить в гардероб.');
      })
      .finally(() => setSavingWardrobe(false));
  }, [item, justSavedToWardrobe, savingWardrobe, showToast, onSavedToWardrobe]);

  // Правило состояния строки — ОДНО на обе шторки (../wardrobe/wardrobeRow, под тестом), гейт
  // «что примет from-feed» — одна таблица в lib/wardrobe. Вторых копий не заводим: именно
  // размазанность этого решения по разметке и дала «добавить можно дважды» (B-80).
  const wardrobeState = wardrobeRowState({
    enabled: WARDROBE_ENABLED,
    available: canImportFavorite(PUBLIC_PROFILE_ITEM_STATE),
    raceGone,
    inWardrobe: item?.in_wardrobe,
    justSaved: justSavedToWardrobe,
    saving: savingWardrobe,
  });

  const heroH = Math.round((width - space.gutter * 2) * 1.05);
  const shownIdx = Math.min(idx, Math.max(photos.length - 1, 0));
  const sizeLabel = sizeChipLabel(item?.size);

  return (
    <BottomSheetModal
      ref={sheet}
      // B-83 (owner 2026-08-29): «из профиля шторка открывается слишком сильно (видно пустое
      // пространство)». Контента здесь меньше, чем в шторке избранного (нет карты самовывоза,
      // строки хозяйки и примерки), а фиксированные 88% всё равно поднимали шторку на 88% — под
      // кнопками зияла пустота.
      //
      // ПОЧЕМУ НЕ ПРОСТО `enableDynamicSizing` (баг владельца 2026-07-17, «шторка уходит в
      // потолок»): в gorhom v5 динамический размер ДОБАВЛЯЕТ snap по высоте контента к уже
      // заданным `snapPoints` — их становится два, и драг тянул всю шторку выше 88% вместо
      // скролла внутри. Лечится не выключением динамики, а снятием `snapPoints`: без них
      // `useAnimatedDetents` (node_modules/@gorhom/bottom-sheet@5.2.14) собирает РОВНО ОДИН detent
      // = `containerHeight − min(contentHeight + handleHeight, maxDynamicContentSize)`. Один snap
      // → тянуть некуда, а длинный контент упирается в потолок и скроллится внутри.
      //
      // `enableDynamicSizing` проставлен ЯВНО, хотя в v5 он и так true по умолчанию: без него
      // весь смысл этого блока держался бы на чужом дефолте, а прошлый раз тут стояло ровно
      // обратное значение. Шторку избранного НЕ трогаем — там контент длинный, 90% оправданы.
      enableDynamicSizing
      maxDynamicContentSize={Math.round(height * 0.88)}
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
                <Img
                  uri={photos[shownIdx]!}
                  style={styles.photo}
                  // B-82: ключ вещи, БЕЗ номера кадра — иначе expo-image стирает вьюху на каждом
                  // тапе и кадр моргает через фон (см. lib/photoPager).
                  recyclingKey={photoRecyclingKey(item.id)}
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
              {/* Баллы — левый-верхний угол фото, вровень с чипом примерки справа: тот же
                  приём, что на карточке деки (owner 2026-08-29). Рядом с заголовком пилюля
                  конкурировала с названием вещи за первый взгляд; на фото она читается как
                  факт о вещи, а не как акцент заголовка. `pointerEvents="none"` обязателен —
                  под ней живёт левая зона тапа «предыдущее фото». */}
              <View style={styles.pricePill} pointerEvents="none">
                <Text style={styles.priceText}>{pointsLabel(item.price_points)}</Text>
              </View>
              <PhotoDashes count={photos.length} index={shownIdx} />
            </View>

            <Text style={styles.title} numberOfLines={2}>
              {item.title}
            </Text>

            <View style={styles.chips}>
              {/* B-80: размер первым — по данным продукта он при выборе одежды обычно фактор №1,
                  и в ряду фактов свайп-карточки он тоже стоит первым. Один и тот же текст
                  («р. 44»), один и тот же чип — второго языка для размера не заводим. */}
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

            {/* B-84: изъяны вещи — сразу после фактов и ДО действий. Данные приезжали в объекте
                (`FeedItem.defect_flags`/`condition_note`) и просто не рисовались: человек видел
                «есть пятно» в ленте, заходил в профиль хозяйки — и там вещь выглядела беспорочной.
                Место в порядке чтения выбрано не случайно: «Хочу забрать» ниже, то есть изъяны
                прочитаны до того, как заявка займёт баллы. Блок и его правило — общие с лентой и
                с двумя другими шторками (см. ./ItemDefects). */}
            <ItemDefects flags={item.defect_flags} note={item.condition_note} />

            {/* B-83: та же строка и в том же месте, что в шторке избранного — после фактов о
                вещи, перед действиями. Для человека это одна и та же вещь: увидел «В гардероб» в
                сохранённом, зашёл в профиль хозяйки — видит её же. С «Хочу забрать» она не
                конкурирует: сохранение — нейтральный утопленный ряд, заявка — заполненная
                кнопка. Разметка и состояние — общие, см. ../wardrobe/WardrobeSaveRow. */}
            <WardrobeSaveRow state={wardrobeState} onPress={onSaveToWardrobe} />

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
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.5, color: color.ink },
  pricePill: {
    // Зеркало `SwipeCard.pointsPill` (owner 2026-08-29) — та же точка, что в шторке избранного.
    position: 'absolute',
    top: 22,
    left: 14,
    zIndex: 3,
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
