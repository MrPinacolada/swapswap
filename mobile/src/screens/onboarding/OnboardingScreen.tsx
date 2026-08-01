import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { AnimatedNumber } from '../../components/points/AnimatedNumber';
import { Button } from '../../components/ui/Button';
import type { RootStackParamList } from '../../navigation/types';
import { useOnboarding } from '../../store/onboarding';
import { color, font, radius, space } from '../../theme';

type Props = NativeStackScreenProps<RootStackParamList, 'Onboarding'>;

/** Owner-supplied copy (2026-07-25). The wallet card mirrors the landing PointsSection: an
 * ILLUSTRATIVE ledger (give ⇄ take), not the viewer's real balance — the example rows make that
 * self-evident, and «20 дарим на старте» states the real signup bonus (D-01, alpha=20).
 *
 * ⚠️ Число ЗАХАРДКОЖЕНО и обязано совпадать с `signup_bonus_points` в backend/app/core/config.py.
 * Оно уже расходилось: конфиг ушёл с 30 на 20 (owner-directed, коммит e782751), а этот экран,
 * лендинг и ToS остались на старых числах — приложение обещало новичку 30, начислялось 20
 * (owner заметил 2026-07-31). Значение env-overridable (SIGNUP_BONUS_POINTS), то есть способно
 * разъехаться и без деплоя. При следующей правке бонуса пройти по всем четырём поверхностям. */
const LEDGER = [
  { label: 'Бонус за старт', amount: 20, kind: 'give' as const },
  { label: 'Отдала пальто', amount: 15, kind: 'give' as const },
  { label: 'Взяла кофту', amount: -7, kind: 'take' as const },
];
const BALANCE = LEDGER.reduce((s, r) => s + r.amount, 0); // 28

const RULES = [
  'Отдала вещь — получила баллы',
  'Взяла вещь — списались баллы',
  'Начисление и списание происходят по факту встречи и передачи',
];

/** The landing's «твой баланс» wallet — a slice of the app's balance screen that shows the
 * give ⇄ take mechanic with round example numbers. */
function WalletCard() {
  return (
    <View style={styles.wallet}>
      <View style={styles.walletHead}>
        <Text style={styles.walletBrand}>SWAP</Text>
        <View style={styles.walletChip}>
          <Text style={styles.walletChipText}>твой баланс</Text>
        </View>
      </View>
      <View style={styles.walletBalance}>
        <AnimatedNumber value={BALANCE} style={styles.walletNum} />
        <Text style={styles.walletUnit}>баллов{'\n'}активности</Text>
      </View>
      <View style={styles.ledger}>
        {LEDGER.map((l) => (
          <View key={l.label} style={styles.lrow}>
            <Text style={styles.lLabel}>{l.label}</Text>
            <View style={[styles.amt, l.kind === 'give' ? styles.amtGive : styles.amtTake]}>
              <Text style={[styles.amtText, l.kind === 'give' ? styles.amtTextGive : styles.amtTextTake]}>
                {l.amount > 0 ? `+${l.amount}` : l.amount}
              </Text>
            </View>
          </View>
        ))}
      </View>
      <Text style={styles.walletFoot}>
        <Text style={styles.walletFootBold}>20</Text> дарим на старте, первую вещь берёшь сразу
      </Text>
    </View>
  );
}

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
 * Post-auth interstitial (shown once per install, after CodeScreen + the signup bonus, before Tabs).
 * Slide 1: the points economy (give ⇄ take) with the landing's wallet ledger. Slide 2: how to take
 * a thing. The OS back gesture is disabled at the navigator (gestureEnabled: false) so it can't
 * return to the auth flow.
 */
