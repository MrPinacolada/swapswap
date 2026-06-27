import { Pressable, StyleSheet, Text, View } from 'react-native';

import { autoSettleHoursLeft, type DealRole } from '../../lib/deal';
import { color, font, radius, space } from '../../theme';
import type { Deal } from '../../types/deal';
import { Button } from '../ui/Button';

interface Props {
  deal: Deal;
  role: DealRole;
  busy: boolean;
  onGiverConfirm: () => void;
  onReceiverConfirm: () => void;
  onDispute: () => void;
}

/** The sticky action band, driven by (status, role). Primary actions are full-weight buttons;
 * «Есть проблема» is always a low-weight text link (never co-equal — UX gate, the −1.0 fraud
 * stakes). Copy is neutral, non-accusatory, points framed as activity not money (D-14). */
export function DealActionBar({
  deal,
  role,
  busy,
  onGiverConfirm,
  onReceiverConfirm,
  onDispute,
}: Props) {
  const { status } = deal;

  if (status === 'DISPUTED') {
    return <Band tone="muted" text="Спор на рассмотрении. Чат сохранён как история." />;
  }
  if (status === 'COMPLETED') {
    return <Band tone="done" text="Вещь передана. Спасибо!" />;
  }
  if (status === 'CANCELLED') {
    return <Band tone="muted" text="Сделка отменена." />;
  }

  const disputeLink = <DisputeLink onPress={onDispute} disabled={busy} />;

  if (status === 'AGREED' && role === 'giver') {
    return (
      <View style={styles.bar}>
        <Text style={styles.lead}>Договорились. Когда отдашь вещь, нажми «Я отдала».</Text>
        <Button label="Я отдала" onPress={onGiverConfirm} loading={busy} disabled={busy} />
        {disputeLink}
      </View>
    );
  }
  if (status === 'AGREED' && role === 'receiver') {
    return (
      <View style={styles.bar}>
        <Text style={styles.lead}>
          Договорились. Как только вещь отдадут, ты подтвердишь, что забрала.
        </Text>
        {disputeLink}
      </View>
    );
  }
  if (status === 'GIVER_CONFIRMED' && role === 'receiver') {
    return (
      <View style={styles.bar}>
        <Text style={styles.lead}>Вещь отдали. Когда заберёшь, подтверди.</Text>
        <Button label="Я забрала" onPress={onReceiverConfirm} loading={busy} disabled={busy} />
        {disputeLink}
      </View>
    );
  }
  if (status === 'GIVER_CONFIRMED' && role === 'giver') {
    const hoursLeft = autoSettleHoursLeft(deal.giver_confirmed_at);
    return (
      <View style={styles.bar}>
        <View style={styles.info}>
          <Text style={styles.infoText}>
            Готово. Осталось дождаться, пока получатель подтвердит. Если не ответит за 72 часа,
            баллы придут тебе автоматически.
          </Text>
          {hoursLeft != null && hoursLeft <= 24 ? (
            <Text style={styles.infoMeta}>Автозачёт через ~{hoursLeft} ч.</Text>
          ) : null}
        </View>
        {disputeLink}
      </View>
    );
  }

  // REQUESTED or any unexpected state — neutral waiting line.
  return <Band tone="muted" text="Ждём подтверждения." />;
}

function Band({ tone, text }: { tone: 'muted' | 'done'; text: string }) {
  return (
    <View style={styles.bar}>
      <Text style={[styles.band, tone === 'done' ? styles.bandDone : styles.bandMuted]}>{text}</Text>
    </View>
  );
}

function DisputeLink({ onPress, disabled }: { onPress: () => void; disabled: boolean }) {
  return (
    <Pressable onPress={onPress} disabled={disabled} hitSlop={8} style={styles.linkWrap}>
      <Text style={styles.link}>Есть проблема</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  bar: {
    backgroundColor: color.bg,
    borderTopWidth: 1,
    borderTopColor: color.line,
    paddingHorizontal: space.gutter,
    paddingTop: 12,
    paddingBottom: 8,
    gap: 10,
  },
  lead: { fontFamily: font.medium, fontSize: 14, lineHeight: 20, color: color.ink },
  info: {
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: radius.md,
    padding: 14,
    gap: 6,
  },
  infoText: { fontFamily: font.regular, fontSize: 14, lineHeight: 21, color: color.ink },
  infoMeta: { fontFamily: font.semibold, fontSize: 13, color: color.muted },
  band: { fontFamily: font.medium, fontSize: 14, lineHeight: 20, textAlign: 'center', paddingVertical: 4 },
  bandMuted: { color: color.muted },
  bandDone: { color: color.giveDeep },
  linkWrap: { alignSelf: 'center', paddingVertical: 4 },
  link: { fontFamily: font.medium, fontSize: 14, color: color.muted, textDecorationLine: 'underline' },
});
