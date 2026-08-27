import { Ionicons } from '@expo/vector-icons';
import LottieView, { type AnimationObject } from 'lottie-react-native';
import { useEffect, useRef, useState } from 'react';
import {
  AccessibilityInfo,
  AppState,
  Image,
  Modal,
  Pressable,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useSharedValue,
  withSpring,
  withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getDealPartner, getMyDeals } from '../../api/deals';
import { pointsLabel } from '../../lib/format';
import { haptics } from '../../lib/haptics';
import { noteRewardMoment } from '../../lib/momentSession';
import { navigationRef } from '../../navigation/ref';
import { useDeals } from '../../store/deals';
import { type MomentKind, useSignatureMoment } from '../../store/signatureMoment';
import { color, dur, easeOut, font, radius, shadow, space } from '../../theme';
import type { Deal } from '../../types/deal';
import { AnimatedNumber } from '../points/AnimatedNumber';

import chosenAnim from '../../assets/lottie/chosen.json';
import itemHomeAnim from '../../assets/lottie/item-home.json';

// Per-kind ceremony config. bg = the full-bleed drench; glow = a low-opacity disc behind the Lottie
// (depth without a gradient/blur dependency). Lottie sources are the owner's supplied assets.
const CFG: Record<
  MomentKind,
  { bg: string; glow: string; lottie: AnimationObject; title: string }
> = {
  chosen: {
    bg: color.primaryDeep,
    glow: color.accent,
    lottie: chosenAnim as unknown as AnimationObject,
    title: 'Тебя выбрали',
  },
  itemHome: {
    bg: color.giveDeep,
    glow: color.give,
    lottie: itemHomeAnim as unknown as AnimationObject,
    title: 'Вещь дома',
  },
};

interface Card {
  deal: Deal | null;
  title: string | null;
  photo: string | null;
  partner: string | null; // nominative first name (ux-gate #8: no phone/geo, first name in copy)
  // D-48: pre-declined forms from the backend; null → fall back to the nominative `partner`.
  dative: string | null;
  genitive: string | null;
  instrumental: string | null;
}

/** The full-screen ceremony for the two signature peaks (#37 «Тебя выбрали» / #13 «Вещь дома, +N»).
 * Mounted once as a sibling of RootNavigator (App.tsx) so its native <Modal> floats above the tab
 * bar and any bottom sheet. Driven by the signatureMoment store; the WS handler only enqueues.
 *
 * ux-gate guardrails baked in: presents only while the app is foregrounded (queued moments wait for
 * return, so the haptic + auto-dismiss don't fire against a black screen); tap-anywhere + a visible
 * close control; reduced-motion swaps the Lottie for a static frame and snaps the odometer;
 * best-effort data fetch with graceful fallbacks; RN core <Modal> (not a bottom sheet → dodges the
 * B-13/B-55 gesture-bug class). */
