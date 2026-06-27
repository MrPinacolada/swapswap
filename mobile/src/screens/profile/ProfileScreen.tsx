import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { deleteAccount } from '../../api/users';
import { GeoPicker } from '../../components/feed/GeoPicker';
import { Button } from '../../components/ui/Button';
import { ConfirmSheet } from '../../components/ui/ConfirmSheet';
import { Screen } from '../../components/ui/Screen';
import { POINTS_NOT_MONEY } from '../../lib/pointsText';
import { useAuth } from '../../store/auth';
import { usePoints } from '../../store/points';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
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
  const available = usePoints((s) => s.available);
  const held = usePoints((s) => s.held);
  const refresh = usePoints((s) => s.refresh);
  const city = useProfile((s) => s.district);
  const refreshProfile = useProfile((s) => s.refresh);
  const setDistrict = useProfile((s) => s.setDistrict);
  const showToast = useToast((s) => s.show);
  const geoRef = useRef<BottomSheetModal>(null);
  const deleteRef = useRef<BottomSheetModal>(null);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    void refresh();
    void refreshProfile();
  }, [refresh, refreshProfile]);

  const onConfirmDelete = useCallback(() => {
    setDeleting(true);
    deleteAccount()
      .then(() => {
        deleteRef.current?.dismiss();
        signOut(); // RootNavigator drops back to the consent / phone flow
      })
      .catch((e: unknown) => {
        deleteRef.current?.dismiss();
        if (e instanceof ApiClientError && e.status === 409) {
          showToast('Сначала заверши активные сделки.');
        } else {
          showToast('Не получилось удалить аккаунт. Попробуй позже.');
        }
      })
      .finally(() => setDeleting(false));
  }, [signOut, showToast]);

  return (
    <Screen title="Профиль">
      <ScrollView contentContainerStyle={styles.body}>
        <View style={styles.balanceCard}>
          <Text style={styles.balanceLabel}>Баллы активности</Text>
          <Text style={styles.num}>{available ?? '—'}</Text>
          {held > 0 ? (
            <Text style={styles.held}>{held} зарезервировано по активной сделке</Text>
          ) : null}
          <Text style={styles.balanceHelp}>
            Растут, когда твои вещи кто-то забирает.
          </Text>
          {/* D-14: mandatory non-monetary framing (ст. 572 ГК / ToS). Never кошелёк/счёт/деньги. */}
          <Text style={styles.balanceLegal}>{POINTS_NOT_MONEY}</Text>
        </View>

        <Pressable style={styles.cityRow} onPress={() => geoRef.current?.present()}>
          <View>
            <Text style={styles.cityLabel}>Город</Text>
            <Text style={styles.cityValue}>{city ?? 'не выбран'}</Text>
          </View>
          <Text style={styles.cityAction}>Сменить</Text>
        </Pressable>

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

        {/* Destructive, so it sits last and quiet (muted text-link, away from thumb-reach).
            The confirm sheet carries the warning; the irreversibility is spelled out there. */}
        <Pressable
          style={styles.deleteRow}
          onPress={() => deleteRef.current?.present()}
          hitSlop={8}
          accessibilityRole="button"
          accessibilityLabel="Удалить аккаунт"
        >
          <Text style={styles.deleteText}>Удалить аккаунт</Text>
        </Pressable>
      </ScrollView>

      <GeoPicker ref={geoRef} onPicked={(c) => setDistrict(c)} />
      <ConfirmSheet
        ref={deleteRef}
        title="Удалить аккаунт?"
        body="История и баллы пропадут. Это необратимо."
        primaryLabel="Да, удалить аккаунт"
        cancelLabel="Не удалять"
        onConfirm={onConfirmDelete}
        busy={deleting}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { padding: space.gutter, gap: 16 },
  balanceCard: { backgroundColor: color.ink, borderRadius: radius.block, padding: 24, gap: 4 },
  balanceLabel: { color: 'rgba(255,255,255,0.62)', fontFamily: font.semibold, fontSize: 13, letterSpacing: 0.3 },
  num: { color: color.white, fontFamily: font.display, fontSize: 52, lineHeight: 58, letterSpacing: -1 },
  held: { color: color.accent, fontFamily: font.semibold, fontSize: 14, marginTop: 2 },
  balanceHelp: { color: 'rgba(255,255,255,0.7)', fontFamily: font.regular, fontSize: 14, lineHeight: 20, marginTop: 4 },
  balanceLegal: {
    color: 'rgba(255,255,255,0.78)',
    fontFamily: font.medium,
    fontSize: 13,
    lineHeight: 19,
    marginTop: 12,
    paddingTop: 12,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: 'rgba(255,255,255,0.18)',
  },
  cityRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: color.line,
    paddingVertical: 14,
    paddingHorizontal: 18,
  },
  cityLabel: { color: color.muted, fontFamily: font.medium, fontSize: 13 },
  cityValue: { color: color.ink, fontFamily: font.semibold, fontSize: 17, marginTop: 2 },
  cityAction: { color: color.primaryDeep, fontFamily: font.semibold, fontSize: 15 },
  sectionTitle: { color: color.ink, fontFamily: font.bold, fontSize: 17, marginTop: 4 },
  rules: { gap: 12 },
  rule: { flexDirection: 'row', gap: 14, alignItems: 'flex-start' },
  sign: { width: 40, height: 40, borderRadius: 20, alignItems: 'center', justifyContent: 'center' },
  signText: { fontFamily: font.bold, fontSize: 20, lineHeight: 24 },
  ruleText: { flex: 1, gap: 2, paddingTop: 1 },
  ruleTitle: { color: color.ink, fontFamily: font.semibold, fontSize: 15 },
  ruleBody: { color: color.muted, fontFamily: font.regular, fontSize: 14, lineHeight: 20 },
  deleteRow: { minHeight: 44, alignItems: 'center', justifyContent: 'center', marginTop: 4 },
  deleteText: { color: color.muted, fontFamily: font.medium, fontSize: 14 },
});
