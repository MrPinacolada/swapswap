import { StyleSheet, Text, View } from 'react-native';

import { color, font, radius } from '../../theme';
import type { ChatMessage } from '../../types/deal';

function time(iso: string): string {
  const d = new Date(iso);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

/** One chat row. System messages (sender_id null) render as a centered muted chip, never a
 * user bubble (D-25). Own messages sit right (rose tint); the counterparty sits left. */
export function ChatBubble({ msg, mine }: { msg: ChatMessage; mine: boolean }) {
  if (msg.sender_id == null) {
    return (
      <View style={styles.systemRow}>
        <Text style={styles.system}>{msg.text}</Text>
      </View>
    );
  }
  return (
    <View style={[styles.row, mine ? styles.rowMine : styles.rowTheirs]}>
      <View style={[styles.bubble, mine ? styles.mine : styles.theirs]}>
        <Text style={styles.text}>{msg.text}</Text>
        <Text style={styles.time}>{time(msg.created_at)}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { width: '100%', marginVertical: 3, paddingHorizontal: 4 },
  rowMine: { alignItems: 'flex-end' },
  rowTheirs: { alignItems: 'flex-start' },
  bubble: { maxWidth: '82%', borderRadius: radius.lg, paddingVertical: 9, paddingHorizontal: 13 },
  mine: { backgroundColor: color.accentTint, borderBottomRightRadius: 6 },
  theirs: { backgroundColor: color.surface, borderWidth: 1, borderColor: color.line, borderBottomLeftRadius: 6 },
  text: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.ink },
  time: { fontFamily: font.regular, fontSize: 11, color: color.muted, alignSelf: 'flex-end', marginTop: 2 },
  systemRow: { alignItems: 'center', marginVertical: 8, paddingHorizontal: 24 },
  system: {
    fontFamily: font.medium,
    fontSize: 13,
    lineHeight: 18,
    color: color.muted,
    textAlign: 'center',
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingVertical: 7,
    paddingHorizontal: 14,
    overflow: 'hidden',
  },
});
