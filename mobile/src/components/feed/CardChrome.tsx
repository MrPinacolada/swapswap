import { Ionicons } from '@expo/vector-icons';
import { useCallback, useRef } from 'react';
import { Image, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';
import Animated from 'react-native-reanimated';
import type { AnimatedStyle } from 'react-native-reanimated';

import type { BandTheme } from '../../lib/bandLuma';
import { pointsLabel } from '../../lib/format';
import { conditionLabel, defectChips, distanceLabel, sizeChipLabel } from '../../lib/itemText';
import { CARD_CHIP_MAX_FONT_SCALE, windowFit } from '../../lib/narrowLayout';
import { canTryOnGroup } from '../../lib/tryon';
import { color, font, radius } from '../../theme';
import type { FeedItem } from '../../types/item';
import { Img } from '../ui/Img';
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
 *  Под ней полоса всегда в тёмной теме: белый текст, чипы 22 % белого. */
const VIGNETTE = require('../../assets/card-vignette.png') as number;
const VIGNETTE_H = 290;

interface Props {
  item: FeedItem;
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
  /** Фрейм всего инфо-блока в координатах карточки — тап по нему открывает второй экран. */
  onInfoLayout?: (frame: { x: number; y: number; w: number; h: number }) => void;
}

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
 */
export function CardChrome({
  item,
  photoIndex = 0,
  tone = 'dark',
  handleStyle,
  onOwnerFrame,
  onInfoLayout,
}: Props) {
  // M-04: чипы верхней полосы (баллы слева, «Примерить» справа) — ОДИН ряд, а не два независимых
  // абсолюта: раньше каждая пилюля знала только свой край и в узком окне они наезжали.
  const { width } = useWindowDimensions();
  const fit = windowFit(width);
  const count = item.photos.length;
  const idx = Math.min(Math.max(photoIndex, 0), Math.max(count - 1, 0));
  // Незнакомые теги выпадают внутри `defectChips` — клиент переживает вокабуляр, о котором ещё не
  // слышал (бэк ездит независимо, магазина нет).
  const defects = defectChips(item.defect_flags);
  // B-80: решение «показывать ли размер» живёт в lib/itemText — им же пользуются обе шторки вещи.
  const sizeLabel = sizeChipLabel(item.size);
  const conditionText = item.condition ? conditionLabel[item.condition] : null;
  const neighborText =
    item.distance_bucket === 'neighbor' ? distanceLabel[item.distance_bucket] : null;
  const facts = [sizeLabel, conditionText, neighborText].filter((v): v is string => v != null);
  const hasOwner = Boolean(item.owner_name && item.owner_id);
  const hasTryOn = canTryOnGroup(item.group_key);

  // Тема полосы: под виньеткой низ кадра всегда тёмный, поэтому тема одна, тёмная, и для полосы, и
  // для пилюли. Таблица BAND целиком остаётся: светлая строка нужна, если виньетку снимут.
  const band = BAND.dark;
  const pill = BAND.dark;

  // Владелица-чип: складываем три onLayout'а (info → row → chip) в фрейм относительно карточки.
  const infoY = useRef(0);
  const rowXY = useRef({ x: 0, y: 0 });
  const chipFrame = useRef({ x: 0, y: 0, w: 0, h: 0 });
  const reportOwnerFrame = useCallback(() => {
    const c = chipFrame.current;
    if (!onOwnerFrame || c.w === 0) return;
    onOwnerFrame({
      x: rowXY.current.x + c.x,
      y: infoY.current + rowXY.current.y + c.y,
      w: c.w,
      h: c.h,
    });
  }, [onOwnerFrame]);

  return (
    <>
      <PhotoDashes count={count} index={idx} tone={tone} />
      {/* Верхняя полоса карточки: баллы слева, «Примерить» справа. `space-between` делает
          наложение невозможным, а не просто редким; координаты те же — top 22, поля из windowFit. */}
      <View
        style={[styles.chipRow, { left: fit.cardChipInset, right: fit.cardChipInset }]}
        pointerEvents="none"
      >
        <View style={styles.pointsPill}>
          <Text
            style={styles.pointsText}
            numberOfLines={1}
            maxFontSizeMultiplier={CARD_CHIP_MAX_FONT_SCALE}
          >
            {pointsLabel(item.price_points)}
          </Text>
        </View>
        {/* D-46: try-on affordance on fit-relevant groups. Visual only — тап ловит жест деки. */}
        {hasTryOn ? <TryOnBadge compact={fit.tryOnCompact} tone={tone} /> : null}
      </View>

      <Image source={VIGNETTE} style={styles.vignette} resizeMode="stretch" accessible={false} />
      <View
        style={styles.info}
        onLayout={(e) => {
          const { x, y, width: w, height: h } = e.nativeEvent.layout;
          infoY.current = y;
          reportOwnerFrame();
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
            {item.title}
          </Text>
          {/* Visual only: тап ловит жест деки по фрейму инфо-блока (как у чипа владелицы и
              «Примерить») — иначе Pressable внутри карточки дрался бы со свайпом. */}
          <Animated.View
            style={[styles.handle, pill.handle, handleStyle]}
            accessibilityRole="button"
            accessibilityLabel="Подробнее о вещи"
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
            reportOwnerFrame();
          }}
        >
          {/* Play-P0 (UGC): владелица → её публичный профиль (жалоба/блок там). Первый чип
              общего ряда. Скрытые профили (#41) приходят без owner_* — чипа нет. */}
          {hasOwner ? (
            <View
              style={styles.ownerChip}
              onLayout={(e) => {
                const { x, y, width: w, height: h } = e.nativeEvent.layout;
                chipFrame.current = { x, y, w, h };
                reportOwnerFrame();
              }}
            >
              <OwnerAvatar item={item} />
              <Text style={styles.ownerName} numberOfLines={1}>
                {item.owner_name}
              </Text>
            </View>
          ) : null}
          {facts.map((label) => (
            <View key={label} style={[styles.chip, band.chip]}>
              <Text style={[styles.chipText, band.chipText]}>{label}</Text>
            </View>
          ))}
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
