import { Ionicons } from '@expo/vector-icons';
import { useCallback, useMemo, useRef, useState } from 'react';
import { StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import type { StyleProp, TextLayoutEvent, ViewStyle } from 'react-native';
import Animated from 'react-native-reanimated';
import type { AnimatedStyle } from 'react-native-reanimated';

import type { BandTheme } from '../../lib/bandLuma';
import type { GlassPicture } from '../../lib/glassBand';
import {
  cardPhotoFit,
  cardPhotoPosition,
  CARD_TEXT_BLUR,
  CARD_TEXT_GLASS,
} from '../../lib/glassBand';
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
import { color, font, radius } from '../../theme';
import type { ShopProductCard, ShopStoreBrief } from '../../types/shop';
import { BlurBackdrop } from './BlurBackdrop';
import type { BlurFrame } from './BlurBackdrop';
import { GlassBand } from './GlassBand';
import { PhotoDashes } from './PhotoDashes';
import { TryOnBadge } from './TryOnBadge';

/** Высота пилюли «Подробнее». */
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
/** Насколько фрейм строки бренда (15 pt) раздаётся вверх и вниз под тап деки. */
const BRAND_TAP_PAD = 8;

/** Что на карточке: товар магазина. */
export type CardSubjectProps = { kind: 'product'; product: ShopProductCard };

/** Всё, что одежда карточки знает о товаре. Кадр для стекла (серверная полоса и blurhash) сюда не
 *  входит: он берётся из пропсов напрямую, чтобы мемо плана стекла зависело от неизменяемых
 *  значений, а не от этого объекта. */
interface ChromeSubject {
  title: string;
  /** Ключ ресайкла полосы: по предмету, без номера кадра (B-82). */
  recyclingKey: string;
  pill: { label: string } | null;
  /** Подпись ручки «Подробнее» скринридеру. */
  handleLabel: string;
  /** Магазин — строкой бренда над названием, не чипом (D-0.45, амендмент 2). */
  store: ShopStoreBrief | null;
  facts: string[];
  hasTryOn: boolean;
}

function productSubject(product: ShopProductCard): ChromeSubject {
  return {
    title: product.title,
    recyclingKey: photoRecyclingKey(product.id, 'shop'),
    // Только финальная цена, графитом (D-0.25): зачёркнутой в контракте карточки нет.
    pill: { label: priceLabel(product) },
    handleLabel: 'Подробнее о товаре',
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
    // 05.10: пилюлю примерки решает сервер (`tryon_available`): он знает, есть ли у товара кадр,
    // годный для примерки.
    hasTryOn: product.tryon_available,
  };
}

type Props = CardSubjectProps & {
  /** Active photo (Tinder tap-nav, driven by the deck's tap gesture). */
  photoIndex?: number;
  /** Пульс ручки на карточке (одноразовый хинт). */
  handleStyle?: AnimatedStyle<StyleProp<ViewStyle>>;
  /** Фрейм строки бренда в координатах карточки — деке для тап-зоны «в магазин»: `Pressable`
      внутри карточки дрался бы со свайпом, поэтому строка только меряется, а тап ловит жест деки. */
  onStoreFrame?: (frame: { x: number; y: number; w: number; h: number }) => void;
  /** Фрейм всего инфо-блока в координатах карточки — тап по нему открывает экран товара. */
  onInfoLayout?: (frame: { x: number; y: number; w: number; h: number }) => void;
  /** Колода входа 2.0: товар без магазина и цены. */
  anonymous?: boolean;
};

/**
 * «Одежда» карточки товара поверх фотографии: чёрточки кадров, ряд цены и примерки, нижняя
 * инфо-полоса с брендом, названием, ручкой «Подробнее» и тихими чипами фактов.
 *
 * Компонент ЧИСТО ПРЕЗЕНТАЦИОННЫЙ: ни жестов, ни `Pressable` (тап по полосе ловит жест деки —
 * `Pressable` внутри карточки дрался бы со свайпом), ни состояния. Бренд — строкой над названием
 * (D-0.45, амендмент 2 — как у Lamoda, без логотипа).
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
  const { photoIndex = 0, handleStyle, onStoreFrame, onInfoLayout } = props;
  // M-04: чипы верхней полосы (баллы слева, «Примерить» справа) — ОДИН ряд, а не два независимых
  // абсолюта: раньше каждая пилюля знала только свой край и в узком окне они наезжали.
  const { width } = useWindowDimensions();
  const fit = windowFit(width);
  const count = productPhotoCount(props.product);
  const idx = Math.min(Math.max(photoIndex, 0), Math.max(count - 1, 0));
  const base = productSubject(props.product);
  // Колода входа 2.0 (`08-wave1-spec.md` §2.2): без магазина и цены — выбирают вкус, не покупку.
  // Чипы колоды — «цвет · стиль» с сервера (`OnboardingDeckCard.tags`, холст `QuizSwipe`), а не факты
  // товара (размеры и т.п. к выбору вкуса отношения не имеют).
  const deckTags = (props.product as { tags?: string[] }).tags ?? [];
  const subject: ChromeSubject = props.anonymous
    ? { ...base, store: null, pill: null, hasTryOn: false, facts: deckTags }
    : base;
  const { facts, hasTryOn } = subject;

  // Кадр для стекла: серверная полоса (`pictures_meta[idx]`) и blurhash текущего кадра. Из пропсов
  // напрямую, а не из `subject`: мемо ниже обязано зависеть от неизменяемых значений
  // (`productPicture` отдаёт ту же ссылку при том же индексе).
  const picture: GlassPicture | null = productPicture(props.product, idx);
  const blurhash = productBlurhashes(props.product)[idx] ?? null;
  // Тема подписи ОДНА на все карточки и все ленты — тёмная (белый текст), владелец 21.09:
  // «цвет текста и кнопки не должен меняться от карточки к карточке». Раньше она считалась по
  // яркости blurhash'а области полосы, и соседние карточки в одной колоде печатались разными
  // цветами; со стеклом под полосой это лишнее. Светлая тема осталась в палитре `BAND`, но
  // выбирать её теперь некому.
  const band = BAND.dark;
  const pill = BAND.dark;

  // Фрейм строки бренда для тап-зоны деки складывается из onLayout'ов (info → ряд → блок → строка).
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
  const blurSource = props.product;
  const blurFrames = useMemo<BlurFrame[]>(() => {
    if (!CARD_TEXT_BLUR) return [];
    const frame = (url: string, fit: 'cover' | 'contain'): BlurFrame => ({
      url,
      fit,
      position: fit === 'contain' ? 'center' : cardPhotoPosition(),
    });
    return productPhotoUris(props.product).map((url, i) =>
      frame(url, cardPhotoFit('product', productPicture(props.product, i))),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps -- кадры зависят только от предмета
  }, [blurSource]);
  const brandFrame = useRef({ x: 0, y: 0, w: 0, h: 0 });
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
      {/* Верхняя полоса карточки: цена слева, «Примерить» справа. `space-between` делает
          наложение невозможным, а не просто редким; координаты те же — top 22, поля из windowFit. */}
      <View
        style={[styles.chipRow, { left: fit.cardChipInset, right: fit.cardChipInset }]}
        pointerEvents="none"
      >
        {/* Пилюля цены графитом (материал «настоящие деньги»), текст белый. */}
        {subject.pill ? (
          <View style={[styles.pointsPill, styles.pricePill]}>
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
      {/* D-0.20: фото под тёмным стеклом. Один `expo-image`, без blur-вью; тапы не ловит.
          С 28.09 выключено владельцем (`CARD_TEXT_GLASS`): подпись стоит прямо на фото. */}
      {CARD_TEXT_GLASS ? (
        <GlassBand picture={picture} blurhash={blurhash} recyclingKey={subject.recyclingKey} />
      ) : null}
      <View
        style={styles.info}
        onLayout={(e) => {
          const { x, y, width: w, height: h } = e.nativeEvent.layout;
          infoY.current = y;
          spots.current.origin = { x, y };
          placeBackdrops();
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
          {/* Visual only: тап ловит жест деки по фрейму инфо-блока — иначе Pressable внутри
              карточки дрался бы со свайпом. */}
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
        {/* Ряд чипов только когда в нём что-то есть: пустой ряд оставлял бы под названием лишние
            12 зазора полосы. */}
        {facts.length > 0 ? (
          <View style={styles.row}>
            {facts.map((label) => (
              <View key={label} style={[styles.chip, band.chip]}>
                <Text style={[styles.chipText, band.chipText]}>{label}</Text>
              </View>
            ))}
          </View>
        ) : null}
      </View>
    </>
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
});

/**
 * Таблица цветов полосы. Скрима-плиты под ней нет (решение владельца 2026-07-15); полоса всегда
 * тёмная: белый заголовок с тенью, чипы 22 % белого. Светлая строка таблицы остаётся на случай, если
 * тему снова будут выбирать по яркости кадра. Значения откалиброваны по живым карточкам, включая
 * «неровные» альфы, а не выведены из палитры.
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
  },
  light: {
    title: bandStyles.titleLight,
    handle: bandStyles.handleLight,
    handleText: bandStyles.handleTextLight,
    handleFg: 'rgba(39,33,40,0.85)',
    chip: bandStyles.chipLight,
    chipText: bandStyles.chipTextLight,
  },
} as const satisfies Record<BandTheme, unknown>;