export function SignatureMomentHost() {
  const current = useSignatureMoment((s) => s.current);
  const dismiss = useSignatureMoment((s) => s.dismiss);
  const insets = useSafeAreaInsets();

  const [appActive, setAppActive] = useState(AppState.currentState === 'active');
  const [reduceMotion, setReduceMotion] = useState(false);
  const [card, setCard] = useState<Card | null>(null);
  const [rollTo, setRollTo] = useState(0); // odometer target; reset to 0 per moment so +N rolls up (#15)
  const [shownKey, setShownKey] = useState<number | null>(null);

  const enter = useSharedValue(0);
  const pop = useSharedValue(0);
  const presentedKey = useRef<number | null>(null);

  // Reset per-moment UI state the instant a new moment takes the slot — the React-endorsed
  // set-state-during-render pattern (not an effect), so a stale card / odometer value never flashes
  // for the incoming moment.
  if (current != null && current.key !== shownKey) {
    setShownKey(current.key);
    setCard(null);
    setRollTo(0);
  }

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

  // Fetch the ceremony card (partner first name + item photo/title). Best-effort — the moment still
  // fires with fallback copy if either call fails. getDealPartner returns the OTHER participant, so
  // it is the giver for #37 and the receiver for #13.
  useEffect(() => {
    if (current == null) return;
    let ignore = false;
    const { dealId } = current;
    void (async () => {
      const [deals, partner] = await Promise.all([
        getMyDeals('all').catch(() => [] as Deal[]),
        getDealPartner(dealId).catch(() => null),
      ]);
      if (ignore) return;
      const deal = deals.find((d) => d.id === dealId) ?? null;
      const first = partner?.name ? (partner.name.trim().split(/\s+/)[0] ?? null) : null;
      setCard({
        deal,
        title: deal?.item_title ?? null,
        photo: deal?.item_photo_url ?? null,
        partner: first,
        dative: partner?.name_dative ?? null,
        genitive: partner?.name_genitive ?? null,
        instrumental: partner?.name_instrumental ?? null,
      });
    })();
    return () => {
      ignore = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current?.key, current?.dealId]);

  // Present sequence: fire the haptic + entrance ONCE per moment, (re)arm the auto-dismiss timer
  // whenever the moment is visible. Runs only while foregrounded (ux-gate #2).
  useEffect(() => {
    if (current == null || !appActive) return;
    const timers: ReturnType<typeof setTimeout>[] = [];
    const firstTime = presentedKey.current !== current.key;
    if (firstTime) {
      presentedKey.current = current.key;
      haptics.moment(); // the one haptic these two peaks own (lib/haptics.ts)
      // D-125: в этом запуске награда уже была. Анонс образа дня после неё не поднимется —
      // модалка-реклама сразу за модалкой-наградой обесценивает награду (мандат ux-гейта).
      noteRewardMoment();
      if (reduceMotion) {
        enter.value = 1;
        pop.value = 1;
      } else {
        enter.value = 0;
        pop.value = 0;
        enter.value = withTiming(1, { duration: dur.d3, easing: Easing.bezier(...easeOut) });
        pop.value = withSpring(1, { damping: 12, stiffness: 140 });
      }
    }
    // Arm the +N odometer roll INDEPENDENTLY of firstTime, so a background→foreground inside the
    // roll window re-arms it instead of leaving the number stuck at +0. The `rollTo !== credit`
    // guard makes the post-roll re-run (rollTo is a dep) a no-op. reduce-motion snaps via render.
    if (
      !reduceMotion &&
      current.kind === 'itemHome' &&
      current.credit != null &&
      rollTo !== current.credit
    ) {
      const target = current.credit;
      timers.push(setTimeout(() => setRollTo(target), firstTime ? 650 : 0));
    }
    const runMs = current.kind === 'chosen' ? 3600 : 6400; // ≈ Lottie natural run + a beat
    timers.push(setTimeout(dismiss, reduceMotion ? 4200 : runMs));
    return () => timers.forEach(clearTimeout);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current?.key, appActive, reduceMotion, rollTo]);

  const enterStyle = useAnimatedStyle(() => ({
    opacity: enter.value,
    transform: [{ translateY: (1 - enter.value) * 18 }],
  }));
  const popStyle = useAnimatedStyle(() => ({
    transform: [{ scale: 0.9 + pop.value * 0.1 }, { rotate: `${(1 - pop.value) * -4}deg` }],
  }));

  if (current == null) return null;
  const cfg = CFG[current.kind];
  const partner = card?.partner ?? null;
  // D-48: grammatical case forms (backend-declined); each degrades to the nominative first name.
  const dative = card?.dative ?? partner;
  const genitive = card?.genitive ?? partner;
  const instrumental = card?.instrumental ?? partner;
  const isChosen = current.kind === 'chosen';
  const creditWord = current.credit != null ? pointsLabel(current.credit).replace(/^\S+\s*/, '') : '';

  const ctaLabel = isChosen ? (dative ? `Написать ${dative}` : 'Открыть сделку') : 'Отдать ещё';
  const subline = isChosen
    ? instrumental
      ? `Договоритесь с ${instrumental} о встрече`
      : 'Договоритесь о встрече'
    : genitive
      ? `${card?.title ? `«${card.title}» ` : 'Вещь '}теперь у ${genitive}`
      : 'Твою вещь забрали — спасибо, что отдаёшь';

  const onCta = () => {
    const deal = card?.deal ?? null;
    dismiss();
    if (!navigationRef.isReady()) return;
    if (isChosen) {
      if (deal) navigationRef.navigate('DealChat', { deal });
      else {
        useDeals.getState().setFavTab('deals');
        navigationRef.navigate('Tabs', { screen: 'Favorites' });
      }
    } else {
      navigationRef.navigate('Tabs', { screen: 'Give' }); // repeat-giving hook
    }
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
        style={[styles.backdrop, { backgroundColor: cfg.bg }]}
        onPress={dismiss}
        accessibilityViewIsModal
        accessibilityLabel={`${cfg.title}. Коснись, чтобы закрыть.`}
      >
        <View pointerEvents="none" style={[styles.glow, { backgroundColor: cfg.glow }]} />

        <Pressable
          style={[styles.close, { top: insets.top + space.sm }]}
          onPress={dismiss}
          hitSlop={12}
          accessibilityRole="button"
          accessibilityLabel="Закрыть"
        >
          <Ionicons name="close" size={26} color={color.onAccent} />
        </Pressable>

        <View style={styles.center} pointerEvents="box-none">
          {reduceMotion ? (
            <LottieView source={cfg.lottie} autoPlay={false} loop={false} progress={0.65} style={styles.lottie} />
          ) : (
            <LottieView source={cfg.lottie} autoPlay loop={false} style={styles.lottie} />
          )}

          <Animated.View style={[styles.photoCard, popStyle, shadow.float]}>
            {card?.photo ? (
              <Image source={{ uri: card.photo }} style={styles.photo} resizeMode="cover" />
            ) : (
              <View style={[styles.photo, { backgroundColor: cfg.glow }]} />
            )}
            {card?.title ? (
              <Text style={styles.photoTitle} numberOfLines={1}>
                {card.title}
              </Text>
            ) : null}
          </Animated.View>

          <Animated.View style={[styles.copy, enterStyle]} pointerEvents="box-none">
            <Text style={styles.title}>{cfg.title}</Text>

            {!isChosen && current.credit != null ? (
              <View style={styles.creditRow}>
                <Text style={styles.creditPlus}>+</Text>
                <AnimatedNumber
                  value={reduceMotion ? (current.credit ?? 0) : rollTo}
                  style={styles.creditNum}
                  duration={reduceMotion ? 0 : 950}
                />
                <Text style={styles.creditWord}> {creditWord}</Text>
              </View>
            ) : null}

            <Text style={styles.subline}>{subline}</Text>
          </Animated.View>
        </View>

        <Animated.View
          style={[styles.ctaWrap, { bottom: insets.bottom + space.lg }, enterStyle]}
          pointerEvents="box-none"
        >
          <Pressable style={styles.cta} onPress={onCta} accessibilityRole="button" accessibilityLabel={ctaLabel}>
            <Text style={[styles.ctaText, { color: cfg.bg }]}>{ctaLabel}</Text>
          </Pressable>
        </Animated.View>
      </Pressable>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, overflow: 'hidden' },
  glow: {
    position: 'absolute',
    width: 520,
    height: 520,
    borderRadius: 260,
    opacity: 0.26,
    top: -60,
    alignSelf: 'center',
  },
  close: { position: 'absolute', right: space.gutter, width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  // flex:1 fills the screen and centres the content in the band between the close button and the
  // CTA — the generous paddingBottom reserves the CTA zone so the subline can't crowd the button.
  center: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: space.md,
    paddingTop: 56,
    paddingBottom: 148,
  },
  // height hugs the animation content (the Lottie letterboxes in a square box, leaving dead space
  // above the photo card); 200 removes the vertical gap for both assets.
  lottie: { width: 240, height: 200 },
  photoCard: { backgroundColor: color.white, borderRadius: radius.lg, padding: space.sm, alignItems: 'center', width: 200 },
  photo: { width: 176, height: 176, borderRadius: radius.md, backgroundColor: color.surfaceSunk },
  photoTitle: { fontFamily: font.semibold, fontSize: 13, color: color.ink, marginTop: space.sm, maxWidth: 176, textAlign: 'center' },
  copy: { alignItems: 'center' },
  title: {
    fontFamily: font.display,
    fontSize: 40,
    lineHeight: 46,
    letterSpacing: -1.2,
    color: color.onAccent,
    textAlign: 'center',
    marginTop: space.sm,
  },
  creditRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', marginTop: space.sm },
  creditPlus: { fontFamily: font.display, fontSize: 32, color: color.onAccent, marginRight: 2 },
  creditNum: { fontFamily: font.display, fontSize: 52, lineHeight: 58, color: color.onAccent },
  creditWord: { fontFamily: font.semibold, fontSize: 18, color: color.onAccent, opacity: 0.92 },
  subline: {
    fontFamily: font.medium,
    fontSize: 16,
    lineHeight: 22,
    color: color.onAccent,
    opacity: 0.92,
    textAlign: 'center',
    marginTop: space.sm,
    maxWidth: 320,
  },
  ctaWrap: { position: 'absolute', left: space.gutter, right: space.gutter, alignItems: 'center' },
  cta: {
    backgroundColor: color.white,
    borderRadius: radius.pill,
    paddingVertical: 15,
    paddingHorizontal: 32,
    minWidth: 220,
    alignItems: 'center',
    ...shadow.card,
  },
  ctaText: { fontFamily: font.bold, fontSize: 16 },
});
