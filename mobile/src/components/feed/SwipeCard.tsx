import { Ionicons } from '@expo/vector-icons';
import { useCallback, useEffect, useRef } from 'react';
import { StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';

import { pointsLabel } from '../../lib/format';
import { conditionLabel, defectChips, distanceLabel, sizeChipLabel } from '../../lib/itemText';
import { CARD_CHIP_MAX_FONT_SCALE, windowFit } from '../../lib/narrowLayout';
import { photoRecyclingKey } from '../../lib/photoPager';
import { canTryOnGroup } from '../../lib/tryon';
import { PinchZoom } from '../ui/PinchZoom';
import { color, dur, easeOut, font, radius, shadow } from '../../theme';
import type { FeedItem } from '../../types/item';
import { Img } from '../ui/Img';
import { SegmentBar } from './SegmentBar';
import { TryOnBadge } from './TryOnBadge';

// One-time per cold start (ux gate R-7): the first multi-photo card shows a faint left/right
// chevron hint that fades on its own. Module-scoped so it survives remounts but resets on relaunch.
let hintShown = false;

interface Props {
  item: FeedItem;
  /** Active photo (Tinder tap-nav, driven by the deck's tap gesture). Defaults to the first. */
  photoIndex?: number;
  /** True for the top card — gates the one-time tap hint. */
  active?: boolean;
  /** Play-P0: фрейм чипа владелицы в координатах карточки — деке для тап-зоны. Ряд чипов
      плавает по высоте (дефекты/заметка сдвигают), поэтому меряем onLayout'ами, не константой. */
  onOwnerFrame?: (frame: { x: number; y: number; w: number; h: number }) => void;
  /** Сигналы ленты (§4.1): состоявшийся пинч-зум фото. */
  onZoom?: () => void;
}

/** Big photo-dominant card for the swipe deck. Info sits on a dark bar at the bottom. */
export function SwipeCard({
  item,
  photoIndex = 0,
  active = false,
  onOwnerFrame,
  onZoom,
}: Props) {
  // M-04: чипы верхней полосы (баллы слева, «Примерить» справа) больше не два независимых
  // абсолюта, а один ряд — см. `chipRow` ниже. Ширина окна нужна только чтобы решить, помещается
  // ли слово в правой пилюле; на живых портретах решение всегда «да».
  const { width } = useWindowDimensions();
  const fit = windowFit(width);
  const count = item.photos.length;
  const idx = Math.min(Math.max(photoIndex, 0), Math.max(count - 1, 0));
  const photo = item.photos[idx];
  // Незнакомые теги выпадают внутри `defectChips` — клиент переживает вокабуляр, о котором
  // ещё не слышал (бэк ездит независимо, магазина нет).
  const defects = defectChips(item.defect_flags);
  // B-80: решение «показывать ли размер» переехало в lib/itemText — тем же хелпером им теперь
  // пользуются обе шторки вещи, где размера не было вовсе.
  const sizeLabel = sizeChipLabel(item.size);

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

  // Владелица-чип: складываем три onLayout'а (info → row → chip) в фрейм относительно карточки.
  // info — прямой ребёнок card, row — прямой ребёнок info, чип — первый в row.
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
    <View style={styles.card}>
      {photo ? (
        // Пинч-зум «как на карте» (owner): peek-зум внутри окна карточки, отпустил — назад.
        <PinchZoom style={styles.photo} onZoom={onZoom}>
          {/* D-64 perf: blurhash — мгновенный размытый кадр до скачивания; активная карточка
              качается с приоритетом (сосед в деке подождёт). */}
          <Img
            uri={photo}
            style={StyleSheet.absoluteFill}
            // B-82: ключ вещи, БЕЗ номера кадра. С номером expo-image на каждом тапе стирал
            // вьюху (ios/ImageView.swift:66, android/…Wrapper.kt:149) — кадр гас в фон карточки,
            // и оттуда новый проявлялся за transition 180 мс. Это и было моргание. Подробности
            // и почему TryOnSheet поступает наоборот — в lib/photoPager.
            recyclingKey={photoRecyclingKey(item.id)}
            blurhash={item.photo_blurhashes?.[idx] ?? null}
            priority={active ? 'high' : 'normal'}
          />
        </PinchZoom>
      ) : (
        <View style={[styles.photo, styles.photoEmpty]} />
      )}
      <SegmentBar count={count} index={idx} />
      {/* Скрима нет (owner, 2026-07-15): фото чистое. Читаемость текста держит text-shadow. */}
      {count > 1 ? (
        <Animated.View pointerEvents="none" style={[styles.hint, hintStyle]}>
          <Ionicons name="chevron-back" size={30} color="rgba(255,255,255,0.82)" />
          <Ionicons name="chevron-forward" size={30} color="rgba(255,255,255,0.82)" />
        </Animated.View>
      ) : null}
      {/* Верхняя полоса карточки: баллы слева, «Примерить» справа. ОДИН ряд, а не две абсолютные
          пилюли (M-04): раньше каждая знала только свой край и в узком окне они наезжали друг на
          друга. `space-between` делает наложение невозможным, а не просто редким; координаты те
          же — top 22, поля 14, — поэтому на обычном телефоне карточка не изменилась. */}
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
        {/* D-46: try-on affordance on fit-relevant groups. Visual only — the tap is caught by the
            deck's tap gesture (top-right hit-zone), so it never fights the swipe / photo-nav. */}
        {canTryOnGroup(item.group_key) ? <TryOnBadge compact={fit.tryOnCompact} /> : null}
      </View>
      <View
        style={styles.info}
        onLayout={(e) => {
          infoY.current = e.nativeEvent.layout.y;
          reportOwnerFrame();
        }}
      >
        <Text style={styles.title} numberOfLines={1}>
          {item.title}
        </Text>
        <View
          style={styles.row}
          onLayout={(e) => {
            rowXY.current = { x: e.nativeEvent.layout.x, y: e.nativeEvent.layout.y };
            reportOwnerFrame();
          }}
        >
          {/* Play-P0 (UGC): владелица → её публичный профиль (жалоба/блок там). Первый чип общего
              ряда (owner-правка 2026-07-16, 3-я итерация). Visual only — тап ловит жест деки по
              фрейму из onLayout. Скрытые профили (#41) приходят без owner_* — чипа нет. */}
          {item.owner_name && item.owner_id ? (
            <View
              style={styles.ownerChip}
              onLayout={(e) => {
                const { x, y, width: w, height: h } = e.nativeEvent.layout;
                chipFrame.current = { x, y, w, h };
                reportOwnerFrame();
              }}
            >
              {item.owner_avatar_url ? (
                <Img uri={item.owner_avatar_url} style={styles.ownerAvatar} />
              ) : (
                <View style={[styles.ownerAvatar, styles.ownerAvatarEmpty]}>
                  <Text style={styles.ownerInitial}>
                    {item.owner_name.slice(0, 1).toUpperCase()}
                  </Text>
                </View>
              )}
              <Text style={styles.ownerName} numberOfLines={1}>
                {item.owner_name}
              </Text>
            </View>
          ) : null}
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
          {/* B-45: «твой город» (own) избыточен — лента всегда в городе смотрящего; показываем чип
              только когда вещь в СОСЕДНЕМ районе («рядом»), это единственный полезный сигнал. */}
          {item.distance_bucket === 'neighbor' ? (
            <View style={styles.chip}>
              <Text style={styles.chipText}>{distanceLabel[item.distance_bucket]}</Text>
            </View>
          ) : null}
        </View>
        {/* B-05: neuro defect tags + optional note — factual context before a personal pickup. */}
        {defects.length > 0 ? (
          <View style={styles.row}>
            {defects.map((label) => (
              <View key={label} style={styles.defectChip}>
                <Text style={styles.defectText}>{label}</Text>
              </View>
            ))}
          </View>
        ) : null}
        {item.condition_note ? (
          <Text style={styles.note} numberOfLines={1}>
            {item.condition_note}
          </Text>
        ) : null}
      </View>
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
    paddingVertical: 7,
    paddingHorizontal: 14,
    // Если места всё же не хватит, ужимается ЭТА пилюля: число баллов с многоточием остаётся
    // читаемым фактом, а обрезанная иконка примерки перестаёт быть аффордансом.
    flexShrink: 1,
  },
  pointsText: { color: color.white, fontFamily: font.bold, fontSize: 14 },
  // Владелица: первый чип в общем ряду, та же высота 28px, но НЕ тот же материал — сплошной белый
  // с тёмным текстом (owner-правка 2026-07-16: полупрозрачный сливался с чипами категорий).
  // Непрозрачность отделяет «человека-ссылку» от translucent-фактов о вещи; контраст ink/white ≫ AA.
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
    width: 20,
    height: 20,
    borderRadius: 10,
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
  // D-46 try-on affordance now lives in the animated <TryOnBadge /> (premium sparkle shimmer).
  info: {
    position: 'absolute',
    left: 0,
    right: 0,
    // Sits just above the ~34px the straddling buttons overlap onto the card's bottom edge.
    bottom: 46,
    paddingHorizontal: 18,
    gap: 10,
  },
  // Тень вместо скрима: на тёмных фото не видна, на светлых не даёт заголовку раствориться.
  title: {
    color: color.white,
    fontFamily: font.bold,
    fontSize: 22,
    textShadowColor: 'rgba(0,0,0,0.45)',
    textShadowOffset: { width: 0, height: 1 },
    textShadowRadius: 6,
  },
  row: { flexDirection: 'row', gap: 8 },
  chip: { backgroundColor: 'rgba(255,255,255,0.22)', borderRadius: radius.pill, paddingVertical: 5, paddingHorizontal: 12 },
  chipText: { color: color.white, fontSize: 13, fontFamily: font.semibold },
  defectChip: { backgroundColor: 'rgba(0,0,0,0.32)', borderRadius: radius.pill, paddingVertical: 4, paddingHorizontal: 11 },
  defectText: { color: 'rgba(255,255,255,0.92)', fontSize: 12, fontFamily: font.medium },
  note: {
    color: 'rgba(255,255,255,0.86)',
    fontSize: 13,
    fontFamily: font.regular,
    textShadowColor: 'rgba(0,0,0,0.45)',
    textShadowOffset: { width: 0, height: 1 },
    textShadowRadius: 4,
  },
});
