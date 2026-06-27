import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  Image,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getChat, sendChat } from '../../api/chat';
import { cancelDeal, disputeDeal, giverConfirm, receiverConfirm } from '../../api/deals';
import { ChatBubble } from '../../components/deals/ChatBubble';
import { DealActionBar } from '../../components/deals/DealActionBar';
import { ConfirmSheet } from '../../components/ui/ConfirmSheet';
import { cancelCopy, dealRole, dealStatusLabel, isChatWritable } from '../../lib/deal';
import type { RootStackParamList } from '../../navigation/types';
import { useChatBridge } from '../../store/chat';
import { usePoints } from '../../store/points';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { ChatMessage, Deal, DealStatus } from '../../types/deal';

type Nav = NativeStackNavigationProp<RootStackParamList, 'DealChat'>;

function statusChip(status: DealStatus): { bg: string; fg: string } {
  switch (status) {
    case 'GIVER_CONFIRMED':
    case 'COMPLETED':
      return { bg: color.giveTint, fg: color.giveDeep };
    case 'DISPUTED':
      return { bg: color.surfaceSunk, fg: color.ink };
    case 'CANCELLED':
      return { bg: color.surfaceSunk, fg: color.muted };
    default:
      return { bg: color.accentTint, fg: color.accentDeep };
  }
}

/** Merge a message newest-first, de-duplicated by id (WS echo + POST response converge). */
function mergeNewest(list: ChatMessage[], msg: ChatMessage): ChatMessage[] {
  if (list.some((m) => m.id === msg.id)) return list;
  return [msg, ...list];
}

