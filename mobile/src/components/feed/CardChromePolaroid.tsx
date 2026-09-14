import { Ionicons } from '@expo/vector-icons';
import { useCallback, useRef } from 'react';
import type { ReactNode } from 'react';
import { StyleSheet, Text, useWindowDimensions, View } from 'react-native';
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
import { chromeStyles, HANDLE_CHEVRON, HANDLE_H, OwnerAvatar } from './CardChrome';
import { TryOnBadge } from './TryOnBadge';

/**
 * «Полароид»: одежда карточки ленты по концепту SOMI на палитре SWAP (`lib/feedCard.ts`).
 *
 * Копия `CardChrome`, а не его режим (owner 2026-09-14: «полную копию карточки, чтобы не поломать
 * рабочую»). Что общее — берётся оттуда (пилюля баллов, аватар владелицы, метрики ручки), чтобы
 * два варианта не разъехались в мелочах, которые владелец сравнивает на одном экране.
 *
 * Отличия от прежней одежды, каждое — решение владельца по концепту:
 * - фото занимает НЕ всю карточку: под ним белая полоса, и всё, что раньше лежало поверх низа
 *   фотографии (название, чипы, ручка), переехало в неё. Тень заголовка и тема полосы по
 *   blurhash'у здесь не нужны — под текстом всегда `surface`;
 * - полоска кадров стала короткими чёрточками по центру верха (принято: «маленькие полоски»);
 * - пилюля баллов и «Примерить» остались на своих местах поверх фото (не принято двигать);
 * - «Подробнее» стоит справа в полосе, там, где в референсе были круглые кнопки; кнопки
 *   «в избранное» нет вовсе — решение принимается свайпом, круги ✕/♥ дека под флагом не рисует;
 * - изъяны остались на закрытой карточке (B-84 «изъяны до решения» — политика, не украшение),
 *   но ушли в полосу второй строкой под фактами.
 *
 * Компонент ЧИСТО ПРЕЗЕНТАЦИОННЫЙ, как и оригинал: ни жестов, ни `Pressable` — тап ловит дека по
 * фреймам, которые мы ей меряем. `children` — сама фотография (с пинч-зумом и подсказками),
 * её рисует `SwipeCard`: здесь только рамка вокруг неё.
 */
