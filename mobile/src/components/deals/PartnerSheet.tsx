import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { dealsLabel } from '../../lib/format';
import { ServiceBadge } from '../ui/ServiceBadge';
import { color, font, space } from '../../theme';
import type { CounterpartyProfile } from '../../types/deal';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';

export interface PartnerSheetHandle {
  open: () => void;
}

// Fixed snap (gorhom dynamic sizing collapses on this stack, B-18). Presented imperatively from the
// header tap — present() must run in the gesture frame.
const SNAP_POINTS = ['46%'];

/** The deal counterparty's public profile, expanded (D-40). Avatar + name + reliability — so each
 * side knows who they meet before the in-person handover. No bio/phone/geo (legal minimization).
 * Cold-start (< 3 completed deals) is framed warmly, never as a low numeric score (ux-gate). */
export const PartnerSheet = forwardRef<
  PartnerSheetHandle,
  { partner: CounterpartyProfile | null; onOpenProfile?: () => void }
>(function PartnerSheet({ partner, onOpenProfile }, ref) {
    const insets = useSafeAreaInsets();
    const sheet = useRef<BottomSheetModal>(null);

    useImperativeHandle(ref, () => ({ open: () => sheet.current?.present() }), []);

    const renderBackdrop = useCallback(
      (props: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
      ),
      [],
    );

    const deleted = partner?.is_deleted ?? false;
    const name = deleted ? 'Участник удалён' : (partner?.name ?? 'Без имени');
    const newcomer = partner != null && partner.deal_count < 3;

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
          {partner ? (
            <>
              {partner.avatar_url && !deleted ? (
                <Img uri={partner.avatar_url} style={styles.avatar} recyclingKey={String(partner.id)} />
              ) : (
                <View style={[styles.avatar, styles.avatarFallback]}>
                  <Text style={styles.avatarText}>{name.slice(0, 1).toUpperCase()}</Text>
                </View>
              )}
              <Text style={styles.name} numberOfLines={1}>
                {name}
              </Text>

              {deleted ? (
                <Text style={styles.note}>Этот участник удалил аккаунт.</Text>
              ) : partner.is_seed ? (
                // D-86: пометка вместо строки доверия. Здесь она нужнее всего — карточка
                // открывается прямо перед личной встречей, и «кто именно приедет» не деталь.
                // Рейтинг профиля платформы не показываем: «Будь первой, кто оставит хорошее
                // впечатление» — голос живого новичка, к сервису он неприменим.
                <ServiceBadge />
              ) : (
                <>
                  {newcomer ? (
                    <Text style={styles.relNew}>Новый участник — пока мало сделок</Text>
                  ) : (
                    <Text style={styles.relValue}>
                      ★ {partner.rating.toFixed(1)} · {dealsLabel(partner.deal_count)}
                    </Text>
                  )}
                  {newcomer ? (
                    <Text style={styles.note}>
                      Впервые на Свапе. Будь первой, кто оставит хорошее впечатление.
                    </Text>
                  ) : null}
                </>
              )}
              {/* #41: browse the counterparty's other giveaways — «одна встреча, две передачи». */}
              {!deleted ? (
                <Button
                  label="Что ещё отдаёт"
                  variant="ghost"
                  onPress={() => {
                    sheet.current?.dismiss();
                    onOpenProfile?.();
                  }}
                  style={styles.profileBtn}
                />
              ) : null}
            </>
          ) : null}
        </BottomSheetView>
      </BottomSheetModal>
    );
  },
);

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: space.sm, gap: 8, alignItems: 'center' },
  avatar: { width: 84, height: 84, borderRadius: 42 },
  avatarFallback: { backgroundColor: color.accentTint, alignItems: 'center', justifyContent: 'center' },
  avatarText: { fontFamily: font.bold, fontSize: 34, color: color.accentDeep },
  name: { fontFamily: font.display, fontSize: 24, letterSpacing: -0.6, color: color.ink, marginTop: 4 },
  relValue: { fontFamily: font.semibold, fontSize: 18, color: color.ink, marginTop: 6 },
  relNew: { fontFamily: font.semibold, fontSize: 16, color: color.accentDeep, marginTop: 6 },
  profileBtn: { alignSelf: 'stretch', marginTop: 14 },
  note: {
    fontFamily: font.regular,
    fontSize: 14,
    lineHeight: 20,
    color: color.muted,
    textAlign: 'center',
    marginTop: 4,
    paddingHorizontal: space.md,
  },
});