export function DealChatScreen() {
  const nav = useNavigation<Nav>();
  const { deal: initialDeal } = useRoute<RouteProp<RootStackParamList, 'DealChat'>>().params;
  const insets = useSafeAreaInsets();
  const userId = useProfile((s) => s.userId);
  const showToast = useToast((s) => s.show);
  const refreshPoints = usePoints((s) => s.refresh);

  const [deal, setDeal] = useState<Deal>(initialDeal);
  const [messages, setMessages] = useState<ChatMessage[] | null>(null);
  const [reminderText, setReminderText] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [busy, setBusy] = useState(false);
  const loadingMore = useRef(false);
  const disputeRef = useRef<BottomSheetModal>(null);
  const cancelRef = useRef<BottomSheetModal>(null);

  const role = dealRole(deal, userId);
  const writable = isChatWritable(deal.status);

  // Initial chat page.
  useEffect(() => {
    let alive = true;
    getChat(deal.id)
      .then((page) => alive && setMessages(page))
      .catch(() => alive && setMessages([]));
    return () => {
      alive = false;
    };
  }, [deal.id]);

  // Subscribe to the WS bridge directly (external store) and set state in the callback —
  // a new message for THIS deal merges (de-duped vs our own POST echo); a status change
  // reflects + refreshes held points (burn on completion).
  useEffect(() => {
    return useChatBridge.subscribe((state, prev) => {
      const m = state.message;
      if (m && m !== prev.message && m.dealId === deal.id) {
        setMessages((cur) => mergeNewest(cur ?? [], m.msg));
      }
      const s = state.status;
      if (s && s !== prev.status && s.dealId === deal.id) {
        setDeal((d) => ({ ...d, status: s.status }));
        void refreshPoints();
      }
      const r = state.reminder;
      if (r && r !== prev.reminder && r.dealId === deal.id) {
        setReminderText(r.text);
      }
    });
  }, [deal.id, refreshPoints]);

  const loadMore = useCallback(() => {
    const oldest = messages?.at(-1)?.id;
    if (loadingMore.current || oldest == null) return;
    loadingMore.current = true;
    getChat(deal.id, oldest)
      .then((older) => {
        if (older.length > 0) {
          setMessages((cur) => {
            const seen = new Set((cur ?? []).map((m) => m.id));
            return [...(cur ?? []), ...older.filter((m) => !seen.has(m.id))];
          });
        }
      })
      .catch(() => undefined)
      .finally(() => {
        loadingMore.current = false;
      });
  }, [deal.id, messages]);

  const onSend = useCallback(() => {
    const body = text.trim();
    if (!body || sending) return;
    setSending(true);
    sendChat(deal.id, body)
      .then((msg) => {
        setMessages((cur) => mergeNewest(cur ?? [], msg));
        setText('');
      })
      .catch((e: unknown) => {
        showToast(e instanceof ApiClientError ? e.message : 'Сообщение не отправилось.');
      })
      .finally(() => setSending(false));
  }, [deal.id, text, sending, showToast]);

  const runAction = useCallback(
    (fn: (id: number) => Promise<Deal>) => {
      setBusy(true);
      fn(deal.id)
        .then((updated) => {
          setDeal(updated);
          void refreshPoints();
        })
        .catch((e: unknown) => {
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
        })
        .finally(() => setBusy(false));
    },
    [deal.id, refreshPoints, showToast],
  );

  const onDisputeConfirm = useCallback(() => {
    disputeRef.current?.dismiss();
    runAction(disputeDeal);
  }, [runAction]);

  const onCancelConfirm = useCallback(() => {
    cancelRef.current?.dismiss();
    runAction(cancelDeal);
  }, [runAction]);

  const chip = statusChip(deal.status);
  const cc = role ? cancelCopy(deal, role) : { title: '', body: '' };

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.header}>
        <Pressable onPress={() => nav.goBack()} hitSlop={10} style={styles.back}>
          <Text style={styles.backGlyph}>‹</Text>
        </Pressable>
        {deal.item_photo_url ? (
          <Image source={{ uri: deal.item_photo_url }} style={styles.thumb} />
        ) : (
          <View style={[styles.thumb, styles.thumbEmpty]} />
        )}
        <Text style={styles.title} numberOfLines={1}>
          {deal.item_title ?? 'Сделка'}
        </Text>
        <View style={[styles.chip, { backgroundColor: chip.bg }]}>
          <Text style={[styles.chipText, { color: chip.fg }]}>{dealStatusLabel(deal.status)}</Text>
        </View>
      </View>

      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        keyboardVerticalOffset={insets.top + 8}
      >
        {messages === null ? (
          <View style={styles.center}>
            <ActivityIndicator color={color.primary} />
          </View>
        ) : (
          <FlatList
            data={messages}
            inverted
            keyExtractor={(m) => String(m.id)}
            renderItem={({ item }) => (
              <ChatBubble msg={item} mine={item.sender_id != null && item.sender_id === userId} />
            )}
            contentContainerStyle={styles.list}
            onEndReached={loadMore}
            onEndReachedThreshold={0.4}
            keyboardDismissMode="interactive"
          />
        )}

        {role ? (
          <DealActionBar
            deal={deal}
            role={role}
            busy={busy}
            reminderText={reminderText}
            onGiverConfirm={() => runAction(giverConfirm)}
            onReceiverConfirm={() => runAction(receiverConfirm)}
            onCancel={() => cancelRef.current?.present()}
            onDispute={() => disputeRef.current?.present()}
          />
        ) : null}

        {writable ? (
          <View style={[styles.inputRow, { paddingBottom: insets.bottom + 8 }]}>
            <TextInput
              style={styles.input}
              value={text}
              onChangeText={setText}
              placeholder="Сообщение…"
              placeholderTextColor={color.muted}
              multiline
              maxLength={2000}
            />
            <Pressable
              onPress={onSend}
              disabled={!text.trim() || sending}
              style={[styles.send, !text.trim() || sending ? styles.sendOff : null]}
            >
              <Text style={styles.sendGlyph}>↑</Text>
            </Pressable>
          </View>
        ) : (
          <View style={[styles.closed, { paddingBottom: insets.bottom + 8 }]}>
            <Text style={styles.closedText}>
              {deal.status === 'COMPLETED'
                ? 'Сделка завершена. Чат сохранён.'
                : 'Сделка закрыта. Чат сохранён.'}
            </Text>
          </View>
        )}
      </KeyboardAvoidingView>

      <ConfirmSheet
        ref={disputeRef}
        title="Есть проблема с передачей?"
        body="Спор разбирает модератор. Если это недоразумение, лучше сначала обсудить в чате."
        primaryLabel="Да, открыть спор"
        onConfirm={onDisputeConfirm}
        busy={busy}
      />
      <ConfirmSheet
        ref={cancelRef}
        title={cc.title}
        body={cc.body}
        primaryLabel="Да, отменить"
        onConfirm={onCancelConfirm}
        busy={busy}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  flex: { flex: 1 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingHorizontal: space.md,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  back: { width: 28, height: 28, alignItems: 'center', justifyContent: 'center' },
  backGlyph: { fontFamily: font.regular, fontSize: 30, lineHeight: 32, color: color.ink },
  thumb: { width: 34, height: 34, borderRadius: radius.sm, backgroundColor: color.surfaceSunk },
  thumbEmpty: { borderWidth: 1, borderColor: color.line },
  title: { flex: 1, fontFamily: font.semibold, fontSize: 16, color: color.ink },
  chip: { borderRadius: radius.pill, paddingVertical: 4, paddingHorizontal: 10 },
  chipText: { fontFamily: font.semibold, fontSize: 12 },
  list: { paddingHorizontal: space.md, paddingVertical: 12, gap: 1 },
  inputRow: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 8,
    paddingHorizontal: space.md,
    paddingTop: 8,
    borderTopWidth: 1,
    borderTopColor: color.line,
    backgroundColor: color.bg,
  },
  input: {
    flex: 1,
    minHeight: 44,
    maxHeight: 120,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: radius.lg,
    paddingHorizontal: 14,
    paddingTop: 11,
    paddingBottom: 11,
    fontFamily: font.regular,
    fontSize: 15,
    color: color.ink,
  },
  send: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sendOff: { opacity: 0.35 },
  sendGlyph: { color: color.white, fontFamily: font.bold, fontSize: 20, lineHeight: 22 },
  closed: {
    paddingHorizontal: space.gutter,
    paddingTop: 12,
    borderTopWidth: 1,
    borderTopColor: color.line,
    alignItems: 'center',
  },
  closedText: { fontFamily: font.medium, fontSize: 13, color: color.muted },
});