export function CardChromePolaroid({
  item,
  photoIndex = 0,
  tone = 'dark',
  handleStyle,
  onOwnerFrame,
  onInfoLayout,
  children,
}: {
  item: FeedItem;
  photoIndex?: number;
  /** Тон ВЕРХА кадра — под чёрточками и «Примерить» (см. `lib/bandLuma`). */
  tone?: BandTheme;
  /** Пульс ручки «Подробнее» (одноразовый хинт). */
  handleStyle?: AnimatedStyle<StyleProp<ViewStyle>>;
  /** Фрейм имени владелицы в координатах карточки — деке для тап-зоны. */
  onOwnerFrame?: (frame: { x: number; y: number; w: number; h: number }) => void;
  /** Фрейм пилюли «Подробнее» в координатах карточки — тап по ней открывает второй экран. */
  onInfoLayout?: (frame: { x: number; y: number; w: number; h: number }) => void;
  children: ReactNode;
}) {
  const { width } = useWindowDimensions();
  const fit = windowFit(width);
  const count = item.photos.length;
  const idx = Math.min(Math.max(photoIndex, 0), Math.max(count - 1, 0));
  const defects = defectChips(item.defect_flags);
  const sizeLabel = sizeChipLabel(item.size);
  const conditionText = item.condition ? conditionLabel[item.condition] : null;
  const neighborText =
    item.distance_bucket === 'neighbor' ? distanceLabel[item.distance_bucket] : null;
  const facts = [sizeLabel, conditionText, neighborText].filter((v): v is string => v != null);
  const hasOwner = Boolean(item.owner_name && item.owner_id);
  const hasTryOn = canTryOnGroup(item.group_key);

  // Фреймы для тап-зон деки, в координатах карточки. Полоса — прямой ребёнок страницы фото,
  // которая заполняет карточку целиком, поэтому её `x`/`y` уже в координатах карточки; дальше
  // складываются вложенные onLayout'ы: полоса → строка фактов → имя и полоса → пилюля.
  //
  // Ручка второго экрана — ТОЛЬКО пилюля, а не вся полоса (owner 2026-09-14: «клик почти в любое
  // место плашки ведёт на Подробнее»). У прежней карточки полоса лежала поверх фото и целиком
  // читалась как ручка; здесь она белая подпись под кадром, и слушаться тапа должно то, что
  // выглядит кнопкой. Остальная полоса — глухая: ни второго экрана, ни листания фото.
  const stripXY = useRef({ x: 0, y: 0 });
  const factsXY = useRef({ x: 0, y: 0 });
  const nameFrame = useRef({ x: 0, y: 0, w: 0, h: 0 });
  const handleFrame = useRef({ x: 0, y: 0, w: 0, h: 0 });
  const reportOwnerFrame = useCallback(() => {
    const n = nameFrame.current;
    if (!onOwnerFrame || n.w === 0) return;
    onOwnerFrame({
      x: stripXY.current.x + factsXY.current.x + n.x,
      y: stripXY.current.y + factsXY.current.y + n.y,
      w: n.w,
      h: n.h,
    });
  }, [onOwnerFrame]);
  const reportHandleFrame = useCallback(() => {
    const h = handleFrame.current;
    if (!onInfoLayout || h.w === 0) return;
    onInfoLayout({
      x: stripXY.current.x + h.x,
      y: stripXY.current.y + h.y,
      w: h.w,
      h: h.h,
    });
  }, [onInfoLayout]);

  return (
    <View style={styles.page}>
      <View style={styles.photoArea}>
        {children}
        {/* Короткие чёрточки по центру верха (принято владельцем). Как и у длинных полос, ничего
            не рисуем для одного кадра: одинокая чёрточка читалась бы как шум. */}
        {count > 1 ? (
          <View style={styles.dashes} pointerEvents="none">
            {Array.from({ length: count }).map((_, i) => (
              <View
                key={i}
                style={[
                  styles.dash,
                  tone === 'light' && styles.dashLight,
                  i === idx && (tone === 'light' ? styles.dashOnLight : styles.dashOn),
                ]}
              />
            ))}
          </View>
        ) : null}
        {/* Верхний ряд — те же места, что у прежней карточки: баллы слева, «Примерить» справа
            (владелец: не двигать). Один ряд со `space-between`, чтобы в узком окне они не
            наезжали друг на друга. */}
        <View
          style={[styles.chipRow, { left: fit.cardChipInset, right: fit.cardChipInset }]}
          pointerEvents="none"
        >
          <View style={chromeStyles.pointsPill}>
            <Text
              style={chromeStyles.pointsText}
              numberOfLines={1}
              maxFontSizeMultiplier={CARD_CHIP_MAX_FONT_SCALE}
            >
              {pointsLabel(item.price_points)}
            </Text>
          </View>
          {hasTryOn ? <TryOnBadge compact={fit.tryOnCompact} tone={tone} /> : null}
        </View>
      </View>

      {/* Белая полоса под фото. Тап-зон в ней две, и обе меряются: имя владелицы (профиль) и
          пилюля «Подробнее» (второй экран). Сама полоса тапа не слушает. */}
      <View
        style={styles.strip}
        onLayout={(e) => {
          stripXY.current = { x: e.nativeEvent.layout.x, y: e.nativeEvent.layout.y };
          reportOwnerFrame();
          reportHandleFrame();
        }}
      >
        <View style={styles.meta}>
          <Text style={styles.title} numberOfLines={2}>
            {item.title}
          </Text>
          <View
            style={styles.facts}
            onLayout={(e) => {
              factsXY.current = { x: e.nativeEvent.layout.x, y: e.nativeEvent.layout.y };
              reportOwnerFrame();
            }}
          >
            {hasOwner ? (
              <View
                style={styles.owner}
                onLayout={(e) => {
                  const { x, y, width: w, height: h } = e.nativeEvent.layout;
                  nameFrame.current = { x, y, w, h };
                  reportOwnerFrame();
                }}
              >
                <OwnerAvatar item={item} size={18} />
                <Text style={styles.ownerName} numberOfLines={1}>
                  {item.owner_name}
                </Text>
              </View>
            ) : null}
            {facts.length > 0 ? (
              <Text style={styles.fact} numberOfLines={1}>
                {(hasOwner ? ' · ' : '') + facts.join(' · ')}
              </Text>
            ) : null}
          </View>
          {/* B-84: изъяны до решения. Второй строкой в полосе, тёмным чипом — единственный
              «минус» на карточке, растворять его в фоне нельзя. Один чип на все изъяны, а не
              ряд: ряд переносился и растил полосу (owner 2026-09-14: «всё остальное прячется под
              три точки, чтобы не росла полоса»). Хвост длинного списка уходит в многоточие. */}
          {defects.length > 0 ? (
            <View style={styles.defectChip}>
              <Text style={styles.defectText} numberOfLines={1}>
                {defects.join(' · ')}
              </Text>
            </View>
          ) : null}
        </View>
        {/* Visual only — тап ловит дека по фрейму пилюли (со слопом до ~44pt). Метрики те же,
            что у прежней ручки (`HANDLE_H`): пилюля «‹ Фото» на втором экране строится под них. */}
        <Animated.View
          style={[styles.handle, handleStyle]}
          onLayout={(e) => {
            const { x, y, width: w, height: h } = e.nativeEvent.layout;
            handleFrame.current = { x, y, w, h };
            reportHandleFrame();
          }}
          accessibilityRole="button"
          accessibilityLabel="Подробнее о вещи"
        >
          <Text style={styles.handleText} numberOfLines={1}>
            Подробнее
          </Text>
          <Ionicons name="chevron-forward" size={HANDLE_CHEVRON} color={color.ink} />
        </Animated.View>
      </View>
    </View>
  );
}

