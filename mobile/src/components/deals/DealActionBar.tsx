import { Pressable, StyleSheet, Text, View } from 'react-native';

import { autoSettleHoursLeft, canCancel, type DealRole } from '../../lib/deal';
import { color, font, radius, space } from '../../theme';
import type { Deal } from '../../types/deal';
import { Button } from '../ui/Button';

/** #38/#39: first name only — warmer in a lead and keeps the line short. */
const firstName = (name?: string | null): string | null => name?.trim().split(/\s+/)[0] || null;

interface Props {
  deal: Deal;
  role: DealRole;
  busy: boolean;
  /** Active receiver reminder (WS deal:reminder) — replaces the default lead text (UX gate L-2). */
  reminderText?: string | null;
  /** #38/#39: the counterparty's name (D-40), woven in as the SUBJECT of each lead («Лена уже
   * ждёт») so no Russian case inflection is needed. null → the neutral fallback copy. */
  partnerName?: string | null;
  onGiverConfirm: () => void;
  onReceiverConfirm: () => void;
  onCancel: () => void;
  onDispute: () => void;
}

/** The sticky action band, driven by (status, role). Primary actions are full-weight buttons;
 * «Отменить сделку» (destructive) and «Есть проблема» are low-weight links below a divider —
 * never co-equal with the primary (UX gate). Copy is neutral, points framed as activity (D-14). */
export function DealActionBar({
  deal,
  role,
  busy,
  reminderText,
  partnerName,
  onGiverConfirm,
  onReceiverConfirm,
  onCancel,
  onDispute,
}: Props) {
  const { status } = deal;
  const who = firstName(partnerName); // the counterparty, always the sentence's subject (#38/#39)

  if (status === 'DISPUTED') {
    return <Band tone="muted" text="Спор на рассмотрении. Чат сохранён как история." />;
  }
  if (status === 'COMPLETED') {
    // #38: the warm named milestone instead of a bare «Передано» — the peak of the whole flow.
    const done =
      role === 'giver'
        ? who
          ? `${who} забрала вещь. Спасибо, что отдала!`
          : 'Вещь передана. Спасибо, что отдала!'
        : who
          ? `${who} отдала тебе вещь. Спасибо!`
          : 'Вещь у тебя. Спасибо!';
    return <Band tone="done" text={done} />;
  }
  if (status === 'CANCELLED') {
    return <Band tone="muted" text="Сделка отменена." />;
  }

  const showCancel = canCancel(deal, role);
  // Secondary actions on ONE row (were stacked → ate vertical space, B-20). Low-weight links, never
  // co-equal with the primary button (UX gate).
  const linkRow = (
    <View style={styles.linkRow}>
      {showCancel ? (
        <>
          <LinkRow label="Отменить сделку" onPress={onCancel} disabled={busy} destructive />
          <Text style={styles.linkSep}>·</Text>
        </>
      ) : null}
      <LinkRow label="Есть проблема" onPress={onDispute} disabled={busy} />
    </View>
  );
  // Разделитель нужен, только когда над ссылками что-то есть. Сам по себе он встал бы вплотную
  // к верхней границе панели — две горизонтальные линии подряд с пустотой между ними.
  const links = (
    <View style={styles.links}>
      <View style={styles.divider} />
      {linkRow}
    </View>
  );

  if (status === 'AGREED' && role === 'giver') {
    return (
      <View style={styles.bar}>
        <Text style={styles.lead}>
          {who
            ? `${who} уже ждёт. Когда отдашь вещь, нажми «Я отдала».`
            : 'Договорились. Когда отдашь вещь, нажми «Я отдала».'}
        </Text>
        <Button label="Я отдала" onPress={onGiverConfirm} loading={busy} disabled={busy} />
        {links}
      </View>
    );
  }
  if (status === 'AGREED' && role === 'receiver') {
    // Без ведущей строки (owner 2026-08-21). Это единственное состояние, где у человека НЕТ
    // действия: отдающий ещё не отметил передачу, и получателю остаётся ждать. Строка
    // «договорились, потом подтвердишь» пересказывала системное сообщение, которое уже висит
    // в самом чате двумя экранами выше, и занимала полосу над клавиатурой ради нуля новой
    // информации. Ссылки остаются: отменить сделку и пожаловаться можно ровно отсюда, другого
    // входа к ним нет.
    return <View style={styles.bar}>{linkRow}</View>;
  }
  if (status === 'GIVER_CONFIRMED' && role === 'receiver') {
    const lead =
      reminderText ??
      (who ? `${who} отметила, что отдала. Когда заберёшь — подтверди.` : 'Вещь отдали. Когда заберёшь, подтверди.');
    return (
      <View style={styles.bar}>
        <Text style={styles.lead}>{lead}</Text>
        <Button label="Я забрала" onPress={onReceiverConfirm} loading={busy} disabled={busy} />
        {links}
      </View>
    );
  }
  if (status === 'GIVER_CONFIRMED' && role === 'giver') {
    const hoursLeft = autoSettleHoursLeft(deal.giver_confirmed_at);
    return (
      <View style={styles.bar}>
        <View style={styles.info}>
          <Text style={styles.infoText}>
            {who
              ? `Готово. Ждём, пока ${who} подтвердит. Если не ответит за 72 часа, баллы придут тебе автоматически.`
              : 'Готово. Осталось дождаться, пока получатель подтвердит. Если не ответит за 72 часа, баллы придут тебе автоматически.'}
          </Text>
          {hoursLeft != null && hoursLeft <= 24 ? (
            <Text style={styles.infoMeta}>Автозачёт через ~{hoursLeft} ч.</Text>
          ) : null}
        </View>
        {/* No «Отменить» for the giver after «Я отдала» — sequencing (T4b is receiver-only). */}
        <View style={styles.links}>
          <View style={styles.divider} />
          <LinkRow label="Есть проблема" onPress={onDispute} disabled={busy} />
        </View>
      </View>
    );
  }

  return <Band tone="muted" text="Ждём подтверждения." />;
}

function Band({ tone, text }: { tone: 'muted' | 'done'; text: string }) {
  return (
    <View style={styles.bar}>
      <Text style={[styles.band, tone === 'done' ? styles.bandDone : styles.bandMuted]}>{text}</Text>
    </View>
  );
}

function LinkRow({
  label,
  onPress,
  disabled,
  destructive,
}: {
  label: string;
  onPress: () => void;
  disabled: boolean;
  destructive?: boolean;
}) {
  return (
    <Pressable onPress={onPress} disabled={disabled} hitSlop={8} style={styles.linkWrap}>
      <Text style={[styles.link, destructive ? styles.linkDestructive : styles.linkDispute]}>
        {label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  bar: {
    backgroundColor: color.bg,
    borderTopWidth: 1,
    borderTopColor: color.line,
    paddingHorizontal: space.gutter,
    paddingTop: 10,
    paddingBottom: 6,
    gap: 8,
  },
  lead: { fontFamily: font.medium, fontSize: 14, lineHeight: 19, color: color.ink },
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
  links: { alignItems: 'center', gap: 2 },
  divider: { height: 1, alignSelf: 'stretch', backgroundColor: color.line, marginBottom: 2 },
  linkRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10 },
  linkSep: { fontFamily: font.regular, fontSize: 14, color: color.line },
  linkWrap: { paddingVertical: 4 },
  link: { fontFamily: font.medium, fontSize: 14 },
  linkDestructive: { color: color.accentDeep },
  linkDispute: { color: color.muted, textDecorationLine: 'underline' },
});
