import { Ionicons } from '@expo/vector-icons';
import { useCallback, useMemo, useRef, useState } from 'react';
import { Image, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import type { StyleProp, TextLayoutEvent, ViewStyle } from 'react-native';
import Animated from 'react-native-reanimated';
import type { AnimatedStyle } from 'react-native-reanimated';

import type { BandTheme } from '../../lib/bandLuma';
import { pointsLabel } from '../../lib/format';
import type { GlassPicture } from '../../lib/glassBand';
import {
  cardBand,
  cardPhotoFit,
  cardPhotoPosition,
  CARD_TEXT_BLUR,
  CARD_TEXT_GLASS,
} from '../../lib/glassBand';
import { conditionLabel, defectChips, distanceLabel, sizeChipLabel } from '../../lib/itemText';
import { CARD_CHIP_MAX_FONT_SCALE, windowFit } from '../../lib/narrowLayout';
import { photoRecyclingKey } from '../../lib/photoPager';
import {
  priceLabel,
  productBlurhashes,
  productPhotoCount,
  productPhotoUris,
  productPicture,
} from '../../lib/shopCard';
import { productFactChips } from '../../lib/shopWardrobe';
import { canTryOnGroup } from '../../lib/tryon';
import { color, font, radius } from '../../theme';
import type { FeedItem } from '../../types/item';
import type { ShopProductCard, ShopStoreBrief } from '../../types/shop';
import { Img } from '../ui/Img';
import { BlurBackdrop } from './BlurBackdrop';
import type { BlurFrame } from './BlurBackdrop';
import { GlassBand } from './GlassBand';
import { PhotoDashes } from './PhotoDashes';
import { TryOnBadge } from './TryOnBadge';

/** Высота пилюли «Подробнее». Экспортируется: второй экран карточки строит свою пилюлю «‹ Фото»
 *  под ту же метрику. */
export const HANDLE_H = 32;
/** Единственная тема подписи на карточке (владелец 21.09): белый текст, тёмные чипы — та же, что
 *  была под виньеткой. Раньше тема выбиралась по яркости blurhash'а кадра, и соседние карточки в
 *  одной колоде печатались разными цветами. */
const FIXED_TONE: BandTheme = 'dark';
/** Горизонтальный отступ инфо-блока внутри карточки. */
export const CARD_INFO_PAD = 18;
/** Размер шеврона внутри пилюли «Подробнее» и её горизонтальный отступ. */
export const HANDLE_CHEVRON = 12;
export const HANDLE_PAD_X = 10;
/** Аватар в чипе владелицы: круг во всю высоту пилюли (28), в её левый край — пилюля начинается
 *  с круга, а не содержит его (владелец 22.09: «чтобы круг читался как продолжение чипа, а не
 *  как элемент внутри него»; раньше 20 с полем 4). */
export const OWNER_CHIP_AVATAR = 28;
/** Высота чипов ряда карточки. */
const CHIP_H = 28;
/** Насколько фрейм строки бренда (15 pt) раздаётся вверх и вниз под тап деки. */
const BRAND_TAP_PAD = 8;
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
  pill: { kind: 'points' | 'price'; label: string } | null;
  /** Подпись ручки «Подробнее» скринридеру: «о вещи» / «о товаре». */
  handleLabel: string;
  /** Чип хозяйки (вещь) — нужен весь `FeedItem` ради `OwnerAvatar`. */
  owner: FeedItem | null;
  /** Магазин (товар) — строкой бренда над названием, не чипом (D-0.45, амендмент 2). */
  store: ShopStoreBrief | null;
  facts: string[];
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
    // Размеров на карточке нет (владелец 22.09): у магазинов обычно вся линейка, чип «XS · S · M ·
    // L» только занимает место — размеры смотрят на экране товара. Изъянов у товара не бывает
    // вовсе: это не б/у.
    //
    // D-0.47: единственный чип товара — тихая метка «уже в гардеробе», и стоит она в ТОМ ЖЕ слоте,
    // что размер и состояние у вещи. Отдельный бейдж в углу был бы вторым визуальным языком для
    // тихого факта о предмете; ряд чипов рисуется только когда в нём что-то есть, так что у
    // обычного товара карточка остаётся прежней: бренд, название, «Подробнее».
    facts: productFactChips(product),
    defects: [],
    // 05.10: у товара пилюлю решает сервер (`tryon_available`): он знает, есть ли у товара кадр,
    // годный для примерки. Группа, как у вещи, этого не знает.
    hasTryOn: product.tryon_available,
  };
}

