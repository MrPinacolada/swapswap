import { Ionicons } from '@expo/vector-icons';
import { useEffect, useRef, useState } from 'react';
import { Platform, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withSequence,
  withTiming,
} from 'react-native-reanimated';

import { getItem } from '../../api/items';
import { pointsLabel } from '../../lib/format';
import { cardPhotoFit, cardPhotoPosition } from '../../lib/glassBand';
import { conditionLabel, distanceLabel, sizeChipLabel } from '../../lib/itemText';
import { MAPS_ENABLED } from '../../lib/maps';
import { photoRecyclingKey } from '../../lib/photoPager';
import { productBlurhashes, productPhotoUris, productPicture } from '../../lib/shopCard';
import { PinchZoom } from '../ui/PinchZoom';
import { color, dur, easeOut, font, radius, shadow } from '../../theme';
import type { FeedItem, Item } from '../../types/item';
import { ItemDefects } from '../items/ItemDefects';
import { Img } from '../ui/Img';
import { Skeleton } from '../ui/Skeleton';
import { FEED_CARD_POLAROID } from '../../lib/feedCard';
import type { CardSubjectProps } from './CardChrome';
import { CardChrome, chromeStyles, HANDLE_CHEVRON, HANDLE_H, OwnerAvatar } from './CardChrome';
import { CardChromePolaroid } from './CardChromePolaroid';

// One-time per cold start (ux gate R-7): the first multi-photo card shows a faint left/right
// chevron hint that fades on its own. Module-scoped so it survives remounts but resets on relaunch.
let hintShown = false;
// Тот же приём для ручки «Подробнее»: на ПЕРВОЙ активной карточке холодного старта кольцо пилюли
// один раз пульсирует. Без единственного движения её читают как ещё один декоративный чип — а это
// единственная подсказка, что у карточки есть второй экран.
let handleHintShown = false;
const HANDLE_HINT_DELAY_MS = 900;
export { HANDLE_H } from './CardChrome';

/** Слайд между экранами карточки. */
const INFO_SLIDE_MS = 320;
/**
 * Привязка кадра к верху после ресайза карточки (2026-10-01, плашка над лентой).
 *
 * `expo-image` на iOS держит `contentPosition: 'top'` сдвигом слоя картинки и компенсирует этот
 * сдвиг на маске скругления. А React Native на КАЖДОМ обновлении раскладки пересоздаёт маску у
 * картинки с нулевым смещением (`RCTViewComponentView.invalidateLayer`), уже после того как
 * `expo-image` перечитал кадр под новый размер. Итог: картинка сдвинута, маска нет, и сверху
 * карточки полоса фона — «фотка ресайзнулась криво» (owner, симулятор 01.10, когда плашка
 * раздвинула слот и колода стала ниже). Касается любого ресайза уже показанной карточки.
 *
 * Лечение: когда размер карточки устоялся, один раз отдать картинке РАВНОЗНАЧНУЮ позицию
 * `{ top: 0 }` вместо `'top'` (та разворачивается в `{ top: 0, left: '50%' }`, а без `left` обе
 * платформы и так центрируют по горизонтали). Смена пропа без смены раскладки заставляет
 * `expo-image` пересчитать сдвиг, и маску после этого никто не сбрасывает.
 */
const TOP_POSITION_ALIAS = { top: 0 } as const;
const RESIZE_SETTLE_MS = 120;
/** Поле второго экрана карточки; фрейм пилюли «‹ Фото» считается от него. */
const INFO_PAD = 18;

type Frame = { x: number; y: number; w: number; h: number };

/** Кадры карточки в одной форме для вещи и товара: адреса, blurhash'и и предмет для ключа
 *  ресайкла (`photoRecyclingKey(id, variant)`: товар — вариант `shop`, чтобы не делить ключ с
 *  вещью того же номера). */
