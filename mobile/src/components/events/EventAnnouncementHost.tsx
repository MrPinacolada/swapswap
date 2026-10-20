import { Ionicons } from '@expo/vector-icons';
import LottieView, { type AnimationObject } from 'lottie-react-native';
import { useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, AppState, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, { Easing, useAnimatedStyle, useSharedValue, withTiming } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { markEventSeen } from '../../api/events';
import { EVENT_WORDS, formatEventWhen } from '../../lib/eventTime';
import { haptics } from '../../lib/haptics';
import { navigationRef } from '../../navigation/ref';
import { useDailyLookPromo } from '../../store/dailyLookPromo';
import { useEvents } from '../../store/events';
import { color, dur, easeOut, font, radius, shadow, space } from '../../theme';

import bikeAnim from '../../assets/lottie/event-bike.json';

/**
 * First-time announcement overlay (D-49). A SEPARATE component from SignatureMomentHost by ux-gate
 * mandate — it shares only the technical scaffolding (RN <Modal>, safe-area, reduce-motion,
 * foreground-gating), never the celebration grammar: no Lottie/confetti, no full-bleed brand drench,
 * `haptics.arrive()` (NOT `moment()` — that stays exclusive to the two funnel peaks), a neutral
 * paper sheet, photo-first, invitation tone. Mounted once as a sibling of RootNavigator (App.tsx) so
 * its <Modal> floats above the tabs; navigates via navigationRef.
 *
 * Shows exactly once per event: the moment it presents it POSTs /events/{id}/seen (durable server
 * truth), and every dismissal path hands off to the Feed banner from then on.
 */
export function EventAnnouncementHost() {
  const current = useEvents((s) => s.current);
  const dismiss = useEvents((s) => s.dismissOverlay);
  const insets = useSafeAreaInsets();
  // Уступаем открытому анонсу образа дня (D-125). Не «отменяем», а ЖДЁМ: событие остаётся в
  // `current`, подписка реактивная, и как только анонс закроется, эффект отработает и покажет
  // анонс свопа. Без этого пара «анонс на экране → человек свернул и вернулся → прилетело
  // непросмотренное событие» клала одну модалку на другую, а разовый на всю жизнь показ оставался
  // молча погребённым под чужой. Обратную сторону (не показываться, пока занято) анонс проверяет
  // сам через `store/fullScreen.ts`; здесь закрыт стык «уже показан».
  const promoVisible = useDailyLookPromo((s) => s.visible);

  const [appActive, setAppActive] = useState(AppState.currentState === 'active');
  const [reduceMotion, setReduceMotion] = useState(false);
  const enter = useSharedValue(0);
  const presented = useRef<number | null>(null);

  useEffect(() => {
    let alive = true;
    void AccessibilityInfo.isReduceMotionEnabled().then((v) => alive && setReduceMotion(v));
    const sub = AccessibilityInfo.addEventListener('reduceMotionChanged', setReduceMotion);
    return () => {
      alive = false;
      sub.remove();
    };
  }, []);

  useEffect(() => {
    const sub = AppState.addEventListener('change', (s) => setAppActive(s === 'active'));
    return () => sub.remove();
  }, []);

  // Present once per event, only while foregrounded: soft haptic + record seen (server truth) +
  // run the entrance. Driver reset lives here (an effect), never during render.
  useEffect(() => {
    if (current == null || !appActive || promoVisible) return;
    if (presented.current === current.id) return;
    presented.current = current.id;
    haptics.arrive(); // ambient «пришёл анонс» — soft, never the funnel-peak `moment()`
    void markEventSeen(current.id).catch(() => undefined);
    if (reduceMotion) {
      enter.value = 1;
    } else {
      enter.value = 0;
      enter.value = withTiming(1, { duration: dur.d2, easing: Easing.bezier(...easeOut) });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current?.id, appActive, reduceMotion, promoVisible]);

  const enterStyle = useAnimatedStyle(() => ({
    opacity: enter.value,
    transform: [{ translateY: (1 - enter.value) * 16 }],
  }));

  if (current == null || promoVisible) return null;

  const onCta = () => {
    const id = current.id;
    dismiss();
    if (navigationRef.isReady()) navigationRef.navigate('EventDetail', { eventId: id });
  };

  return (
    <Modal
      transparent
      visible={current != null && appActive}
      animationType="fade"
      statusBarTranslucent
      onRequestClose={dismiss}
    >
      <Pressable
        style={[styles.sheet, { paddingTop: insets.top + space.md, paddingBottom: insets.bottom + space.lg }]}
        onPress={dismiss}
        accessibilityViewIsModal
        accessibilityLabel={`${EVENT_WORDS.label}: ${current.title}. Коснись, чтобы закрыть.`}
      >
        <Pressable
          // top живёт здесь, а не в styles.close: кнопка позиционирована абсолютно, а вертикальный
          // отступ шторки задан через paddingTop — padding абсолютное позиционирование не двигает,
          // поэтому при `top: 0` крестик прижимался к самой кромке и залезал на иконки статус-бара
          // (поймано на симуляторе 2026-08-21).
          style={[styles.close, { top: insets.top }]}
          onPress={dismiss}
          hitSlop={12}
          accessibilityRole="button"
          accessibilityLabel="Закрыть"
        >
          <Ionicons name="close" size={26} color={color.ink} />
        </Pressable>

        <Animated.View style={[styles.body, enterStyle]} pointerEvents="box-none">
          <View style={styles.kicker}>
            <Ionicons name="location-outline" size={14} color={color.accentDeep} />
            <Text style={styles.kickerText}>{EVENT_WORDS.kicker}</Text>
          </View>

          <View style={styles.hero}>
            <LottieView
              source={bikeAnim as unknown as AnimationObject}
              autoPlay={!reduceMotion}
              loop={!reduceMotion}
              progress={reduceMotion ? 0.5 : undefined}
              style={styles.lottie}
            />
          </View>

          <Text style={styles.title}>{current.title}</Text>

          <View style={styles.metaRow}>
            <Ionicons name="location-outline" size={16} color={color.muted} />
            <Text style={styles.meta}>{current.city}</Text>
          </View>
          <View style={styles.metaRow}>
            <Ionicons name="time-outline" size={16} color={color.muted} />
            <Text style={styles.meta}>{formatEventWhen(current.starts_at, current.ends_at)}</Text>
          </View>
        </Animated.View>

        <Animated.View style={[styles.ctaWrap, enterStyle]} pointerEvents="box-none">
          <Pressable style={styles.cta} onPress={onCta} accessibilityRole="button" accessibilityLabel="Подробнее">
            <Text style={styles.ctaText}>Подробнее</Text>
          </Pressable>
        </Animated.View>
      </Pressable>
    </Modal>
  );
}

const styles = StyleSheet.create({
  sheet: { flex: 1, backgroundColor: color.bg, paddingHorizontal: space.gutter },
  close: {
    position: 'absolute',
    right: space.gutter,
    width: 44,
    height: 44,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 2,
  },
  body: { flex: 1, justifyContent: 'center', alignItems: 'center', gap: space.sm },
  kicker: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    backgroundColor: color.accentTint,
    borderRadius: radius.pill,
    paddingVertical: 6,
    paddingHorizontal: 12,
    marginBottom: space.xs,
  },
  kickerText: { fontFamily: font.semibold, fontSize: 13, color: color.accentDeep },
  hero: {
    width: '100%',
    aspectRatio: 4 / 3,
    borderRadius: radius.xl,
    overflow: 'hidden',
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  lottie: { width: '100%', height: '100%' },
  title: {
    fontFamily: font.display,
    fontSize: 28,
    lineHeight: 34,
    letterSpacing: -0.8,
    color: color.ink,
    textAlign: 'center',
    marginTop: space.sm,
  },
  metaRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  meta: { fontFamily: font.medium, fontSize: 15, color: color.muted },
  ctaWrap: { alignItems: 'center' },
  cta: {
    backgroundColor: color.primaryDeep,
    borderRadius: radius.pill,
    paddingVertical: 16,
    paddingHorizontal: 40,
    minWidth: 240,
    alignItems: 'center',
    ...shadow.card,
  },
  ctaText: { fontFamily: font.bold, fontSize: 16, color: color.white },
});
