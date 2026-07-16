import { Ionicons } from '@expo/vector-icons';
import { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';

import { pointsLabel } from '../../lib/format';
import { conditionLabel, defectLabel, distanceLabel, sizeBadge } from '../../lib/itemText';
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
}

/** Big photo-dominant card for the swipe deck. Info sits on a dark bar at the bottom. */
export function SwipeCard({ item, photoIndex = 0, active = false }: Props) {
  const count = item.photos.length;
  const idx = Math.min(Math.max(photoIndex, 0), Math.max(count - 1, 0));
  const photo = item.photos[idx];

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

  return (
    <View style={styles.card}>
      {photo ? (
        // Пинч-зум «как на карте» (owner): peek-зум внутри окна карточки, отпустил — назад.
        <PinchZoom style={styles.photo}>
          <Img uri={photo} style={StyleSheet.absoluteFill} recyclingKey={`${item.id}-${idx}`} />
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
      <View style={styles.pointsPill} pointerEvents="none">
        <Text style={styles.pointsText}>{pointsLabel(item.price_points)}</Text>
      </View>
      {/* Play-P0 (UGC): владелица → её публичный профиль (жалоба/блок там). Visual only — тап
          ловит жест деки (нижне-правая зона), как у try-on: не дерётся с паном/фото-нав.
          Скрытые профили (#41) приходят без owner_* — пилюли нет. Низ-право + светлый стиль
          существующих чипов (owner-правка дизайна 2026-07-16). */}
      {item.owner_name && item.owner_id ? (
        <View style={styles.ownerPill} pointerEvents="none">
          {item.owner_avatar_url ? (
            <Img uri={item.owner_avatar_url} style={styles.ownerAvatar} />
          ) : (
            <View style={[styles.ownerAvatar, styles.ownerAvatarEmpty]}>
              <Text style={styles.ownerInitial}>{item.owner_name.slice(0, 1).toUpperCase()}</Text>
            </View>
          )}
          <Text style={styles.ownerName} numberOfLines={1}>
            {item.owner_name}
          </Text>
        </View>
      ) : null}
      {/* D-46: try-on affordance on fit-relevant groups. Visual only — the tap is caught by the
          deck's tap gesture (top-right hit-zone), so it never fights the swipe / photo-nav. */}
      {canTryOnGroup(item.group_key) ? <TryOnBadge /> : null}
      <View style={styles.info}>
        <Text style={styles.title} numberOfLines={1}>
          {item.title}
        </Text>
        <View style={styles.row}>
          {item.size ? (
            <View style={styles.chip}>
              <Text style={styles.chipText}>{sizeBadge(item.size)}</Text>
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
        {item.defect_flags.length > 0 ? (
          <View style={styles.row}>
            {item.defect_flags.map((f) => (
              <View key={f} style={styles.defectChip}>
                <Text style={styles.defectText}>{defectLabel[f] ?? f}</Text>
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
  pointsPill: {
    position: 'absolute',
    top: 22,
    left: 14,
    // B-32: deep-rose «Баллы» brand colour so the requested WHITE text reads (≈6:1 AA/AAA); white on
    // the medium accent was only ~3.2:1 (fails AA for this size).
    backgroundColor: color.primaryDeep,
    borderRadius: radius.pill,
    paddingVertical: 7,
    paddingHorizontal: 14,
    zIndex: 3,
  },
  pointsText: { color: color.white, fontFamily: font.bold, fontSize: 14 },
  // Владелица: низ-право, фикс-координаты от нижней кромки (тап-зона деки детерминирована).
  // Стиль — светлый полупрозрачный, как у чипов размера/состояния (единый язык карточки);
  // аватар с тонкой белой обводкой держит форму на любом фото.
  ownerPill: {
    position: 'absolute',
    right: 14,
    bottom: 46,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 7,
    backgroundColor: 'rgba(255,255,255,0.22)',
    borderRadius: radius.pill,
    paddingVertical: 4,
    paddingLeft: 4,
    paddingRight: 12,
    maxWidth: 170,
    zIndex: 3,
  },
  ownerAvatar: {
    width: 24,
    height: 24,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.65)',
  },
  ownerAvatarEmpty: {
    backgroundColor: color.primarySoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ownerInitial: { color: color.white, fontSize: 12, fontFamily: font.bold },
  ownerName: {
    color: color.white,
    fontSize: 13,
    fontFamily: font.semibold,
    textShadowColor: 'rgba(0,0,0,0.45)',
    textShadowOffset: { width: 0, height: 1 },
    textShadowRadius: 4,
  },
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