function subjectPhotos(props: CardSubjectProps): {
  photos: string[];
  blurhashes: (string | null)[] | null | undefined;
  id: number;
  variant: string | null;
} {
  if (props.kind === 'product') {
    return {
      photos: productPhotoUris(props.product),
      blurhashes: productBlurhashes(props.product),
      id: props.product.id,
      variant: 'shop',
    };
  }
  return {
    photos: props.item.photos,
    blurhashes: props.item.photo_blurhashes,
    id: props.item.id,
    variant: null,
  };
}

type Props = CardSubjectProps & {
  /** Active photo (Tinder tap-nav, driven by the deck's tap gesture). Defaults to the first. */
  photoIndex?: number;
  /** True for the top card — gates the one-time tap hint. */
  active?: boolean;
  /** Play-P0: фрейм чипа владелицы в координатах карточки — деке для тап-зоны. Ряд чипов
      плавает по высоте (дефекты/заметка сдвигают), поэтому меряем onLayout'ами, не константой. */
  onOwnerFrame?: (frame: Frame) => void;
  /** SHOP_FEED: фрейм чипа магазина (товар) в координатах карточки — деке Shop для тап-зоны
      «в магазин» (`ShopStore {id}`). Меряется так же, как чип владелицы. */
  onStoreFrame?: (frame: Frame) => void;
  /** Фрейм всего инфо-блока в координатах карточки — тап по нему открывает второй экран. */
  onInfoLayout?: (frame: Frame) => void;
  /** Сигналы ленты (§4.1): состоявшийся пинч-зум фото. */
  onZoom?: () => void;
  /**
   * Второй экран карточки (владелец 2026-09-11, итоговая механика): по тапу на инфо-полосу
   * содержимое карточки уезжает влево, справа въезжает вся информация без фото. Свайп колоды
   * работает на обоих экранах (это тот же слот и тот же pan). Стейт — у деки: она же ловит тапы
   * по зонам второго экрана (фреймы ниже, в координатах карточки).
   */
  infoOpen?: boolean;
  onBackPillFrame?: (frame: Frame) => void;
  onOwnerRowFrame?: (frame: Frame) => void;
  /** Колода входа 2.0 (`08-wave1-spec.md` §2.2): товар без магазина и цены. */
  anonymous?: boolean;
};

/** Big photo-dominant card for the swipe deck. Info sits on a dark bar at the bottom.
 *
 *  Вся «одежда» поверх фотографии (полоска кадров, баллы, примерка, инфо-полоса) живёт в
 *  `./CardChrome`. Здесь — сама фотография с пинч-зумом, одноразовые подсказки, плечи для жестов
 *  деки и второй экран карточки (`CardInfoPage`).
 *
 *  SHOP_FEED (D-0.20): та же карточка рисует и товар магазина (`kind="product"`): кадры из
 *  `pictures[]`, одежда различает пилюлю и чип сама. Второго экрана у товара нет: его информация
 *  живёт на экране товара (спек §2.3, п. 12), туда ведёт следующая линия. */