type Props = CardSubjectProps & {
  /** Active photo (Tinder tap-nav, driven by the deck's tap gesture). */
  photoIndex?: number;
  /** Пульс ручки на карточке (одноразовый хинт). */
  handleStyle?: AnimatedStyle<StyleProp<ViewStyle>>;
  /** Play-P0: фрейм чипа владелицы в координатах карточки — деке для тап-зоны. */
  onOwnerFrame?: (frame: { x: number; y: number; w: number; h: number }) => void;
  /** SHOP_FEED: фрейм строки бренда (товар) в координатах карточки — деке для тап-зоны «в
      магазин». Тот же приём, что у чипа владелицы: `Pressable` внутри карточки дрался бы со
      свайпом, поэтому строка только меряется, а тап ловит жест деки по фрейму. */
  onStoreFrame?: (frame: { x: number; y: number; w: number; h: number }) => void;
  /** Фрейм всего инфо-блока в координатах карточки — тап по нему открывает второй экран. */
  onInfoLayout?: (frame: { x: number; y: number; w: number; h: number }) => void;
  /** Колода входа 2.0: товар без магазина и цены. */
  anonymous?: boolean;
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
 * баллы розой) и кто за вещью: у вещи чип хозяйки в ряду чипов, у товара строка бренда над
 * названием (D-0.45, амендмент 2 — как у Lamoda, без логотипа); чипов у товара нет вовсе
 * (размеры — на экране товара). Под инфо-полосой вместо виньетки стекло (`GlassBand`,
 * `lib/glassBand`).
 */
type XY = { x: number; y: number };
type Rect = XY & { w: number; h: number };
type TextLine = { x: number; y: number; width: number; height: number };
const sameRects = (a: readonly Rect[], b: readonly Rect[]): boolean =>
  a.length === b.length &&
  a.every((r, i) => {
    const q = b[i];
    return q != null && r.x === q.x && r.y === q.y && r.w === q.w && r.h === q.h;
  });

/**
 * Фигура стекла блока «бренд + название» в координатах блока (владелец 28.09: «фигурный, а не
 * прямоугольник»): по плашке на строку, шириной в строку плюс поля. Плашки стыкуются без
 * зазора — каждая тянется вниз до начала следующей, — поэтому фигура сплошная, а короткая строка
 * не тянет за собой стекло на всю ширину. Поля сверху у первой и снизу у последней — поля блока.
 * Пока строки не измерены, фигуры нет.
 */
function titleFigure(s: {
  brandRow: XY | null;
  brandText: XY | null;
  brandLines: TextLine[];
  titleText: XY | null;
  titleLines: TextLine[];
}): Rect[] {
  const lines: { left: number; top: number; width: number; bottom: number }[] = [];
  const add = (origin: XY | null, ls: TextLine[]): void => {
    if (!origin) return;
    for (const l of ls) {
      if (l.width <= 0) continue;
      lines.push({ left: origin.x + l.x, top: origin.y + l.y, width: l.width, bottom: origin.y + l.y + l.height });
    }
  };
  if (s.brandRow && s.brandText) {
    add({ x: s.brandRow.x + s.brandText.x, y: s.brandRow.y + s.brandText.y }, s.brandLines);
  }
  add(s.titleText, s.titleLines);
  if (s.titleText && s.titleLines.length === 0) return [];
  return lines.map((l, i) => {
    const top = i === 0 ? l.top - TITLE_BACKDROP_PAD_Y : (lines[i - 1]?.bottom ?? l.top);
    const next = lines[i + 1];
    const bottom = next ? next.top : l.bottom + TITLE_BACKDROP_PAD_Y;
    return {
      x: Math.round(l.left - TITLE_BACKDROP_PAD_X),
      y: Math.round(top),
      w: Math.round(l.width + 2 * TITLE_BACKDROP_PAD_X),
      h: Math.round(bottom - top),
    };
  });
}
const sameXY = (a: XY | null, b: XY | null): boolean =>
  a === b || (a != null && b != null && a.x === b.x && a.y === b.y);
