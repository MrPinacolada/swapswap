import { Ionicons } from '@expo/vector-icons';
import { useCallback, useMemo, useRef } from 'react';
import { Image, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';
import Animated from 'react-native-reanimated';
import type { AnimatedStyle } from 'react-native-reanimated';

import type { BandTheme } from '../../lib/bandLuma';
import { pointsLabel } from '../../lib/format';
import type { GlassPicture } from '../../lib/glassBand';
import { cardBand, glassPlan } from '../../lib/glassBand';
import { conditionLabel, defectChips, distanceLabel, sizeChipLabel } from '../../lib/itemText';
import { CARD_CHIP_MAX_FONT_SCALE, windowFit } from '../../lib/narrowLayout';
import { photoRecyclingKey } from '../../lib/photoPager';
import {
  priceLabel,
  productBlurhashes,
  productPhotoCount,
  productPicture,
  sizesChipLabel,
  STORE_CHIP_LOGO,
  STORE_CHIP_LOGO_RADIUS,
  storeInitial,
} from '../../lib/shopCard';
import { SHOP_FEED } from '../../lib/shopFeed';
import { canTryOnGroup } from '../../lib/tryon';
import { color, font, radius } from '../../theme';
import type { FeedItem } from '../../types/item';
import type { ShopProductCard, ShopStoreBrief } from '../../types/shop';
import { Img } from '../ui/Img';
import { GlassBand } from './GlassBand';
import { PhotoDashes } from './PhotoDashes';
import { TryOnBadge } from './TryOnBadge';

/** Высота пилюли «Подробнее». Экспортируется: второй экран карточки строит свою пилюлю «‹ Фото»
 *  под ту же метрику. */
export const HANDLE_H = 32;
/** Горизонтальный отступ инфо-блока внутри карточки. */
export const CARD_INFO_PAD = 18;
/** Размер шеврона внутри пилюли «Подробнее» и её горизонтальный отступ. */
export const HANDLE_CHEVRON = 12;
export const HANDLE_PAD_X = 10;
/** Аватар в чипе владелицы. */
export const OWNER_CHIP_AVATAR = 20;
/** Виньетка под инфо-полосой (owner 2026-09-15, «примерим вариант 2»): затемнение к нижнему краю
 *  кадра, PNG 2×128, растянутый на нижние VIGNETTE_H карточки. Чёрный с альфой: плато 0,66 на
 *  нижних 120 pt (там лежат название и чипы, полоса стоит на 46 над низом), выше спад к нулю по
 *  кривой 1,4, верхняя кромка невидима. Градиентного модуля в сборке нет, картинка едет по OTA.
 *  Под ней полоса всегда в тёмной теме: белый текст, чипы 22 % белого.
 *  Под флагом SHOP_FEED (D-0.20) виньетку сменяет стекло `GlassBand` (`lib/glassBand`); без
 *  флага всё ниже остаётся как есть. */
const VIGNETTE = require('../../assets/card-vignette.png') as number;
const VIGNETTE_H = 290;

/**
 * Что на карточке (D-0.20, одна карточка на три ленты): вещь Даром, как сегодня, или товар
 * магазина. `kind` можно не писать для вещи — все существующие вызовы `item={item}` остаются как
 * есть; товар обязан прийти с `kind="product"`. Экран ленты пока отдаёт только вещи, товары
 * подключает следующая линия (SHOP_FEED).
 */
export type CardSubjectProps =
  | { kind?: 'item'; item: FeedItem; product?: undefined }
  | { kind: 'product'; product: ShopProductCard; item?: undefined };

/** Всё, что одежда карточки знает о своём предмете, в одной форме для вещи и товара. Кадр для
 *  стекла (серверная полоса и blurhash) сюда не входит: он берётся из пропсов напрямую, чтобы
 *  мемо плана стекла зависело от неизменяемых значений, а не от этого объекта. */
interface ChromeSubject {
  title: string;
  /** Ключ ресайкла полосы: по предмету, без номера кадра (B-82). */
  recyclingKey: string;
  pill: { kind: 'points' | 'price'; label: string };
  /** Подпись ручки «Подробнее» скринридеру: «о вещи» / «о товаре». */
  handleLabel: string;
  /** Чип хозяйки (вещь) — нужен весь `FeedItem` ради `OwnerAvatar`. */
  owner: FeedItem | null;
  /** Чип магазина (товар). */
  store: ShopStoreBrief | null;
  facts: string[];
  /** Размеры в наличии «S · M · L» (товар с `has_sizes`). */
  sizes: string | null;
  defects: string[];
  hasTryOn: boolean;
}

function itemSubject(item: FeedItem): ChromeSubject {
  // Незнакомые теги выпадают внутри `defectChips` — клиент переживает вокабуляр, о котором ещё не
  // слышал (бэк ездит независимо, магазина нет).
  const defects = defectChips(item.defect_flags);
  // B-80: решение «показывать ли размер» живёт в lib/itemText — им же пользуются обе шторки вещи.
  const sizeLabel = sizeChipLabel(item.size);
  const conditionText = item.condition ? conditionLabel[item.condition] : null;
  const neighborText =
    item.distance_bucket === 'neighbor' ? distanceLabel[item.distance_bucket] : null;
  return {
    title: item.title,
    recyclingKey: photoRecyclingKey(item.id),
    pill: { kind: 'points', label: pointsLabel(item.price_points) },
    handleLabel: 'Подробнее о вещи',
    owner: item.owner_name && item.owner_id ? item : null,
    store: null,
    facts: [sizeLabel, conditionText, neighborText].filter((v): v is string => v != null),
    sizes: null,
    defects,
    hasTryOn: canTryOnGroup(item.group_key),
  };
}

function productSubject(product: ShopProductCard): ChromeSubject {
  return {
    title: product.title,
    recyclingKey: photoRecyclingKey(product.id, 'shop'),
    // Только финальная цена, графитом (D-0.25): зачёркнутой в контракте карточки нет.
    pill: { kind: 'price', label: priceLabel(product) },
    handleLabel: 'Подробнее о товаре',
    owner: null,
    store: product.store,
    facts: [],
    sizes: sizesChipLabel(product),
    // У товара изъянов не бывает: это не б/у.
    defects: [],
    hasTryOn: canTryOnGroup(product.group_key),
  };
}

type Props = CardSubjectProps & {
  /** Active photo (Tinder tap-nav, driven by the deck's tap gesture). */
  photoIndex?: number;
  /** Тема подписи по blurhash'у кадра (её считает дека). Под виньеткой полоса всегда тёмная, поэтому
      сейчас не читается; проп оставлен: дека считает его одним мемо с тоном верха (`tone`). */
  bandTheme: BandTheme;
  /** Тон ВЕРХА кадра (те же 16 % высоты, что накрывают чёрточки и «Примерить»). */
  tone?: BandTheme;
  /** Тон правых 30 % полосы под пилюлей «Подробнее»: как `bandTheme`, под виньеткой не читается. */
  pillTone?: BandTheme;
  /** Пульс ручки на карточке (одноразовый хинт). */
  handleStyle?: AnimatedStyle<StyleProp<ViewStyle>>;
  /** Play-P0: фрейм чипа владелицы в координатах карточки — деке для тап-зоны. */
  onOwnerFrame?: (frame: { x: number; y: number; w: number; h: number }) => void;
  /** SHOP_FEED: фрейм чипа магазина (товар) в координатах карточки — деке для тап-зоны «в
      магазин». Тот же приём, что у чипа владелицы: `Pressable` внутри карточки дрался бы со
      свайпом, поэтому чип только меряется, а тап ловит жест деки по фрейму. */
  onStoreFrame?: (frame: { x: number; y: number; w: number; h: number }) => void;
  /** Фрейм всего инфо-блока в координатах карточки — тап по нему открывает второй экран. */
  onInfoLayout?: (frame: { x: number; y: number; w: number; h: number }) => void;
};

/**
 * «Одежда» карточки поверх фотографии: чёрточки кадров, ряд баллов и примерки, нижняя инфо-полоса
 * с названием, ручкой «Подробнее», чипами владелицы и фактов и чипами изъянов.
 *
 * Отдельный компонент, потому что карточка — это два экрана (`SwipeCard`): фото с одеждой и
 * информация без фото; одежда первого экрана живёт своим файлом, чтобы `SwipeCard` остался про
 * фотографию, жесты и слайд между экранами.
 *
 * Компонент ЧИСТО ПРЕЗЕНТАЦИОННЫЙ: ни жестов, ни `Pressable` (тап по полосе ловит жест деки —
 * `Pressable` внутри карточки дрался бы со свайпом), ни состояния.
 *
 * SHOP_FEED (D-0.20): одна карточка на три ленты. Товар от вещи отличают пилюля (цена графитом /
 * баллы розой) и чип (магазин / хозяйка); у товара ещё чип размеров в наличии. Под инфо-полосой
 * вместо виньетки стекло (`GlassBand`, `lib/glassBand`).
 */
export function CardChrome(props: Props) {
  const { photoIndex = 0, tone = 'dark', handleStyle, onOwnerFrame, onStoreFrame, onInfoLayout } = props;
  // M-04: чипы верхней полосы (баллы слева, «Примерить» справа) — ОДИН ряд, а не два независимых
  // абсолюта: раньше каждая пилюля знала только свой край и в узком окне они наезжали.
  const { width } = useWindowDimensions();
  const fit = windowFit(width);
  const count = props.kind === 'product' ? productPhotoCount(props.product) : props.item.photos.length;
  const idx = Math.min(Math.max(photoIndex, 0), Math.max(count - 1, 0));
  const subject = props.kind === 'product' ? productSubject(props.product) : itemSubject(props.item);
  const { facts, defects, hasTryOn } = subject;

  // Кадр для стекла: серверная полоса (только у товара, `pictures_meta[idx]`) и blurhash текущего
  // кадра. Из пропсов напрямую, а не из `subject`: мемо ниже обязано зависеть от неизменяемых
  // значений (`productPicture` отдаёт ту же ссылку при том же индексе).
  const picture: GlassPicture | null =
    props.kind === 'product' ? productPicture(props.product, idx) : null;
  const blurhash =
    props.kind === 'product'
      ? (productBlurhashes(props.product)[idx] ?? null)
      : (props.item.photo_blurhashes?.[idx] ?? null);
  // Стекло (SHOP_FEED): режим полосы, цвет заливки и тема текста по blurhash'у ТЕКУЩЕГО кадра.
  // Мемо по кадру: рендер карточки идёт и от драга соседа, декод хэша на него ехать не должен.
  const glass = useMemo(() => glassPlan(picture, blurhash), [picture, blurhash]);

  // Тема полосы. Без флага — под виньеткой низ кадра всегда тёмный, поэтому тема одна, тёмная, и
  // для полосы, и для пилюли. Под стеклом (10 % скрима) низ кадра остаётся таким, какой он есть:
  // белое на белом пэкшоте нечитаемо, поэтому тема снова по яркости кадра — области полосы — и
  // по-прежнему разными ссылками для полосы и пилюли (`lib/glassBand.glassPlan`).
  const band = SHOP_FEED ? BAND[glass.theme] : BAND.dark;
  const pill = SHOP_FEED ? BAND[glass.pillTheme] : BAND.dark;

  // Первый чип ряда (владелица у вещи, магазин у товара): складываем три onLayout'а
  // (info → row → chip) в фрейм относительно карточки. Чип в ряду один из двух — общий ref, а
  // наружу уходит по своему пропу: деке вещи нужен `onOwnerFrame`, деке Shop — `onStoreFrame`.
  const infoY = useRef(0);
  const rowXY = useRef({ x: 0, y: 0 });
  const chipFrame = useRef({ x: 0, y: 0, w: 0, h: 0 });
  const reportChipFrame = useCallback(() => {
    const report = props.kind === 'product' ? onStoreFrame : onOwnerFrame;
    const c = chipFrame.current;
    if (!report || c.w === 0) return;
    report({
      x: rowXY.current.x + c.x,
      y: infoY.current + rowXY.current.y + c.y,
      w: c.w,
      h: c.h,
    });
  }, [props.kind, onOwnerFrame, onStoreFrame]);

  return (
    <>
      <PhotoDashes count={count} index={idx} tone={tone} />
      {/* Верхняя полоса карточки: баллы слева, «Примерить» справа. `space-between` делает
          наложение невозможным, а не просто редким; координаты те же — top 22, поля из windowFit. */}
      <View
        style={[styles.chipRow, { left: fit.cardChipInset, right: fit.cardChipInset }]}
        pointerEvents="none"
      >
        {/* Пилюля: баллы розой у вещи, цена графитом у товара (материал «настоящие деньги»,
            обход §7). Метрики одни, отличается только заливка; текст белый на обеих. */}
        <View style={[styles.pointsPill, subject.pill.kind === 'price' && styles.pricePill]}>
          <Text
            style={styles.pointsText}
            numberOfLines={1}
            maxFontSizeMultiplier={CARD_CHIP_MAX_FONT_SCALE}
          >
            {subject.pill.label}
          </Text>
        </View>
        {/* D-46: try-on affordance on fit-relevant groups. Visual only — тап ловит жест деки. */}
        {hasTryOn ? <TryOnBadge compact={fit.tryOnCompact} tone={tone} /> : null}
      </View>

      {cardBand() === 'glass' ? (
        // D-0.20: фото под тёмным стеклом. Один `expo-image`, без blur-вью; тапы не ловит.
        <GlassBand picture={picture} blurhash={blurhash} recyclingKey={subject.recyclingKey} />
      ) : (
        <Image source={VIGNETTE} style={styles.vignette} resizeMode="stretch" accessible={false} />
      )}
      <View
        style={styles.info}
        onLayout={(e) => {
          const { x, y, width: w, height: h } = e.nativeEvent.layout;
          infoY.current = y;
          reportChipFrame();
          // info — прямой ребёнок карточки и позиционирован абсолютом внутри неё, поэтому его
          // layout уже в координатах карточки: складывать ничего не нужно.
          onInfoLayout?.({ x, y, w, h });
        }}
      >
        {/* Название и ручка — один ряд. Ужимается ТОЛЬКО название: обрезанная ручка перестаёт
            быть аффордансом, а обрезанное название остаётся названием. */}
        <View style={styles.titleRow}>
          {/* Две строки, а не одна (симулятор 2026-09-10): даже с компактной пилюлей название в
              18 знаков не помещалось. Полоса прибита к низу карточки абсолютом, поэтому вторая
              строка растит её ВВЕРХ — ничего под ней не двигается. */}
          <Text style={[styles.title, band.title]} numberOfLines={2}>
            {subject.title}
          </Text>
          {/* Visual only: тап ловит жест деки по фрейму инфо-блока (как у чипа владелицы и
              «Примерить») — иначе Pressable внутри карточки дрался бы со свайпом. */}
          <Animated.View
            style={[styles.handle, pill.handle, handleStyle]}
            accessibilityRole="button"
            accessibilityLabel={subject.handleLabel}
          >
            <Text style={[styles.handleText, pill.handleText]} numberOfLines={1}>
              Подробнее
            </Text>
            <Ionicons name="chevron-forward" size={HANDLE_CHEVRON} color={pill.handleFg} />
          </Animated.View>
        </View>
        <View
          style={styles.row}
          onLayout={(e) => {
            rowXY.current = { x: e.nativeEvent.layout.x, y: e.nativeEvent.layout.y };
            reportChipFrame();
          }}
        >
          {/* Play-P0 (UGC): владелица → её публичный профиль (жалоба/блок там). Первый чип
              общего ряда. Скрытые профили (#41) приходят без owner_* — чипа нет. */}
          {subject.owner ? (
            <View
              style={styles.ownerChip}
              onLayout={(e) => {
                const { x, y, width: w, height: h } = e.nativeEvent.layout;
                chipFrame.current = { x, y, w, h };
                reportChipFrame();
              }}
            >
              <OwnerAvatar item={subject.owner} />
              <Text style={styles.ownerName} numberOfLines={1}>
                {subject.owner.owner_name}
              </Text>
            </View>
          ) : null}
          {/* Товар: чип магазина на месте хозяйки — та же белая пилюля, квадратный логотип 20
              (обход §7, кадр 24). Фрейм уезжает деке тем же `onOwnerFrame`: тап → экран магазина. */}
          {subject.store ? (
            <View
              style={styles.ownerChip}
              onLayout={(e) => {
                const { x, y, width: w, height: h } = e.nativeEvent.layout;
                chipFrame.current = { x, y, w, h };
                reportChipFrame();
              }}
            >
              <StoreLogo store={subject.store} />
              <Text style={styles.ownerName} numberOfLines={1}>
                {subject.store.name}
              </Text>
            </View>
          ) : null}
          {facts.map((label) => (
            <View key={label} style={[styles.chip, band.chip]}>
              <Text style={[styles.chipText, band.chipText]}>{label}</Text>
            </View>
          ))}
          {/* Размеры в наличии «S · M · L» (только `has_sizes`). Единственный чип ряда, который
              может не влезть целиком: ужимается с многоточием, а не рвёт ряд. */}
          {subject.sizes ? (
            <View style={[styles.chip, styles.sizesChip, band.chip]}>
              <Text style={[styles.chipText, styles.sizesText, band.chipText]} numberOfLines={1}>
                {subject.sizes}
              </Text>
            </View>
          ) : null}
        </View>
        {/* B-05/B-84 «изъяны до решения»: neuro-теги остаются на ЗАКРЫТОЙ карточке — это
            политика, и владелец её не отменял. Заметка хозяйки (`condition_note`) отсюда ушла на
            второй экран карточки: закрытая карточка тише. */}
        {defects.length > 0 ? (
          <View style={styles.row}>
            {defects.map((label) => (
              <View key={label} style={[styles.defectChip, band.defectChip]}>
                <Text style={[styles.defectText, band.defectText]}>{label}</Text>
              </View>
            ))}
          </View>
        ) : null}
      </View>
    </>
  );
}

/** Аватар чипа владелицы. Тот же `recyclingKey`, что у ряда владелицы на втором экране: один
 *  битмап. */
export function OwnerAvatar({ item, size = OWNER_CHIP_AVATAR }: { item: FeedItem; size?: number }) {
  const dim = { width: size, height: size, borderRadius: size / 2 };
  if (item.owner_avatar_url) {
    return (
      <Img
        uri={item.owner_avatar_url}
        style={[styles.ownerAvatar, dim]}
        recyclingKey={`owner-${item.owner_id}`}
      />
    );
  }
  return (
    <View style={[styles.ownerAvatar, styles.ownerAvatarEmpty, dim]}>
      <Text style={[styles.ownerInitial, { fontSize: Math.round(size * 0.55) }]}>
        {(item.owner_name ?? '?').slice(0, 1).toUpperCase()}
      </Text>
    </View>
  );
}

/** Логотип магазина в чипе товара: квадрат 20 со скруглением 6 (не круг: магазин это не человек,
 *  обход §7). Без `logo_url` — чернильный квадрат с первой буквой имени. */
export function StoreLogo({ store, size = STORE_CHIP_LOGO }: { store: ShopStoreBrief; size?: number }) {
  const dim = { width: size, height: size, borderRadius: STORE_CHIP_LOGO_RADIUS };
  if (store.logo_url) {
    return (
      <Img uri={store.logo_url} style={[styles.storeLogo, dim]} recyclingKey={`store-${store.id}`} />
    );
  }
  return (
    <View style={[styles.storeLogo, styles.storeLogoEmpty, dim]}>
      <Text style={[styles.storeInitial, { fontSize: Math.round(size * 0.5) }]}>
        {storeInitial(store.name)}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  // Ряд верхних чипов. `left`/`right` приходят из windowFit — в норме те же 14, что стояли
  // раньше у каждой пилюли по отдельности.
  chipRow: {
    position: 'absolute',
    top: 22,
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: 8,
    zIndex: 3,
  },
  pointsPill: {
    // B-32: deep-rose «Баллы» brand colour so the requested WHITE text reads (≈6:1 AA/AAA); white on
    // the medium accent was only ~3.2:1 (fails AA for this size).
    backgroundColor: color.primaryDeep,
    borderRadius: radius.pill,
    // Поля НЕ симметричные (owner 2026-09-16, «текст не по центру чипа»): у Golos подъём строки
    // заметно больше спуска, и строчный текст в чипе с равными полями сидит на ~1,5 pt ниже
    // середины (замер по скриншоту: «р. 44» и «с историей»). Полтора пункта сверху переносим вниз,
    // высота чипа та же. То же у чипов фактов и изъянов ниже; `includeFontPadding: false` на
    // тексте, чтобы Android не добавлял к подъёму ещё и свои поля строки.
    paddingTop: 5.5,
    paddingBottom: 8.5,
    paddingHorizontal: 14,
    // Если места всё же не хватит, ужимается ЭТА пилюля: число баллов с многоточием остаётся
    // читаемым фактом, а обрезанная иконка примерки перестаёт быть аффордансом.
    flexShrink: 1,
  },
  pointsText: {
    color: color.white,
    fontFamily: font.bold,
    fontSize: 14,
    includeFontPadding: false,
  },
  // Цена товара: графит primary-кнопки (DESIGN.md: «чёрный/графит = действие», материал «настоящие
  // деньги», обход §7), не бренд-роза баллов. Белый текст на #232323 ≈ 16:1.
  pricePill: { backgroundColor: color.btnBg },
  // Владелица: первый чип в общем ряду, та же высота 28px, но НЕ тот же материал — сплошной белый
  // с тёмным текстом (owner-правка 2026-07-16: полупрозрачный сливался с чипами категорий).
  ownerChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    backgroundColor: 'rgba(255,255,255,0.94)',
    borderRadius: radius.pill,
    paddingVertical: 4,
    paddingLeft: 4,
    paddingRight: 12,
    maxWidth: 150,
    flexShrink: 1,
  },
  ownerAvatar: {
    width: OWNER_CHIP_AVATAR,
    height: OWNER_CHIP_AVATAR,
    borderRadius: OWNER_CHIP_AVATAR / 2,
    borderWidth: 1,
    borderColor: 'rgba(39,33,40,0.12)',
  },
  ownerAvatarEmpty: {
    backgroundColor: color.primarySoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ownerInitial: { color: color.white, fontSize: 11, fontFamily: font.bold },
  ownerName: { color: color.ink, fontSize: 13, fontFamily: font.semibold, flexShrink: 1 },
  // Логотип магазина: квадрат со скруглением 6 вместо круга аватара; буква на чернилах.
  storeLogo: {
    width: STORE_CHIP_LOGO,
    height: STORE_CHIP_LOGO,
    borderRadius: STORE_CHIP_LOGO_RADIUS,
    backgroundColor: color.surfaceSunk,
  },
  storeLogoEmpty: { backgroundColor: color.ink, alignItems: 'center', justifyContent: 'center' },
  storeInitial: { color: color.white, fontSize: 10, fontFamily: font.bold, includeFontPadding: false },
  // Растянутая маска: ширина карточки, нижние VIGNETTE_H. Скругление углов даёт сама карточка.
  vignette: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    // `width: 100%`, а не только left/right: у Image есть свой размер (2 px), и Yoga берёт его.
    width: '100%',
    height: VIGNETTE_H,
    pointerEvents: 'none',
  },
  info: {
    position: 'absolute',
    left: 0,
    right: 0,
    // Sits just above the ~34px the straddling buttons overlap onto the card's bottom edge.
    bottom: 46,
    paddingHorizontal: CARD_INFO_PAD,
    // 12, а не 10: с двухстрочным названием прежний зазор слипался с рядом чипов. Полоса прибита
    // к низу карточки, поэтому лишние 2 px растят её ВВЕРХ — ничего под ней не двигается.
    gap: 12,
  },
  // Название + ручка в одном ряду. Зазор между ними горизонтальный, его двухстрочность не
  // касается — остаётся 10.
  titleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 10,
  },
  // Тень вместо скрима: на тёмных фото не видна, на светлых не даёт заголовку раствориться.
  //
  // 20, а не 22 (симулятор 2026-09-10): в паре с ручкой на 22 обрезалось КАЖДОЕ название сида —
  // «Джинсы тёмно-синие» превращались в «Джинсы тёмно-…». Название вещи это первое, что читают на
  // карточке; кегль здесь дешевле многоточия.
  // `flexShrink: 1` + `minWidth: 0` вместо `flex: 1`: ужимается ТОЛЬКО заголовок, пилюля со своим
  // текстом не сжимается никогда.
  title: { flexShrink: 1, minWidth: 0, fontFamily: font.bold, fontSize: 20, lineHeight: 25 },
  // Ручка сознательно компактная: она делит строку с названием и в полном кегле съедала треть
  // ряда. Тап-таргет от этого не страдает — жест ловит ВСЮ полосу, а не пилюлю.
  handle: {
    flexShrink: 0,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
    height: HANDLE_H,
    paddingHorizontal: HANDLE_PAD_X,
    borderRadius: radius.pill,
    borderWidth: 1.5,
  },
  // Текст пилюли тоже НЕ сжимается: это он резался в «Подробне ›».
  handleText: { flexShrink: 0, fontFamily: font.semibold, fontSize: 12 },
  row: { flexDirection: 'row', gap: 8 },
  // Поля 3,5/6,5 и 3/5 вместо 5/5 и 4/4: см. комментарий у `pointsPill`, сумма прежняя.
  chip: { borderRadius: radius.pill, paddingTop: 3.5, paddingBottom: 6.5, paddingHorizontal: 12 },
  chipText: { fontSize: 13, fontFamily: font.semibold, includeFontPadding: false },
  // Размеры: чип ужимается (длинный список «XS · S · M · L · XL» на 390 не влезает целиком),
  // трекинг 0,5 (обход: `.ch.sizes{letter-spacing:.04em}`) отделяет буквы от точек.
  sizesChip: { flexShrink: 1, minWidth: 0 },
  sizesText: { letterSpacing: 0.5, flexShrink: 1 },
  defectChip: { borderRadius: radius.pill, paddingTop: 3, paddingBottom: 5, paddingHorizontal: 11 },
  defectText: { fontSize: 12, fontFamily: font.medium, includeFontPadding: false },
});