export function SwipeCard(props: Props) {
  const {
    photoIndex = 0,
    active = false,
    onOwnerFrame,
    onStoreFrame,
    onInfoLayout,
    onZoom,
    infoOpen = false,
    onBackPillFrame,
    onOwnerRowFrame,
  } = props;
  const item = props.kind === 'product' ? null : props.item;
  const subject: CardSubjectProps =
    props.kind === 'product' ? { kind: 'product', product: props.product } : { item: props.item };
  const { width } = useWindowDimensions();
  void width; // ширина нужна только `CardChrome` — он читает её сам
  const { photos, blurhashes, id: subjectId, variant: subjectVariant } = subjectPhotos(subject);
  const count = photos.length;
  const idx = Math.min(Math.max(photoIndex, 0), Math.max(count - 1, 0));
  const photo = photos[idx];
  const fit =
    props.kind === 'product'
      ? cardPhotoFit('product', productPicture(props.product, idx))
      : cardPhotoFit('item');
  // Ресайз карточки → после успокоения одна смена позиции на равнозначную (см. TOP_POSITION_ALIAS).
  const [resizeEpoch, setResizeEpoch] = useState(0);
  const lastSize = useRef<{ w: number; h: number } | null>(null);
  const resizeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (resizeTimer.current) clearTimeout(resizeTimer.current);
    },
    [],
  );
  const basePosition = fit === 'contain' ? 'center' : cardPhotoPosition();
  const photoPosition =
    basePosition === 'top' && resizeEpoch % 2 === 1 ? TOP_POSITION_ALIAS : basePosition;

  // First-session hint: fade two chevrons in the tap zones, then out (R-7). No persistence.
  const hint = useSharedValue(0);
  useEffect(() => {
    if (active && count > 1 && !hintShown) {
      hintShown = true;
      hint.value = 0.72;
      hint.value = withDelay(
        700,
        withTiming(0, {
          duration: dur.d3,
          easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
        }),
      );
    }
  }, [active, count, hint]);
  const hintStyle = useAnimatedStyle(() => ({ opacity: hint.value }));

  // Одноразовый пульс кольца пилюли «Подробнее». Ровно один раз на холодный старт, на первой же
  // активной карточке, с задержкой — чтобы движение попало на уже прочитанную карточку, а не
  // смешалось с её появлением. Reduced motion: без пульса (и флаг не жжём — вернуть нечего).
  //
  // Задержка — НАСТОЯЩИЙ таймер, а не `withDelay`, и флаг сгорает внутри него. С `withDelay`
  // единственный на весь холодный старт хинт сжигался в момент запуска: свайпнула карточку за
  // те же 900 мс — анимация уехала вместе с ней, флаг остался взведён, и пилюлю никто не показал
  // уже никогда. Таймер снимается на размонтировании, поэтому «не показали» = «не потратили».
  const reduceMotion = useReducedMotion();
  const handlePulse = useSharedValue(1);
  useEffect(() => {
    if (!active || handleHintShown || reduceMotion) return;
    const easing = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
    const timer = setTimeout(() => {
      handleHintShown = true;
      handlePulse.value = withSequence(
        withTiming(1.06, { duration: dur.d2 / 2, easing }),
        withTiming(1, { duration: dur.d2 / 2, easing }),
      );
    }, HANDLE_HINT_DELAY_MS);
    return () => clearTimeout(timer);
  }, [active, reduceMotion, handlePulse]);
  const handleStyle = useAnimatedStyle(() => ({ transform: [{ scale: handlePulse.value }] }));

  // Два экрана карточки в одном клипе, слайд по ширине карточки. Второй экран до первого layout'а
  // стоит далеко справа, чтобы не мелькнуть поверх фото.
  const cardW = useSharedValue(0);
  const slide = useSharedValue(0);
  useEffect(() => {
    slide.value = withTiming(infoOpen ? 1 : 0, {
      duration: INFO_SLIDE_MS,
      easing: Easing.out(Easing.cubic),
      reduceMotion: ReduceMotion.System,
    });
  }, [infoOpen, slide]);
  const photoPageStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: -cardW.value * slide.value }],
  }));
  const infoPageStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: cardW.value > 0 ? cardW.value * (1 - slide.value) : 10000 }],
  }));

  // Фото и подсказки — одни и те же узлы для обеих раскладок карточки: меняется только рамка
  // вокруг них, а не то, как грузится и зумится кадр.
  const photoNode = photo ? (
    // Пинч-зум «как на карте» (owner): peek-зум внутри окна карточки, отпустил — назад.
    <PinchZoom style={styles.photo} onZoom={onZoom}>
      {/* 28.09: квадратный кадр товара вписан целиком (`cardPhotoFit`), поля — фон карточки. */}
      {/* D-64 perf: blurhash — мгновенный размытый кадр до скачивания; активная карточка
          качается с приоритетом (сосед в деке подождёт). */}
      <Img
        uri={photo}
        style={StyleSheet.absoluteFill}
        contentFit={fit}
        // B-82: ключ вещи/товара, БЕЗ номера кадра. С номером expo-image на каждом тапе стирал
        // вьюху (ios/ImageView.swift:66, android/…Wrapper.kt:149) — кадр гас в фон карточки,
        // и оттуда новый проявлялся за transition 180 мс. Это и было моргание. Подробности
        // и почему TryOnSheet поступает наоборот — в lib/photoPager.
        recyclingKey={photoRecyclingKey(subjectId, subjectVariant)}
        blurhash={blurhashes?.[idx] ?? null}
        priority={active ? 'high' : 'normal'}
        // D-0.20: под флагом кроп сверху (`top`): студийные пэкшоты держат голову у верхнего
        // края, для вещей Даром это тоже безопасно. Без флага `undefined` — центр, как сегодня.
        contentPosition={photoPosition}
      />
    </PinchZoom>
  ) : (
    <View style={[styles.photo, styles.photoEmpty]} />
  );
  // Скрима нет (owner, 2026-07-15): фото чистое. Читаемость текста держит text-shadow.
  const hintNode =
    count > 1 ? (
      <Animated.View pointerEvents="none" style={[styles.hint, hintStyle]}>
        <Ionicons name="chevron-back" size={30} color="rgba(255,255,255,0.82)" />
        <Ionicons name="chevron-forward" size={30} color="rgba(255,255,255,0.82)" />
      </Animated.View>
    ) : null;

  return (
    <View
      style={styles.card}
      onLayout={(e) => {
        const { width: w, height: h } = e.nativeEvent.layout;
        cardW.value = w;
        const prev = lastSize.current;
        lastSize.current = { w, h };
        if (prev && (Math.abs(prev.w - w) >= 0.5 || Math.abs(prev.h - h) >= 0.5)) {
          if (resizeTimer.current) clearTimeout(resizeTimer.current);
          resizeTimer.current = setTimeout(() => {
            resizeTimer.current = null;
            setResizeEpoch((n) => n + 1);
          }, RESIZE_SETTLE_MS);
        }
      }}
    >
      <Animated.View style={[StyleSheet.absoluteFill, photoPageStyle]}>
        {FEED_CARD_POLAROID && item ? (
          // «Полароид» (lib/feedCard.ts): фото внутри рамки, под ним белая полоса. Сама
          // фотография и подсказки — те же узлы, что и в прежней раскладке, ниже. Копия
          // знает только вещь: товар всегда идёт классической одеждой.
          <CardChromePolaroid
            item={item}
            photoIndex={idx}
            handleStyle={handleStyle}
            onOwnerFrame={onOwnerFrame}
            onInfoLayout={onInfoLayout}
          >
            {photoNode}
            {hintNode}
          </CardChromePolaroid>
        ) : (
          <>
            {photoNode}
            {hintNode}
            <CardChrome
              {...subject}
              photoIndex={idx}
              handleStyle={handleStyle}
              onOwnerFrame={onOwnerFrame}
              onStoreFrame={onStoreFrame}
              onInfoLayout={onInfoLayout}
              anonymous={props.anonymous}
            />
          </>
        )}
      </Animated.View>
      {item ? (
        <Animated.View style={[StyleSheet.absoluteFill, infoPageStyle]}>
          <CardInfoPage
            item={item}
            visible={infoOpen}
            onBackPillFrame={onBackPillFrame}
            onOwnerRowFrame={onOwnerRowFrame}
          />
        </Animated.View>
      ) : null}
    </View>
  );
}

