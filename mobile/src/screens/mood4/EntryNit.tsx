/**
 * Вход v4, Нить и первый образ на одном экране (перенесено из входа 3: SPEC-3, шаг 13; холст В7–В7⁗).
 * Заполняется по ходу: скелет «Нить собирает», затем текст и три образа вещами (вопрос по
 * мудбордам задал сервер), на первом дорисовывается кадр на ней. «Нравится / Не очень» — когда
 * кадр готов. Через 90 с без кадра образы вещами остаются, кадр придёт пушем. Без фото и без
 * примерки — те же образы вещами. «Дальше» ведёт на «Сегодня»: вход закрыт.
 *
 * Ответ — опросом треда раз в 3 с (сокет `stylist:answer` ведёт экран Нити).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getStylistThread, likeStylistLook, mehStylistLook } from '../../api/stylist';
import { LookTile, NitAvatar, NitBubble, TILE_H, TILE_W } from '../../components/stylist/StylistParts';
import { rememberEntryNit } from '../../lib/entryNit';
import { haptics } from '../../lib/haptics';
import { tBucket } from '../../lib/tBucket';
import { track } from '../../lib/telemetry';
import { useOnboarding2 } from '../../store/onboarding2';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { StylistLook, StylistMessage } from '../../types/stylist';
import { M4Main } from './parts';

const POLL_MS = 3000;
const LATE_MS = 90_000;

export function EntryNit() {
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const answerId = useOnboarding2((s) => s.state?.answer_id ?? null);
  const firstLook = useOnboarding2((s) => s.state?.first_look ?? null);
  const [answer, setAnswer] = useState<StylistMessage | null>(null);
  const [late, setLate] = useState(false);
  const [leaving, setLeaving] = useState(false);
  // Время от показа до реакции — обязательное поле события шага (БАГ-2: без него событие дропалось).
  const shownAt = useRef<number | null>(null);
  useEffect(() => {
    shownAt.current = Date.now();
  }, []);

  const load = useCallback(async () => {
    try {
      if (answerId == null) {
        await useOnboarding2.getState().refresh();
        return;
      }
      if (useOnboarding2.getState().state?.first_look == null) void useOnboarding2.getState().refresh();
      const thread = await getStylistThread({ after_id: answerId - 1, limit: 3 });
      const msg = thread.messages.find((m) => m.id === answerId) ?? null;
      if (msg) setAnswer(msg);
    } catch {
      // Нет связи: следующий тик опроса попробует ещё.
    }
  }, [answerId]);

  useEffect(() => {
    const now = setTimeout(() => void load(), 0);
    const t = setInterval(() => void load(), POLL_MS);
    const l = setTimeout(() => setLate(true), LATE_MS);
    return () => {
      clearTimeout(now);
      clearInterval(t);
      clearTimeout(l);
    };
  }, [load]);

  const looks = useMemo(() => answer?.looks ?? [], [answer]);
  const first: StylistLook | null = looks[0] ?? null;
  const worn = first?.on_me === 'ready';
  const drawing = first?.on_me === 'pending' && !late;
  const done = answer?.status === 'done';
  const failed = answer?.status === 'failed';

  const leave = useCallback(async () => {
    if (leaving) return;
    setLeaving(true);
    try {
      // Ушла до готового ответа — строка на «Сегодня» всё равно будет (tester 17.11, LOW).
      if (answerId != null) await rememberEntryNit(answerId, worn);
      await useOnboarding2.getState().finish();
    } catch {
      setLeaving(false);
      showToast('Нет связи. Попробуй ещё раз.');
    }
  }, [answerId, leaving, showToast, worn]);

  const react = useCallback(
    async (like: boolean) => {
      if (!answer || !first) return;
      haptics.commit();
      track('client:onboarding_step', { step: like ? 8 : 9, t: tBucket(Date.now() - (shownAt.current ?? Date.now())) });
      try {
        await (like ? likeStylistLook(answer.id, 0) : mehStylistLook(answer.id, 0, []));
      } catch {
        // Реакцию она повторит в чате; вход не держим.
      }
      void leave();
    },
    [answer, first, leave],
  );

  const note = !done
    ? null
    : worn
      ? null
      : drawing
        ? 'Первый образ примеряю на тебе, это меньше минуты.'
        : firstLook === 'started' && first?.on_me !== 'ready'
          ? 'Кадр на тебе ещё рисуется. Пришлю, как будет готов, а пока смотри образы.'
          : null;

  return (
    <View style={[styles.root, { paddingTop: insets.top + 14, paddingBottom: insets.bottom + 16 }]}>
      <View style={styles.head}>
        <NitAvatar size={40} />
        <View>
          <Text style={styles.name}>Нить</Text>
          <Text style={styles.by}>по твоим мудбордам</Text>
        </View>
      </View>
      <ScrollView style={styles.flex} contentContainerStyle={styles.body} showsVerticalScrollIndicator={false}>
        {done && answer?.text ? (
          <NitBubble text={answer.text} time={null} />
        ) : failed ? (
          <NitBubble text="Нить сейчас недоступна. Образы под тебя будут в чате с ней." time={null} />
        ) : (
          <View style={styles.skeleton} accessibilityRole="progressbar" accessibilityLabel="Нить собирает образы">
            <View style={[styles.line, { width: '86%' }]} />
            <View style={[styles.line, { width: '64%' }]} />
          </View>
        )}
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.row}>
          {done && looks.length
            ? looks.map((look, n) => (
                <LookTile
                  key={n}
                  look={look}
                  photoUrl={null}
                  onOpen={() => undefined}
                  onLike={() => void likeStylistLook(answer.id, n).catch(() => undefined)}
                  onMeh={() => void mehStylistLook(answer.id, n, []).catch(() => undefined)}
                />
              ))
            : [0, 1, 2].map((i) => <View key={i} style={styles.empty} />)}
        </ScrollView>
        {note ? <Text style={styles.note}>{note}</Text> : null}
        {worn ? (
          <>
            <Text style={styles.ask}>Как тебе первый образ?</Text>
            <View style={styles.pair}>
              <Pressable
                onPress={() => void react(false)}
                accessibilityRole="button"
                style={({ pressed }) => [styles.meh, pressed && styles.pressed]}
              >
                <Text style={styles.mehText}>Не очень</Text>
              </Pressable>
              <Pressable
                onPress={() => void react(true)}
                accessibilityRole="button"
                style={({ pressed }) => [styles.like, pressed && styles.pressed]}
              >
                <Text style={styles.likeText}>♥ Нравится</Text>
              </Pressable>
            </View>
          </>
        ) : null}
      </ScrollView>
      {!worn && (done || failed || late) ? (
        <M4Main label="Дальше" busy={leaving} onPress={() => void leave()} />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: 24, backgroundColor: color.bg },
  flex: { flex: 1 },
  head: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  name: { fontFamily: font.semibold, fontSize: 16, lineHeight: 20, color: color.ink },
  by: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  body: { paddingTop: 14, paddingBottom: 12 },
  skeleton: { gap: 8 },
  line: { height: 14, borderRadius: 7, backgroundColor: color.line },
  row: { gap: 10, paddingTop: 14, paddingRight: 24 },
  empty: {
    width: TILE_W,
    height: TILE_H,
    borderRadius: 20,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.surface,
  },
  note: { marginTop: 16, fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: color.muted },
  ask: { marginTop: 18, fontFamily: font.semibold, fontSize: 17, lineHeight: 22, color: color.ink },
  pair: { flexDirection: 'row', gap: 10, marginTop: 10 },
  meh: {
    flex: 1,
    height: 56,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: color.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  mehText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  like: {
    flex: 1.6,
    height: 56,
    borderRadius: 13,
    backgroundColor: color.accentDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  likeText: { fontFamily: font.bold, fontSize: 17, color: color.white },
  pressed: { opacity: 0.7 },
});