/** Поле полосы. Экспортируется ради теста-замка: ширина ручки и поле должны читаться снаружи. */
export const STRIP_PAD = 14;

const styles = StyleSheet.create({
  // Бумага полароида белая, не `surface`: карточка и раньше была surface, но рядом стоял такой же
  // surface-бар, и вместе они читались белым. Плавающий бар на бумаге (2026-09-14) оставил полосу
  // одну на розовом, и её тёплый тон стал заметен (owner: «было же белым»).
  page: { flex: 1, flexDirection: 'column', backgroundColor: color.white },
  // Фото — всё, что осталось над полосой. Скругление даёт клип самой карточки.
  photoArea: { flex: 1, overflow: 'hidden', backgroundColor: color.surfaceSunk },
  dashes: {
    position: 'absolute',
    top: 9,
    left: 0,
    right: 0,
    flexDirection: 'row',
    justifyContent: 'center',
    gap: 5,
    zIndex: 2,
  },
  dash: { width: 16, height: 3, borderRadius: 2, backgroundColor: 'rgba(255,255,255,0.38)' },
  dashOn: { backgroundColor: 'rgba(255,255,255,0.95)' },
  dashLight: { backgroundColor: 'rgba(39,33,40,0.25)' },
  dashOnLight: { backgroundColor: 'rgba(39,33,40,0.85)' },
  chipRow: {
    position: 'absolute',
    top: 22,
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: 8,
    zIndex: 3,
  },
  strip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingVertical: 12,
    paddingLeft: STRIP_PAD,
    paddingRight: 12,
    backgroundColor: color.white,
  },
  meta: { flex: 1, minWidth: 0, gap: 4 },
  title: { fontFamily: font.bold, fontSize: 17, lineHeight: 21, color: color.ink },
  // Полоса не растёт: название до двух строк, всё остальное — по одной строке с многоточием.
  // Имя владелицы держит не больше 60 % строки, чтобы длинное имя не съедало факты целиком;
  // ужимаются оба, каждый со своим многоточием.
  facts: { flexDirection: 'row', alignItems: 'center', flexWrap: 'nowrap', overflow: 'hidden' },
  owner: { flexDirection: 'row', alignItems: 'center', gap: 5, flexShrink: 1, maxWidth: '60%' },
  ownerName: { fontFamily: font.semibold, fontSize: 13, color: color.ink, flexShrink: 1 },
  fact: { fontFamily: font.medium, fontSize: 13, color: color.muted, flexShrink: 1 },
  defectChip: {
    alignSelf: 'flex-start',
    maxWidth: '100%',
    marginTop: 2,
    borderRadius: radius.pill,
    paddingVertical: 3,
    paddingHorizontal: 9,
    backgroundColor: 'rgba(39,33,40,0.55)',
  },
  defectText: { fontFamily: font.medium, fontSize: 12, color: color.white },
  // Ручка не сжимается никогда — режется название. Та же высота, что у прежней пилюли.
  handle: {
    flexShrink: 0,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
    height: HANDLE_H,
    paddingHorizontal: 11,
    borderRadius: radius.pill,
    borderWidth: 1.5,
    borderColor: 'rgba(39,33,40,0.85)',
  },
  handleText: { flexShrink: 0, fontFamily: font.semibold, fontSize: 12, color: color.ink },
});
