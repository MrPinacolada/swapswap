import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { acceptDeal, declineDeal } from '../../api/deals';
import { requestCountdownLabel } from '../../lib/deal';
import { trustLine } from '../../lib/format';
import { useDeals } from '../../store/deals';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import type { IncomingRequest } from '../../types/deal';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';

export interface AcceptCardHandle {
  open: (req: IncomingRequest) => void;
}

// Fixed snap point (stable module ref). `enableDynamicSizing` collapses to ~0 height on this stack
// (RN New Arch + gorhom 5.2.14); explicit snapPoints — like the proven FavoriteDetailSheet.
const SNAP_POINTS = ['54%'];

interface Props {
  /** Called after accept/decline resolves so the host can refresh the deals list (the giver's
   * row flips REQUESTED → AGREED / disappears; no WS event reaches the giver for their own action). */
  onResolved?: () => void;
  /** #41: tap the requester's profile row → open their public profile («что ещё отдаёт»). */
  onOpenProfile?: (userId: number) => void;
}

/** Accept-gate sheet (D-18 / D-39). Presented IMPERATIVELY from the «Хотят забрать» row tap —
 * `present()` fired from a useEffect/timer gets dropped on this stack, so it must run inside the
 * user-gesture frame (same pattern as FavoriteDetailSheet). The giver vets the requester's
 * trust-profile and accepts (HOLD + reserve) or declines; dismissable (swipe / tap-out) = postpone
 * (the request stays in «Сделки» as a re-openable row, D-39). */
export const AcceptCard = forwardRef<AcceptCardHandle, Props>(function AcceptCard(
  { onResolved, onOpenProfile },
  ref,
) {
  const insets = useSafeAreaInsets();
  const dismissStore = useDeals((s) => s.dismiss);
  const showToast = useToast((s) => s.show);
  const sheet = useRef<BottomSheetModal>(null);
  const [req, setReq] = useState<IncomingRequest | null>(null);
  const [busy, setBusy] = useState<'accept' | 'decline' | null>(null);

  useImperativeHandle(
    ref,
    () => ({
      open: (next) => {
        setReq(next);
        sheet.current?.present();
      },
    }),
    [],
  );

  const onAccept = async () => {
    if (!req) return;
    setBusy('accept');
    try {
      await acceptDeal(req.deal_id);
    } catch (e: unknown) {
      showToast(e instanceof ApiClientError ? e.message : 'Не получилось принять.');
    } finally {
      dismissStore(req.deal_id);
      sheet.current?.dismiss();
      setBusy(null);
      onResolved?.();
    }
  };

  const onDecline = async () => {
    if (!req) return;
    setBusy('decline');
    try {
      await declineDeal(req.deal_id);
    } catch {
      // item returns to the feed regardless
    } finally {
      dismissStore(req.deal_id);
      sheet.current?.dismiss();
      setBusy(null);
      onResolved?.();
    }
  };

  // Tap-out / swipe-down closes (postpone). Standard sheet affordance — also stops the backdrop
  // from swallowing taps on the «Сделки» list underneath.
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  const r = req?.requester;
  const trust = r == null ? '' : trustLine(r.rating, r.deal_count);

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={SNAP_POINTS}
      enablePanDownToClose
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        {req ? (
          <>
            <Text style={styles.eyebrow}>Хотят забрать</Text>
            <Text style={styles.title} numberOfLines={2}>
              {req.item_title}
            </Text>
            <Pressable
              style={styles.profile}
              onPress={() => {
                if (r && onOpenProfile) {
                  sheet.current?.dismiss();
                  onOpenProfile(r.id);
                }
              }}
              accessibilityRole="button"
              accessibilityLabel="Открыть профиль — что ещё отдаёт"
            >
              {r?.avatar_url ? (
                <Img uri={r.avatar_url} style={styles.avatar} recyclingKey={String(r.id)} />
              ) : (
                <View style={[styles.avatar, styles.avatarFallback]}>
                  <Text style={styles.avatarText}>{(r?.name ?? '?').slice(0, 1).toUpperCase()}</Text>
                </View>
              )}
              <View style={styles.profileText}>
                <Text style={styles.name}>{r?.name ?? 'Без имени'}</Text>
                <Text style={styles.rating}>{trust}</Text>
              </View>
              {onOpenProfile ? <Text style={styles.chevron}>›</Text> : null}
            </Pressable>
            <Text style={styles.hint}>
              Прими, пока вещь ждёт — {requestCountdownLabel(req.created_at)}. Если что-то не так,
              можно отклонить без последствий или закрыть и решить позже.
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
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, gap: 10 },
  eyebrow: { fontFamily: font.semibold, fontSize: 13, color: color.accentDeep, letterSpacing: 0.3 },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  profile: { flexDirection: 'row', alignItems: 'center', gap: 12, marginVertical: 4 },
  avatar: { width: 44, height: 44, borderRadius: 22 },
  avatarFallback: {
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarText: { fontFamily: font.bold, fontSize: 18, color: color.accentDeep },
  profileText: { flex: 1, gap: 2 },
  name: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  rating: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  chevron: { fontFamily: font.regular, fontSize: 26, lineHeight: 28, color: color.muted },
  hint: { fontFamily: font.regular, fontSize: 14, lineHeight: 21, color: color.muted },
  cta: { marginTop: 4 },
});