/** Скругление подложки названия: блок текста прямоугольный, мягкий угол — чтобы не резал глаз. */
const TITLE_BACKDROP_RADIUS = 8;
/** Поля подложки вокруг названия. Сам текст не двигается: поля съедают такие же отрицательные
 *  отступы обёртки. По горизонтали 6, а не больше: до пилюли в ряду всего 10. */
const TITLE_BACKDROP_PAD_X = 6;
const TITLE_BACKDROP_PAD_Y = 3;

export function CardChrome(props: Props) {
  const { photoIndex = 0, handleStyle, onOwnerFrame, onStoreFrame, onInfoLayout } = props;
  // M-04: чипы верхней полосы (баллы слева, «Примерить» справа) — ОДИН ряд, а не два независимых
  // абсолюта: раньше каждая пилюля знала только свой край и в узком окне они наезжали.
  const { width } = useWindowDimensions();
  const fit = windowFit(width);
  const count = props.kind === 'product' ? productPhotoCount(props.product) : props.item.photos.length;
  const idx = Math.min(Math.max(photoIndex, 0), Math.max(count - 1, 0));
  const base = props.kind === 'product' ? productSubject(props.product) : itemSubject(props.item);
  // Колода входа 2.0 (`08-wave1-spec.md` §2.2): без магазина и цены — выбирают вкус, не покупку.
  // Чипы колоды — «цвет · стиль» с сервера (`OnboardingDeckCard.tags`, холст `QuizSwipe`), а не факты
  // товара (размеры и т.п. к выбору вкуса отношения не имеют).
  const deckTags =
    props.kind === 'product' ? ((props.product as { tags?: string[] }).tags ?? []) : [];
  const subject: ChromeSubject = props.anonymous
    ? { ...base, store: null, pill: null, hasTryOn: false, facts: deckTags }
    : base;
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
  // Тема подписи ОДНА на все карточки и все ленты — тёмная (белый текст), владелец 21.09:
  // «цвет текста и кнопки не должен меняться от карточки к карточке». Раньше она считалась по
  // яркости blurhash'а области полосы, и соседние карточки в одной колоде печатались разными
  // цветами; со стеклом под полосой это лишнее. Светлая тема осталась в палитре `BAND`, но
  // выбирать её теперь некому.
  const band = BAND.dark;
  const pill = BAND.dark;

  // Чип хозяйки (вещь): складываем три onLayout'а (info → row → chip) в фрейм относительно
  // карточки — деке для тап-зоны. Строка бренда (товар) — прямой ребёнок info, ей хватает двух.
  const infoY = useRef(0);
  // 28.09: прозрачный блюр под названием и под «Подробнее» (`BlurBackdrop`). Подложке нужно своё
  // место в карточке (info → ряд → элемент) и размер карточки, чтобы сдвинуть копию кадра.
  const [cardSize, setCardSize] = useState<{ width: number; height: number } | null>(null);
  const spots = useRef<{
    origin: XY;
    titleRow: XY;
    title: XY | null;
    // Фигура стекла блока «бренд + название» (владелец 28.09): строки внутри блока.
    brandRow: XY | null;
    brandText: XY | null;
    brandLines: TextLine[];
    titleText: XY | null;
    titleLines: TextLine[];
  }>({
    origin: { x: 0, y: 0 },
    titleRow: { x: 0, y: 0 },
    title: null,
    brandRow: null,
    brandText: null,
    brandLines: [],
    titleText: null,
    titleLines: [],
  });
  // Где блок «бренд + название» лежит в карточке: от него сдвигается копия кадра в стекле.
  const [titleOrigin, setTitleOrigin] = useState<XY | null>(null);
  const [titleShape, setTitleShape] = useState<Rect[]>([]);
  const placeBackdrops = useCallback(() => {
    if (!CARD_TEXT_BLUR) return;
    const { origin, titleRow, title } = spots.current;
    const next = title
      ? { x: origin.x + titleRow.x + title.x, y: origin.y + titleRow.y + title.y }
      : null;
    setTitleOrigin((prev) => (sameXY(prev, next) ? prev : next));
    const shape = titleFigure(spots.current);
    setTitleShape((prev) => (sameRects(prev, shape) ? prev : shape));
  }, []);
  const textLines = (e: TextLayoutEvent): TextLine[] =>
    (e.nativeEvent.lines ?? []).map((l) => ({ x: l.x, y: l.y, width: l.width, height: l.height }));
  // Кадры карточки для подложки текста: адрес и как лежит каждый (квадратный — целиком).
  const blurSource = props.kind === 'product' ? props.product : props.item;
  const blurFrames = useMemo<BlurFrame[]>(() => {
    if (!CARD_TEXT_BLUR) return [];
    const frame = (url: string, fit: 'cover' | 'contain'): BlurFrame => ({
      url,
      fit,
      position: fit === 'contain' ? 'center' : (cardPhotoPosition() ?? 'center'),
    });
    return props.kind === 'product'
      ? productPhotoUris(props.product).map((url, i) =>
          frame(url, cardPhotoFit('product', productPicture(props.product, i))),
        )
      : props.item.photos.map((url) => frame(url, cardPhotoFit('item')));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- кадры зависят только от предмета
  }, [blurSource]);
  const rowXY = useRef({ x: 0, y: 0 });
  const chipFrame = useRef({ x: 0, y: 0, w: 0, h: 0 });
  const brandFrame = useRef({ x: 0, y: 0, w: 0, h: 0 });
  const reportChipFrame = useCallback(() => {
    const c = chipFrame.current;
    if (!onOwnerFrame || c.w === 0) return;
    onOwnerFrame({
      x: rowXY.current.x + c.x,
      y: infoY.current + rowXY.current.y + c.y,
      w: c.w,
      h: c.h,
    });
  }, [onOwnerFrame]);
  const reportBrandFrame = useCallback(() => {
    const b = brandFrame.current;
    if (!onStoreFrame || b.w === 0) return;
    // Бренд живёт в блоке названия (28.09): info → ряд названия → блок → строка бренда.
    const row = spots.current.titleRow;
    const block = spots.current.title ?? { x: 0, y: 0 };
    // Строка 15 pt: фрейм раздаётся по вертикали до тап-таргета (15 + 2×8 + слоп деки 2×9 = 49).
    onStoreFrame({
      x: row.x + block.x + b.x,
      y: infoY.current + row.y + block.y + b.y - BRAND_TAP_PAD,
      w: b.w,
      h: b.h + 2 * BRAND_TAP_PAD,
    });
  }, [onStoreFrame]);

  return (
    <>
      {CARD_TEXT_BLUR ? (
        // Замер карточки для подложек: одежда лежит абсолютом прямо в карточке.
        <View
          style={StyleSheet.absoluteFill}
          pointerEvents="none"
          onLayout={(e) => {
            const { width, height } = e.nativeEvent.layout;
            setCardSize((prev) =>
              prev && prev.width === width && prev.height === height ? prev : { width, height },
            );
          }}
        />
      ) : null}
      {/* Чёрточки и «Try on» тоже одного тона на всех карточках (владелец 21.09): раньше он
          считался по яркости ВЕРХА кадра, и на соседних фото элементы перекрашивались. */}
      <PhotoDashes count={count} index={idx} tone={FIXED_TONE} />
      {/* Верхняя полоса карточки: баллы слева, «Примерить» справа. `space-between` делает
          наложение невозможным, а не просто редким; координаты те же — top 22, поля из windowFit. */}
      <View
        style={[styles.chipRow, { left: fit.cardChipInset, right: fit.cardChipInset }]}
        pointerEvents="none"
      >
        {/* Пилюля: баллы розой у вещи, цена графитом у товара (материал «настоящие деньги»,
            обход §7). Метрики одни, отличается только заливка; текст белый на обеих. */}
        {subject.pill ? (
          <View style={[styles.pointsPill, subject.pill.kind === 'price' && styles.pricePill]}>
            <Text
              style={styles.pointsText}
              numberOfLines={1}
              maxFontSizeMultiplier={CARD_CHIP_MAX_FONT_SCALE}
            >
              {subject.pill.label}
            </Text>
          </View>
        ) : (
          <View />
        )}
        {/* D-46: try-on affordance on fit-relevant groups. Visual only — тап ловит жест деки. */}
        {hasTryOn ? <TryOnBadge compact={fit.tryOnCompact} tone={FIXED_TONE} /> : null}
      </View>

      {/* Колода входа: подпись на тёмном градиенте снизу (холст `QuizSwipe`: 240 pt до 66 %),
          без него белое название и чипы тонули в светлых пэкшотах. */}
      {props.anonymous ? <View pointerEvents="none" style={styles.deckScrim} /> : null}
      {cardBand() === 'glass' ? (
        // D-0.20: фото под тёмным стеклом. Один `expo-image`, без blur-вью; тапы не ловит.
        // С 28.09 выключено владельцем (`CARD_TEXT_GLASS`): подпись стоит прямо на фото.
        CARD_TEXT_GLASS ? (
          <GlassBand picture={picture} blurhash={blurhash} recyclingKey={subject.recyclingKey} />
        ) : null
      ) : (
        <Image source={VIGNETTE} style={styles.vignette} resizeMode="stretch" accessible={false} />
      )}
      <View
        style={styles.info}
        onLayout={(e) => {
          const { x, y, width: w, height: h } = e.nativeEvent.layout;
          infoY.current = y;
          spots.current.origin = { x, y };
          placeBackdrops();
          reportChipFrame();
          reportBrandFrame();
          // info — прямой ребёнок карточки и позиционирован абсолютом внутри неё, поэтому его
          // layout уже в координатах карточки: складывать ничего не нужно.
          onInfoLayout?.({ x, y, w, h });
        }}
      >
        {/* Товар: бренд строкой над названием, как в каталогах одежды (Lamoda, Zara) — без
            логотипа и без чипа (владелец 22.09: вордмарки сетей не садятся ни в чип, ни сами по
            себе). `display_name` коннектора («O'STIN»). Тап → экран магазина: строка только
            меряется, жест ловит дека по фрейму, раздатому до тап-таргета (`BRAND_TAP_PAD`). */}
        {/* Название и ручка — один ряд. Ужимается ТОЛЬКО название: обрезанная ручка перестаёт
            быть аффордансом, а обрезанное название остаётся названием. */}
        <View
          style={styles.titleRow}
          onLayout={(e) => {
            const { x, y } = e.nativeEvent.layout;
            spots.current.titleRow = { x, y };
            placeBackdrops();
            reportBrandFrame();
          }}
        >
          {/* Две строки, а не одна (симулятор 2026-09-10): даже с компактной пилюлей название в
              18 знаков не помещалось. Полоса прибита к низу карточки абсолютом, поэтому вторая
              строка растит её ВВЕРХ — ничего под ней не двигается. */}
          <View
            style={[styles.titleWrap, subject.store != null && styles.titleWrapWithBrand]}
            onLayout={(e) => {
              const { x, y } = e.nativeEvent.layout;
              spots.current.title = { x, y };
              placeBackdrops();
              reportBrandFrame();
            }}
          >
            {/* Стекло фигурой по строкам (владелец 28.09): своя плашка на каждую строку бренда и
                названия, по её ширине, стык в стык — лишнего справа от короткой строки нет. */}
            {/* Колода входа: подпись на градиенте карточки, без стекла по строкам (холст `QuizSwipe`). */}
            {props.anonymous ? null : titleShape.map((rect, i) => (
              <BlurBackdrop
                key={i}
                frames={blurFrames}
                index={idx}
                origin={titleOrigin}
                card={cardSize}
                rect={rect}
                radius={TITLE_BACKDROP_RADIUS}
                recyclingKey={`${subject.recyclingKey}-title-blur${i}`}
              />
            ))}
            {/* Бренд — в том же блоке стекла, что и название (владелец 28.09): одна группа. */}
            {subject.store ? (
              <View
                style={styles.brandRow}
                onLayout={(e) => {
                  const { x, y, width: w, height: h } = e.nativeEvent.layout;
                  brandFrame.current = { x, y, w, h };
                  reportBrandFrame();
                  spots.current.brandRow = { x, y };
                  placeBackdrops();
                }}
              >
                <Text
                  onLayout={(e) => {
                    const { x, y } = e.nativeEvent.layout;
                    spots.current.brandText = { x, y };
                    placeBackdrops();
                  }}
                  onTextLayout={(e) => {
                    spots.current.brandLines = textLines(e);
                    placeBackdrops();
                  }}
                  style={[styles.brand, band.brand]}
                  numberOfLines={1}
                  accessibilityRole="button"
                  accessibilityLabel={`Магазин ${subject.store.name}`}
                >
                  {subject.store.name}
                </Text>
              </View>
            ) : null}
            {/* Колода входа: название целиком (владелец 19.10), обычная карточка — две строки. */}
            <Text style={[styles.title, band.title]} numberOfLines={props.anonymous ? undefined : 2}
              onLayout={(e) => {
                const { x, y } = e.nativeEvent.layout;
                spots.current.titleText = { x, y };
                placeBackdrops();
              }}
              onTextLayout={(e) => {
                spots.current.titleLines = textLines(e);
                placeBackdrops();
              }}
            >
              {subject.title}
            </Text>
          </View>
          {/* Visual only: тап ловит жест деки по фрейму инфо-блока (как у чипа владелицы и
              «Примерить») — иначе Pressable внутри карточки дрался бы со свайпом. */}
          {/* Колода входа 2.0: экрана товара нет — и «Подробнее» нет (владелец 19.10). */}
          {props.anonymous ? null : (
          <Animated.View
            style={[styles.handle, pill.handle, CARD_TEXT_BLUR && styles.handleSolid, handleStyle]}
            accessibilityRole="button"
            accessibilityLabel={subject.handleLabel}
          >
            <Text
              style={[styles.handleText, pill.handleText, CARD_TEXT_BLUR && styles.handleSolidText]}
              numberOfLines={1}
            >
              Подробнее
            </Text>
            <Ionicons name="chevron-forward" size={HANDLE_CHEVRON} color={CARD_TEXT_BLUR ? color.white : pill.handleFg} />
          </Animated.View>
          )}
        </View>
        {/* Ряд чипов только когда в нём что-то есть: у товара он пустой всегда, и пустой ряд
            оставлял бы под названием лишние 12 зазора полосы. */}
        {subject.owner || facts.length > 0 ? (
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
          {facts.map((label) => (
            <View key={label} style={[styles.chip, band.chip]}>
              <Text style={[styles.chipText, band.chipText]}>{label}</Text>
            </View>
          ))}
        </View>
        ) : null}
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
    // Поля НЕ симметричные (owner 2026-09-16, «текст не по центру чипа»; 22.09 «текст в чипах не
    // в середине» — уже в другую сторону). Метрики Golos: строка 0,98 + 0,22 em, капитель 0,7,
    // строчные 0,53 — при равных полях середина капители сидит на 0,03 em ниже середины строки,
    // середина строчных на 0,115 em. Перенос 1,5 pt (16.09) выровнял строчные («с историей») и
    // поднял цифры и капитель («1 499 ₽», «L · M») на 1,1 pt выше середины. Теперь перенос —
    // середина между двумя: 1 pt у смешанного текста (13-14 px: капитель 0,6 выше, строчные 0,6
    // ниже — обе в пределах глаза), 0,5 pt там, где текст всегда цифры/капитель (цена, размеры).
    // Высота чипа та же; `includeFontPadding: false`, чтобы Android не добавлял свои поля строки.
    paddingTop: 6,
    paddingBottom: 8,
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
  // Цена — всегда цифры и ₽ (капитель, без строчных): перенос 0,5, см. `pointsPill`.
  pricePill: { backgroundColor: color.btnBg, paddingTop: 6.5, paddingBottom: 7.5 },
  // Владелица: первый чип в общем ряду, та же высота 28, но НЕ тот же материал — сплошной белый
  // с тёмным текстом (owner-правка 2026-07-16: полупрозрачный сливался с чипами категорий).
  // Круг аватара во всю высоту и в левый край: пилюля начинается с круга (владелец 22.09).
  ownerChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    height: CHIP_H,
    backgroundColor: 'rgba(255,255,255,0.94)',
    borderRadius: radius.pill,
    paddingRight: 12,
    maxWidth: 150,
    flexShrink: 1,
  },
  ownerAvatar: {
    width: OWNER_CHIP_AVATAR,
    height: OWNER_CHIP_AVATAR,
    borderRadius: OWNER_CHIP_AVATAR / 2,
    // Кромка 12 % чернил: на стыке круга и белой пилюли отбивает фото аватара от плашки.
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
  // Строка бренда над названием товара: 12/600 с трекингом 0,36 (0,03 em), цвет и тень как у
  // ручки и названия (`BAND.brand`). Ширина по тексту (`alignSelf`): фрейм тап-зоны — сама
  // строка, а не вся ширина полосы.
  brandRow: { alignSelf: 'flex-start', maxWidth: '70%' },
  brand: {
    fontSize: 12,
    lineHeight: 15,
    fontFamily: font.semibold,
    letterSpacing: 0.36,
    includeFontPadding: false,
  },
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
  // Обёртка названия под подложку (28.09): ужимается вместо самого текста, форму подложке задаёт она.
  titleWrap: {
    flexShrink: 1,
    minWidth: 0,
    paddingHorizontal: TITLE_BACKDROP_PAD_X,
    paddingVertical: TITLE_BACKDROP_PAD_Y,
    marginHorizontal: -TITLE_BACKDROP_PAD_X,
    marginVertical: -TITLE_BACKDROP_PAD_Y,
  },
  // Бренд и название — одна группа внутри блока стекла: между ними 3, как было между рядами.
  titleWrapWithBrand: { gap: 3 },
  // «Подробнее» — сплошная графитовая пилюля, как цена сверху (владелец 28.09): на белых
  // пэкшотах прозрачная кнопка с белой обводкой пропадала совсем. Обводки нет, поля шире на
  // снятую рамку — размер пилюли прежний.
  handleSolid: {
    borderWidth: 0,
    paddingHorizontal: HANDLE_PAD_X + 1.5,
    backgroundColor: color.btnBg,
  },
  handleSolidText: { color: color.white },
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
  // Поля 4/6 и 3/5 вместо 5/5 и 4/4: см. комментарий у `pointsPill`, сумма прежняя.
  deckScrim: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    height: 240,
    experimental_backgroundImage: 'linear-gradient(rgba(0,0,0,0), rgba(0,0,0,0.66))',
  },
  chip: { borderRadius: radius.pill, paddingTop: 4, paddingBottom: 6, paddingHorizontal: 12 },
  chipText: { fontSize: 13, fontFamily: font.semibold, includeFontPadding: false },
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
  brandDark: {
    color: 'rgba(255,255,255,0.82)',
    textShadowColor: 'rgba(0,0,0,0.45)',
    textShadowOffset: { width: 0, height: 1 },
    textShadowRadius: 6,
  },
  brandLight: {
    color: 'rgba(39,33,40,0.82)',
    textShadowColor: 'rgba(255,255,255,0.55)',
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
    brand: bandStyles.brandDark,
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
