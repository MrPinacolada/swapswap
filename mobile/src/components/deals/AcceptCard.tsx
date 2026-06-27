import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { useCallback, useEffect, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { acceptDeal, declineDeal } from '../../api/deals';
import { useDeals } from '../../store/deals';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import { Button } from '../ui/Button';

/** Accept-gate sheet (D-18, R1). Auto-presents when a «Хочу забрать» request arrives over WS;
 * the giver vets the requester's trust-profile and accepts (HOLD + reserve) or declines. */
export function AcceptCard() {
  const insets = useSafeAreaInsets();
  const pending = useDeals((s) => s.pending);
  const dismiss = useDeals((s) => s.dismiss);
  const showToast = useToast((s) => s.show);
  const sheet = useRef<BottomSheetModal>(null);
  const [busy, setBusy] = useState<'accept' | 'decline' | null>(null);

  const head = pending[0] ?? null;

  useEffect(() => {
    if (head) sheet.current?.present();
    else sheet.current?.dismiss();
  }, [head]);

  const onAccept = async () => {
    if (!head) return;
    setBusy('accept');
    try {
      await acceptDeal(head.deal_id);
    } catch (e: unknown) {
      showToast(e instanceof ApiClientError ? e.message : 'Не получилось принять.');
    } finally {
      dismiss(head.deal_id);
      setBusy(null);
    }
  };

  const onDecline = async () => {
    if (!head) return;
    setBusy('decline');
    try {
      await declineDeal(head.deal_id);
    } catch {
      // item returns to the feed regardless
    } finally {
      dismiss(head.deal_id);
      setBusy(null);
    }
  };

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="none" />
    ),
    [],
  );

  return (
    <BottomSheetModal
      ref={sheet}
      enableDynamicSizing
      enablePanDownToClose={false}
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        {head ? (
          <>
            <Text style={styles.eyebrow}>Хотят забрать</Text>
            <Text style={styles.title} numberOfLines={2}>
              {head.item_title}
            </Text>
            <View style={styles.profile}>
              <View style={styles.avatar}>
                <Text style={styles.avatarText}>
                  {(head.requester.name ?? '?').slice(0, 1).toUpperCase()}
                </Text>
              </View>
              <View style={styles.profileText}>
                <Text style={styles.name}>{head.requester.name ?? 'Без имени'}</Text>
                <Text style={styles.rating}>★ {head.requester.rating.toFixed(1)}</Text>
              </View>
            </View>
            <Text style={styles.hint}>
              Прими, пока вещь ждёт — у тебя примерно 6 часов на ответ. Если что-то не так,
              можно отклонить без последствий.
            </Text>
            <Button
              label="Принять"
              onPress={() => void onAccept()}
              loading={busy === 'accept'}
              disabled={busy != null}
              style={styles.cta}
            />
            <Button label="Отклонить" variant="ghost" onPress={() => void onDecline()} disabled={busy != null} />
          </>
        ) : null}
      </BottomSheetView>
    </BottomSheetModal>
  );
}

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, gap: 10 },
  eyebrow: { fontFamily: font.semibold, fontSize: 13, color: color.accentDeep, letterSpacing: 0.3 },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  profile: { flexDirection: 'row', alignItems: 'center', gap: 12, marginVertical: 4 },
  avatar: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarText: { fontFamily: font.bold, fontSize: 18, color: color.accentDeep },
  profileText: { flex: 1, gap: 2 },
  name: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  rating: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  hint: { fontFamily: font.regular, fontSize: 14, lineHeight: 21, color: color.muted },
  cta: { marginTop: 4 },
});