// B-55: ленивый require — `PickupZoneMap` статически тянет react-native-yamap-plus, чей barrel
// роняет Expo Go на импорте. Тот же приём, что в `FavoriteDetailSheet`.
const PickupZoneMap: typeof import('../favorites/PickupZoneMap').PickupZoneMap | null = MAPS_ENABLED
  ? // eslint-disable-next-line @typescript-eslint/no-require-imports
    require('../favorites/PickupZoneMap').PickupZoneMap
  : null;
/** Мини-карта на втором экране карточки: 150, дважды +15 % (owner 2026-09-11). */
const INFO_MAP_H = 198;

type FullState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'ready'; full: Item }
  | { status: 'failed' };

/**
 * Второй экран карточки: вся информация без фото. Описания и точки самовывоза в `FeedItem` нет —
 * полная вещь подтягивается один раз при первом показе экрана. Тап-зоны деки две — пилюля
 * «‹ Фото» и ряд хозяйки (→ её профиль), их фреймы (в координатах карточки) уезжают деке.
 * Мини-карта сама по себе глухая (`interactiveDisabled`), поэтому свайп колоды поверх неё
 * работает; тап по ней открывает большую карту, как в избранном.
 */
function CardInfoPage({
  item,
  visible,
  onBackPillFrame,
  onOwnerRowFrame,
}: {
  item: FeedItem;
  visible: boolean;
  onBackPillFrame?: (frame: Frame) => void;
  onOwnerRowFrame?: (frame: Frame) => void;
}) {
  const [loaded, setLoaded] = useState<FullState>({ status: 'idle' });
  const requested = useRef(false);
  const mounted = useRef(true);
  useEffect(
    () => () => {
      mounted.current = false;
    },
    [],
  );
  useEffect(() => {
    if (!visible || requested.current) return;
    requested.current = true;
    setLoaded({ status: 'loading' });
    getItem(item.id)
      .then((full) => {
        if (mounted.current) setLoaded({ status: 'ready', full });
      })
      .catch(() => {
        if (mounted.current) setLoaded({ status: 'failed' });
      });
  }, [visible, item.id]);

  const facts = [
    item.category_name,
    sizeChipLabel(item.size ?? null),
    item.condition ? conditionLabel[item.condition] : null,
  ].filter((v): v is string => v != null);
  const hasOwner = item.owner_id != null && !!item.owner_name;
  const full = loaded.status === 'ready' ? loaded.full : null;
  const descText = full?.description?.trim() ?? '';
  const zone =
    PickupZoneMap &&
    full?.has_precise_location &&
    full.approx_lat != null &&
    full.approx_lon != null
      ? { lat: full.approx_lat, lon: full.approx_lon, radius: full.approx_radius_m ?? 400 }
      : null;

  return (
    <View style={styles.infoPage}>
      <View style={styles.infoTop}>
        <View
          style={styles.backPill}
          accessibilityRole="button"
          accessibilityLabel="К фото"
          onLayout={(e) => {
            const { x, y, width: w, height: h } = e.nativeEvent.layout;
            // Ряд — первый ребёнок страницы с полем INFO_PAD, поэтому координаты складываются.
            onBackPillFrame?.({ x: INFO_PAD + x, y: INFO_PAD + y, w, h });
          }}
        >
          <Ionicons name="chevron-back" size={HANDLE_CHEVRON} color={color.ink} />
          <Text style={styles.backText} numberOfLines={1}>
            Фото
          </Text>
        </View>
        <View style={chromeStyles.pointsPill}>
          <Text style={chromeStyles.pointsText} numberOfLines={1}>
            {pointsLabel(item.price_points)}
          </Text>
        </View>
      </View>
      {/* Полное название: на второй странице места хватает, обрезать нечем (owner 2026-09-14);
          в полосе полароида оно по-прежнему до двух строк. */}
      <Text style={styles.infoTitle}>{item.title}</Text>
      {hasOwner ? (
        <View
          style={styles.ownerRow}
          accessibilityRole="button"
          accessibilityLabel="Профиль отдающего"
          onLayout={(e) => {
            // Прямой ребёнок страницы: layout уже включает её поле.
            const { x, y, width: w, height: h } = e.nativeEvent.layout;
            onOwnerRowFrame?.({ x, y, w, h });
          }}
        >
          <OwnerAvatar item={item} size={40} />
          <View style={styles.ownerText}>
            <Text style={styles.ownerName} numberOfLines={1}>
              {item.owner_name}
            </Text>
            <Text style={styles.ownerSub} numberOfLines={1}>
              {item.distance_bucket === 'neighbor'
                ? `${distanceLabel.neighbor} · Профиль отдающего`
                : 'Профиль отдающего'}
            </Text>
          </View>
          <Ionicons name="chevron-forward" size={20} color={color.muted} />
        </View>
      ) : null}
      {facts.length > 0 ? (
        <View style={styles.chips}>
          {facts.map((label) => (
            <View key={label} style={styles.chip}>
              <Text style={styles.chipText}>{label}</Text>
            </View>
          ))}
        </View>
      ) : null}
      <ItemDefects flags={item.defect_flags} note={item.condition_note ?? null} />
      {/* Карта — до описания: экран невысокий, длинное описание обрезается низом карточки, а карту
          владелец хочет видеть (2026-09-11). Плейсхолдер точного размера стоит, пока вещь грузится. */}
      {PickupZoneMap && (loaded.status !== 'ready' || zone) ? (
        <View style={styles.mapSlot}>
          {zone ? (
            <PickupZoneMap
              approxLat={zone.lat}
              approxLon={zone.lon}
              radiusM={zone.radius}
              height={INFO_MAP_H}
            />
          ) : null}
        </View>
      ) : null}
      {loaded.status === 'loading' || loaded.status === 'idle' ? (
        <View style={styles.descSkeleton}>
          <Skeleton height={14} />
          <Skeleton height={14} width="72%" />
        </View>
      ) : loaded.status === 'failed' ? (
        <Text style={styles.descFailed}>Описание не загрузилось</Text>
      ) : descText ? (
        <Text style={styles.desc} numberOfLines={4}>
          {descText}
        </Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    flex: 1,
    borderRadius: radius.xl,
    overflow: 'hidden',
    backgroundColor: color.surface,
    ...shadow.float,
    // Android: без тени. Elevation рисует серую тень, и у задней карточки (сдвинута вниз на
    // 12) она вылезала серой полосой под белой полосой полароида (owner 2026-09-14, реальное
    // устройство). Белый полароид на розовой бумаге читается и без тени; iOS оставляет розовую.
    ...(Platform.OS === 'android' ? { elevation: 0 } : null),
  },
  photo: { flex: 1 },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  hint: {
    position: 'absolute',
    top: 0,
    bottom: 0,
    left: 0,
    right: 0,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 18,
  },
  // Второй экран карточки.
  infoPage: { flex: 1, backgroundColor: color.surface, padding: INFO_PAD, gap: 14 },
  infoTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  backPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
    height: HANDLE_H,
    paddingLeft: 6,
    paddingRight: 12,
    borderRadius: radius.pill,
    borderWidth: 1.5,
    borderColor: 'rgba(39,33,40,0.85)',
  },
  backText: { fontFamily: font.semibold, fontSize: 12, color: color.ink },
  infoTitle: { fontFamily: font.bold, fontSize: 22, lineHeight: 28, color: color.ink },
  ownerRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  ownerText: { flex: 1 },
  ownerName: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  ownerSub: { fontFamily: font.regular, fontSize: 13, color: color.muted, marginTop: 1 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingVertical: 5,
    paddingHorizontal: 12,
  },
  chipText: { color: color.ink, fontFamily: font.semibold, fontSize: 13 },
  mapSlot: {
    height: INFO_MAP_H,
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  desc: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.ink },
  descFailed: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  descSkeleton: { gap: 8 },
});
