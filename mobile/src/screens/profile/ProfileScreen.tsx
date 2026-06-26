import { useEffect, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';

import { getBalance } from '../../api/points';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import { useAuth } from '../../store/auth';
import { color, font, radius, space } from '../../theme';

/** One rule of the points loop. The colored sign teaches the system: green = ты отдаёшь, роза = ты берёшь. */
function Rule({ sign, tint, ink, title, body }: { sign: string; tint: string; ink: string; title: string; body: string }) {
  return (
    <View style={styles.rule}>
      <View style={[styles.sign, { backgroundColor: tint }]}>
        <Text style={[styles.signText, { color: ink }]}>{sign}</Text>
      </View>
      <View style={styles.ruleText}>
        <Text style={styles.ruleTitle}>{title}</Text>
        <Text style={styles.ruleBody}>{body}</Text>
      </View>
    </View>
  );
}

export function ProfileScreen() {
  const signOut = useAuth((s) => s.signOut);
  const [balance, setBalance] = useState<number | null>(null);

  useEffect(() => {
    getBalance()
      .then((b) => setBalance(b.balance))
      .catch(() => undefined);
  }, []);

  return (
    <Screen title="Профиль">
      <ScrollView contentContainerStyle={styles.body}>
        <View style={styles.balanceCard}>
          <Text style={styles.balanceLabel}>Баллы активности</Text>
          <Text style={styles.num}>{balance ?? '—'}</Text>
          <Text style={styles.balanceHelp}>
            Внутренняя метрика, не деньги. Растёт, когда твои вещи кто-то забирает.
          </Text>
        </View>

        <Text style={styles.sectionTitle}>Как это работает</Text>
        <View style={styles.rules}>
          <Rule
            sign="+"
            tint={color.giveTint}
            ink={color.giveDeep}
            title="Отдаёшь вещь"
            body="Как только её забрали — баллы становятся твоими."
          />
          <Rule
            sign="−"
            tint={color.accentTint}
            ink={color.accentDeep}
            title="Берёшь чужое"
            body="Баллы замораживаются, пока вещь у тебя в заявке."
          />
          <Rule
            sign="★"
            tint={color.surfaceSunk}
            ink={color.ink}
            title="Приходишь на встречу"
            body="Рейтинг надёжности растёт, и тебя выбирают чаще."
          />
        </View>

        <Button label="Выйти" variant="ghost" onPress={signOut} />
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { padding: space.gutter, gap: 16 },
  balanceCard: { backgroundColor: color.ink, borderRadius: radius.block, padding: 24, gap: 4 },
  balanceLabel: { color: 'rgba(255,255,255,0.62)', fontFamily: font.semibold, fontSize: 13, letterSpacing: 0.3 },
  num: { color: color.white, fontFamily: font.display, fontSize: 52, lineHeight: 58, letterSpacing: -1 },
  balanceHelp: { color: 'rgba(255,255,255,0.7)', fontFamily: font.regular, fontSize: 14, lineHeight: 20, marginTop: 4 },
  sectionTitle: { color: color.ink, fontFamily: font.bold, fontSize: 17, marginTop: 4 },
  rules: { gap: 12 },
  rule: { flexDirection: 'row', gap: 14, alignItems: 'flex-start' },
  sign: { width: 40, height: 40, borderRadius: 20, alignItems: 'center', justifyContent: 'center' },
  signText: { fontFamily: font.bold, fontSize: 20, lineHeight: 24 },
  ruleText: { flex: 1, gap: 2, paddingTop: 1 },
  ruleTitle: { color: color.ink, fontFamily: font.semibold, fontSize: 15 },
  ruleBody: { color: color.muted, fontFamily: font.regular, fontSize: 14, lineHeight: 20 },
});
