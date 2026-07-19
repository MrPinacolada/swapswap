import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useEffect, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Button } from '../../components/ui/Button';
import { pointsLabel } from '../../lib/format';
import { POINTS_NOT_MONEY } from '../../lib/pointsText';
import type { RootStackParamList } from '../../navigation/types';
import { useOnboarding } from '../../store/onboarding';
import { usePoints } from '../../store/points';
import { color, font, radius, space } from '../../theme';

type Props = NativeStackScreenProps<RootStackParamList, 'Onboarding'>;

/** The signup bonus (D-01, ×3 scale). Used as the teaser fallback before the live balance loads;
 * right after the first verification the real balance equals exactly this. */
const SIGNUP_BONUS = 9;

/** One step of the «как забрать» flow. Colored sign teaches the system: розовый = действие к вещи. */
function Step({ index, title }: { index: number; title: string }) {
  return (
    <View style={styles.step}>
      <View style={styles.stepNum}>
        <Text style={styles.stepNumText}>{index}</Text>
      </View>
      <Text style={styles.stepText}>{title}</Text>
    </View>
  );
}

/** Two dots; the active one stretches into a pill (movement = progress, not a third state). */
function ProgressDots({ page }: { page: 0 | 1 }) {
  return (
    <View style={styles.dots} accessibilityRole="progressbar" accessibilityValue={{ min: 1, max: 2, now: page + 1 }}>
      <View style={[styles.dot, page === 0 && styles.dotActive]} />
      <View style={[styles.dot, page === 1 && styles.dotActive]} />
    </View>
  );
}

/**
 * Post-auth interstitial (shown once per install, after CodeScreen + SIGNUP_BONUS, before Tabs).
 * Two screens: the points loop (taker → giver) with a balance teaser, then how to take a thing.
 * The OS back gesture is disabled at the navigator (gestureEnabled: false) so it can't return to
 * the auth flow. The footer line (D-14) is mandatory on any points surface (ст. 572 ГК / ToS).
 */
export function OnboardingScreen({ navigation }: Props) {
  const insets = useSafeAreaInsets();
  const [page, setPage] = useState<0 | 1>(0);
  const markSeen = useOnboarding((s) => s.markSeen);
  // Live balance if the points store is already warm; otherwise the known signup bonus.
  const available = usePoints((s) => s.available);
  const refreshPoints = usePoints((s) => s.refresh);
  const teaser = available ?? SIGNUP_BONUS;

  // Pull the real balance once so the teaser shows the user's actual «9», not just the constant.
  useEffect(() => {
    void refreshPoints();
  }, [refreshPoints]);

  const finish = () => {
    markSeen(); // RootNavigator drops the Onboarding screen and lands on the Tabs
    // B-12: Tabs now carries nested params, so name the landing tab explicitly (Feed = the home).
    navigation.replace('Tabs', { screen: 'Feed' });
  };

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.topBar}>
        <ProgressDots page={page} />
        <Pressable onPress={finish} hitSlop={10} accessibilityRole="button" style={styles.skip}>
          <Text style={styles.skipText}>Пропустить</Text>
        </Pressable>
      </View>

      <ScrollView
        contentContainerStyle={styles.body}
        showsVerticalScrollIndicator={false}
      >
        {page === 0 ? (
          <>
            <Text style={styles.heading}>Отдай, чтобы брать</Text>
            <Text style={styles.lead}>
              Когда ты отдашь вещь и встретишься с получателем, баллы начислятся. Их тратишь, чтобы
              забирать чужие вещи.
            </Text>

            {/* Drenched «Баллы» block — the system figure. Big Unbounded number, on-deep text. */}
            <View style={styles.teaser}>
              <Text style={styles.teaserLabel}>Уже у тебя</Text>
              <Text style={styles.teaserNum}>{teaser}</Text>
              <Text style={styles.teaserUnit}>{pointsLabel(teaser).replace(`${teaser} `, '')}</Text>
              <Text style={styles.teaserHint}>Стартовый бонус за то, что ты с нами.</Text>
            </View>

            <Text style={styles.footer}>Баллы активности — это твой показатель активности, а не деньги.</Text>
          </>
        ) : (
          <>
            <Text style={styles.heading}>Как забрать вещь</Text>
            <Text style={styles.lead}>
              Понравилась вещь, добавь в избранное и нажми «Хочу забрать». Хозяйка выберет получателя,
              а дальше вы встретитесь рядом.
            </Text>

            <View style={styles.steps}>
              <Step index={1} title="Добавь в избранное" />
              <Step index={2} title="Нажми «Хочу забрать»" />
              <Step index={3} title="Встреться рядом" />
            </View>

            <Text style={styles.footer}>{POINTS_NOT_MONEY}</Text>
          </>
        )}
      </ScrollView>

      {/* Sticky CTA, safe-area padded — primary action in the thumb zone. */}
      <View style={[styles.cta, { paddingBottom: insets.bottom + space.md }]}>
        {page === 0 ? (
          <Button label="Дальше" onPress={() => setPage(1)} />
        ) : (
          <Button label="Начать" onPress={finish} />
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space.gutter,
    paddingTop: space.md,
  },
  dots: { flexDirection: 'row', gap: 6, alignItems: 'center' },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: color.line },
  dotActive: { width: 22, backgroundColor: color.primaryDeep },
  skip: { minHeight: 44, justifyContent: 'center', paddingLeft: 12 },
  skipText: { fontFamily: font.medium, fontSize: 15, color: color.muted },

  body: { paddingHorizontal: space.gutter, paddingTop: space.xl, gap: 16 },
  heading: { fontFamily: font.display, fontSize: 30, lineHeight: 34, letterSpacing: -1, color: color.ink },
  lead: { fontFamily: font.regular, fontSize: 16, lineHeight: 24, color: color.muted, maxWidth: 340 },

  teaser: {
    backgroundColor: color.primaryDeep,
    borderRadius: radius.block,
    paddingVertical: 28,
    paddingHorizontal: 24,
    marginTop: 8,
    alignItems: 'flex-start',
  },
  teaserLabel: { fontFamily: font.semibold, fontSize: 13, color: color.onDeepMuted, letterSpacing: 0.3 },
  teaserNum: { fontFamily: font.display, fontSize: 64, lineHeight: 68, letterSpacing: -2, color: color.onDeep, marginTop: 4 },
  teaserUnit: { fontFamily: font.semibold, fontSize: 18, color: color.onDeepAccent, marginTop: -4 },
  teaserHint: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.onDeepMuted, marginTop: 10 },

  steps: { gap: 14, marginTop: 4 },
  step: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  stepNum: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepNumText: { fontFamily: font.bold, fontSize: 18, color: color.accentDeep },
  stepText: { flex: 1, fontFamily: font.semibold, fontSize: 16, color: color.ink },

  footer: {
    fontFamily: font.medium,
    fontSize: 13,
    lineHeight: 19,
    color: color.muted,
    marginTop: 8,
    paddingTop: 14,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: color.line,
  },

  cta: { paddingHorizontal: space.gutter, paddingTop: space.sm, backgroundColor: color.bg },
});