/** Стили фурнитуры — наружу: чип баллов на втором экране карточки это тот же чип, что на первом. */
export const chromeStyles = styles;

/**
 * Таблица цветов полосы. Скрима-плиты под ней нет (решение владельца 2026-07-15); с 2026-09-15
 * под полосой виньетка, и полоса всегда тёмная: белый заголовок с тенью, чипы 22 % белого. Светлая
 * строка таблицы остаётся на случай, если виньетку снимут (тогда тема снова по яркости кадра). Значения откалиброваны по
 * живым карточкам, включая «неровные» альфы, а не выведены из палитры.
 */
const bandStyles = StyleSheet.create({
  titleDark: {
    color: color.white,
    textShadowColor: 'rgba(0,0,0,0.45)',
    textShadowOffset: { width: 0, height: 1 },
    textShadowRadius: 6,
  },
  titleLight: {
    color: color.ink,
    // Тень белым: на светлом кадре она не «затемняет», а отбивает букву от фона тем же приёмом.
    textShadowColor: 'rgba(255,255,255,0.55)',
    textShadowOffset: { width: 0, height: 1 },
    textShadowRadius: 6,
  },
  handleDark: { borderColor: 'rgba(255,255,255,0.85)' },
  handleLight: { borderColor: 'rgba(39,33,40,0.85)' },
  handleTextDark: { color: 'rgba(255,255,255,0.85)' },
  handleTextLight: { color: 'rgba(39,33,40,0.85)' },
  chipDark: { backgroundColor: 'rgba(255,255,255,0.22)' },
  // Матовый белый, а не 8 % чернил (симулятор 2026-09-10, кадр 16): 8 % по фотографии не заливка,
  // чипы читались как рассыпанный текст без подложки.
  chipLight: {
    backgroundColor: 'rgba(255,255,255,0.78)',
    borderWidth: 1,
    borderColor: 'rgba(39,33,40,0.12)',
  },
  chipTextDark: { color: color.white },
  chipTextLight: { color: color.ink },
  // Изъяны остаются контрастным пятном в обеих темах: это единственный «минус» на карточке, и
  // растворять его в фоне нельзя (B-84 — изъяны показываются ДО решения, а не после).
  defectChipDark: { backgroundColor: 'rgba(0,0,0,0.32)' },
  defectChipLight: { backgroundColor: 'rgba(39,33,40,0.55)' },
  defectTextDark: { color: 'rgba(255,255,255,0.92)' },
  defectTextLight: { color: color.white },
});

export const BAND = {
  dark: {
    title: bandStyles.titleDark,
    handle: bandStyles.handleDark,
    handleText: bandStyles.handleTextDark,
    handleFg: 'rgba(255,255,255,0.85)',
    chip: bandStyles.chipDark,
    chipText: bandStyles.chipTextDark,
    defectChip: bandStyles.defectChipDark,
    defectText: bandStyles.defectTextDark,
  },
  light: {
    title: bandStyles.titleLight,
    handle: bandStyles.handleLight,
    handleText: bandStyles.handleTextLight,
    handleFg: 'rgba(39,33,40,0.85)',
    chip: bandStyles.chipLight,
    chipText: bandStyles.chipTextLight,
    defectChip: bandStyles.defectChipLight,
    defectText: bandStyles.defectTextLight,
  },
} as const satisfies Record<BandTheme, unknown>;