export function OnboardingScreen({ navigation }: Props) {
  const insets = useSafeAreaInsets();
  const [page, setPage] = useState<0 | 1>(0);
  const markSeen = useOnboarding((s) => s.markSeen);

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

      <ScrollView contentContainerStyle={styles.body} showsVerticalScrollIndicator={false}>
        {page === 0 ? (
          <>
            <Text style={styles.heading}>Отдай, что не носишь{'\n'}Забери, что понравится</Text>
            <Text style={styles.lead}>Обмен одеждой за баллы, а не за деньги.</Text>

            <WalletCard />

            <View style={styles.rules}>
              {RULES.map((r) => (
                <Text key={r} style={styles.ruleLine}>
                  {r}
                </Text>
              ))}
            </View>

            {/* D-14: mandatory non-monetary framing (ст. 572 ГК / ToS) — owner's wording. */}
            <Text style={styles.footer}>
              Баллы нельзя купить, продать или перевести — это счёт активности, не валюта и не кошелёк.
            </Text>
          </>
        ) : (
          <>
            <Text style={styles.heading}>Как забрать вещь</Text>
            <Text style={styles.lead}>
              Когда понравилась одежда из ленты: свайпни её вправо, добавь в избранное и нажми
              «Хочу забрать». Хозяйка подтвердит, что отдаёт вещь тебе, и вы договоритесь о встрече.
            </Text>

            <View style={styles.steps}>
              <Step index={1} title="Добавь в избранное" />
              <Step index={2} title="Нажми «Хочу забрать»" />
              <Step index={3} title="Договорись о встрече" />
            </View>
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

  body: { paddingHorizontal: space.gutter, paddingTop: space.lg, paddingBottom: space.xl, gap: 16 },
  heading: { fontFamily: font.display, fontSize: 28, lineHeight: 33, letterSpacing: -0.8, color: color.ink },
  lead: { fontFamily: font.regular, fontSize: 16, lineHeight: 24, color: color.muted, maxWidth: 360 },

  // ── Wallet card (mirrors landing PointsSection) ──
  wallet: {
    backgroundColor: color.surface,
    borderRadius: radius.block,
    borderWidth: 1,
    borderColor: color.line,
    padding: 22,
    marginTop: 2,
  },
  walletHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  walletBrand: { fontFamily: font.display, fontSize: 18, letterSpacing: -0.5, color: color.primaryDeep },
  walletChip: {
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingVertical: 5,
    paddingHorizontal: 12,
  },
  walletChipText: { fontFamily: font.semibold, fontSize: 12, color: color.muted },
  walletBalance: { flexDirection: 'row', alignItems: 'baseline', gap: 10, marginTop: 14 },
  walletNum: { fontFamily: font.display, fontSize: 60, lineHeight: 60, letterSpacing: -2, color: color.primaryDeep },
  walletUnit: { fontFamily: font.semibold, fontSize: 13, lineHeight: 16, color: color.muted },
  ledger: { marginTop: 16, gap: 0 },
  lrow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
    paddingVertical: 11,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: color.line,
  },
  lLabel: { fontFamily: font.medium, fontSize: 15, color: color.ink },
  amt: { borderRadius: radius.pill, paddingVertical: 4, paddingHorizontal: 11 },
  amtGive: { backgroundColor: color.giveTint },
  amtTake: { backgroundColor: color.accentTint },
  amtText: { fontFamily: font.bold, fontSize: 14 },
  amtTextGive: { color: color.giveDeep },
  amtTextTake: { color: color.accentDeep },
  walletFoot: { fontFamily: font.regular, fontSize: 13, lineHeight: 19, color: color.muted, marginTop: 16 },
  walletFootBold: { fontFamily: font.bold, color: color.accentDeep },

  // ── Rule lines (compact recap under the wallet) ──
  rules: { marginTop: 2 },
  ruleLine: {
    fontFamily: font.medium,
    fontSize: 14,
    lineHeight: 20,
    color: color.ink,
    paddingVertical: 8,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: color.line,
  },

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

  // ── Slide 2 steps ──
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

  cta: { paddingHorizontal: space.gutter, paddingTop: space.sm, backgroundColor: color.bg },
});
