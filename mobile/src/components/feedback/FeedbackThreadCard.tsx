import { Ionicons } from '@expo/vector-icons';
import { useCallback, useEffect, useState } from 'react';
import type { NativeSyntheticEvent, TextLayoutEventData } from 'react-native';
import { Animated, Easing, Pressable, StyleSheet, Text, View } from 'react-native';
import Reanimated, {
  FadeIn,
  FadeOut,
  LinearTransition,
  ReduceMotion,
  useReducedMotion,
} from 'react-native-reanimated';

import type { FeedbackReply, FeedbackThread } from '../../api/feedback';
import { formatDayMonth } from '../../lib/format';
import {
  feedbackKindLabel,
  feedbackSummaryLine,
  threadHasReply,
  threadReplies,
} from '../../screens/feedback/feedbackThread';
import { color, dur, font, radius } from '../../theme';
import { Skeleton } from '../ui/Skeleton';

/**
 * Одно обращение в истории «Написать нам» (D-72).
 *
 * Раскладка — аккордеон дизайн-системы (DESIGN.md → Accordion: `surface`, `line`-бордер,
 * скруглённый прямоугольник, схлопывающийся маркер): свёрнутая карточка показывает вид, дату и
 * три строки своего текста, тап разворачивает её НА МЕСТЕ. Отдельного экрана у обращения нет
 * намеренно — читать тут нечего, кроме двух абзацев, а переход стоил бы человеку обратного пути.
 *
 * Ответить на ответ нельзя: треда нет by design, новая мысль — новое обращение.
 */

interface Props {
  thread: FeedbackThread;
  expanded: boolean;
  onToggle: () => void;
}

export function FeedbackThreadCard({ thread, expanded, onToggle }: Props) {
  const replies = threadReplies(thread);
  const hasReply = threadHasReply(thread);
  const unread = hasReply && thread.has_unread_reply === true;
  const summary = feedbackSummaryLine({ thread, expanded });

  // Подсветка нажатия живёт на КАРТОЧКЕ, а не на сводке (owner 2026-08-30: «подкрашивание
  // обрезается»): нажимаемая часть — только сводка (ниже про скринридер), и её собственный фон
  // закрашивал карточку до половины, обрываясь ровно там, где начиналась врезка с ответом.
  const [pressed, setPressed] = useState(false);

  // Разворачивать имеет смысл, только если под свёрнутой карточкой что-то ЕСТЬ: ответ команды или
  // обрезанный собственный текст. Иначе шеврон обещает продолжение, которого нет (owner
  // 2026-08-30). Обрезку узнаём у самого текста, а не считаем символы: перенос зависит от шрифта,
  // ширины экрана и системного масштаба.
  const [clipped, setClipped] = useState(false);
  const onOwnTextLayout = useCallback(
    (e: NativeSyntheticEvent<TextLayoutEventData>) => {
      if (!expanded) setClipped(e.nativeEvent.lines.length >= 3);
    },
    [expanded],
  );
  const canExpand = hasReply || clipped;

  return (
    <Reanimated.View
      style={[styles.card, pressed && canExpand && styles.cardPressed]}
      layout={LinearTransition.duration(dur.d2).reduceMotion(ReduceMotion.System)}
    >
      {/* Нажимаемая часть — сводка, а НЕ карточка целиком: `Pressable` в RN склеивает детей в
          один элемент для скринридера, и текст ответа внутри него озвучен бы не был. Врезка с
          ответом поэтому живёт снаружи, отдельным читаемым блоком. Свернуть — тем же тапом по
          сводке. */}
      <Pressable
        onPress={canExpand ? onToggle : undefined}
        disabled={!canExpand}
        onPressIn={() => setPressed(true)}
        onPressOut={() => setPressed(false)}
        style={styles.summary}
        accessibilityRole={canExpand ? 'button' : 'text'}
        accessibilityState={canExpand ? { expanded } : undefined}
        accessibilityLabel={[
          feedbackKindLabel(thread.kind),
          formatDayMonth(thread.created_at),
          thread.text,
          unread ? 'есть новый ответ' : summary,
        ]
          .filter(Boolean)
          .join('. ')}
        accessibilityHint={expanded ? 'Свернуть обращение' : 'Развернуть обращение'}
      >
        <View style={styles.head}>
          {/* Тег, а не выбор: форма чипа из формы, но текст приглушён и цель заведомо меньше
              тач-таргета — так его не спутать с кнопкой, которую можно переключить.

              Строка ужимается так же, как заголовок в `ui/Screen`: `flexShrink` на чипе +
              `numberOfLines={1}` на подписи, дата — `flexShrink: 0`. На системных размерах для
              слабовидящих «Что-то сломалось» иначе рвалось на две строки и выталкивало дату из
              строки; теперь чип отдаёт ширину и режется многоточием, а дата остаётся целой —
              она короче и без неё карточку не отличить от соседней. */}
          <View style={styles.kindTag}>
            <Text style={styles.kindTagText} numberOfLines={1} maxFontSizeMultiplier={1.3}>
              {feedbackKindLabel(thread.kind)}
            </Text>
          </View>
          <Text style={styles.date} numberOfLines={1} maxFontSizeMultiplier={1.3}>
            {formatDayMonth(thread.created_at)}
          </Text>
        </View>

        {/* Потолок масштаба — 1.3 на всей карточке (приём `TabNavigator`/`DailyLookPromoHost`):
            системный шрифт крупнее этого превращает три строки превью в пол-экрана на карточку,
            и список перестаёт быть списком. Обрезку превью это не ломает: `onTextLayout` меряет
            уже отмасштабированный текст. */}
        <Text
          style={styles.own}
          numberOfLines={expanded ? undefined : 3}
          onTextLayout={onOwnTextLayout}
          maxFontSizeMultiplier={1.3}
        >
          {thread.text}
        </Text>

        <View style={styles.meta}>
          <View style={styles.metaLeft}>
            {/* Пока ответа нет — говорим словами: молчащая карточка и есть то самое «меня
                игнорируют». Ответ пришёл — свёрнутая карточка обязана об этом сказать, иначе
                точка в профиле ведёт в список, где ничего не изменилось. Развёрнутая молчит:
                ниже стоит сама врезка, и повторять её строкой значит писать одно дважды. */}
            {summary != null ? (
              <>
                {unread ? <View style={styles.unreadDot} /> : null}
                <Text
                  style={hasReply ? styles.answered : styles.status}
                  maxFontSizeMultiplier={1.3}
                >
                  {summary}
                </Text>
              </>
            ) : null}
          </View>
          {canExpand ? <Chevron expanded={expanded} /> : null}
        </View>
      </Pressable>

      {expanded && hasReply ? (
        <Reanimated.View
          style={styles.notes}
          entering={FadeIn.duration(dur.d1).reduceMotion(ReduceMotion.System)}
          exiting={FadeOut.duration(dur.d1).reduceMotion(ReduceMotion.System)}
        >
          {replies.map((reply) => (
            <FeedbackReplyNote key={reply.id} reply={reply} />
          ))}
        </Reanimated.View>
      ) : null}
    </Reanimated.View>
  );
}

/**
 * Ответ команды.
 *
 * НЕ чат-пузырь: лево/право и пузыри — грамматика живого диалога, а тут диалога нет и не будет,
 * и обещать его формой значит обещать то, чего мы не сделаем. Жанр — ответ разработчика на отзыв
 * в сторе: утопленная плашка внутри карточки, подписанная маркой.
 *
 * Отделяется тональной глубиной (`surfaceSunk` внутри `surface`) — это штатный приём дизайн-
 * системы («тональная глубина важнее теней», DESIGN.md), а не боковая полоса: side-stripe-бордеры
 * в DESIGN.md стоят в списке запрещённых прямым текстом.
 */
function FeedbackReplyNote({ reply }: { reply: FeedbackReply }) {
  return (
    <View style={styles.note}>
      <View style={styles.noteHead}>
        {/* Марка навигации, уменьшенная (DESIGN.md → Brand mark: 34/rounded 11 → 20/rounded 7).
            Она и делает плашку официальным ответом. Подписи вроде «служба помощи» тут не будет
            намеренно: она обещает линию со сменами операторов и SLA, а у нас их нет. */}
        <View style={styles.noteMark}>
          <Ionicons name="swap-horizontal" size={12} color={color.white} />
        </View>
        {/* Та же раскладка, что в шапке карточки: подпись отдаёт ширину, дата — нет. */}
        <Text style={styles.noteWho} numberOfLines={1} maxFontSizeMultiplier={1.3}>
          Команда SWAP
        </Text>
        <Text style={styles.noteWhen} numberOfLines={1} maxFontSizeMultiplier={1.3}>
          · {formatDayMonth(reply.created_at)}
        </Text>
      </View>
      <Text style={styles.noteText} maxFontSizeMultiplier={1.3}>
        {reply.text}
      </Text>
    </View>
  );
}

/** Шеврон-раскрытие: 180° на разворот. Единственное движение карточки — оно сообщает состояние,
 * а не украшает. `prefers-reduced-motion` → мгновенный переворот. */
function Chevron({ expanded }: { expanded: boolean }) {
  const reduceMotion = useReducedMotion();
  // `useState`-ленивая инициализация, а не ref: значение читается прямо в рендере (в
  // `interpolate`), и это ровно тот приём, что у `Skeleton` в дизайн-системе.
  const [turn] = useState(() => new Animated.Value(expanded ? 1 : 0));

  useEffect(() => {
    const to = expanded ? 1 : 0;
    if (reduceMotion) {
      turn.setValue(to);
      return;
    }
    Animated.timing(turn, {
      toValue: to,
      duration: dur.d1,
      easing: Easing.bezier(0.16, 1, 0.3, 1),
      useNativeDriver: true,
    }).start();
  }, [expanded, reduceMotion, turn]);

  const rotate = turn.interpolate({ inputRange: [0, 1], outputRange: ['0deg', '180deg'] });
  return (
    <Animated.View style={{ transform: [{ rotate }] }}>
      <Ionicons name="chevron-down" size={18} color={color.muted} />
    </Animated.View>
  );
}

/** Скелетон-карточка: та же геометрия, что у настоящей, — иначе список дёргается на подмене. */
export function FeedbackThreadCardSkeleton() {
  return (
    <View style={styles.card}>
      <View style={styles.summary}>
        <View style={styles.head}>
          <Skeleton width={104} height={24} rounded={radius.pill} />
          <Skeleton width={62} height={13} />
        </View>
        <View style={styles.skeletonLines}>
          <Skeleton height={13} />
          <Skeleton width="92%" height={13} />
          <Skeleton width="58%" height={13} />
        </View>
        <Skeleton width={150} height={13} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  // Поля живут на внутренних блоках, а не на карточке: подсветка нажатия обязана заливать
  // сводку целиком, до самого скругления, а не прямоугольником внутри полей.
  card: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    overflow: 'hidden',
  },
  summary: { padding: 16, gap: 10 },
  cardPressed: { backgroundColor: color.surfaceSunk },
  notes: { paddingHorizontal: 16, paddingBottom: 16, gap: 10 },
  head: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  kindTag: {
    paddingVertical: 4,
    paddingHorizontal: 10,
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
    // Ширину в строке отдаёт чип, а не дата: у даты нечего сокращать, а у подписи вида есть.
    flexShrink: 1,
  },
  kindTagText: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  date: {
    fontFamily: font.regular,
    fontSize: 13,
    color: color.muted,
    marginLeft: 'auto',
    flexShrink: 0,
  },
  own: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.ink },
  meta: { flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: 20 },
  metaLeft: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 8 },
  status: { fontFamily: font.regular, fontSize: 13, color: color.muted, flexShrink: 1 },
  answered: { fontFamily: font.semibold, fontSize: 13, color: color.primaryDeep, flexShrink: 1 },
  // Тот же приём, что у точки непрочитанного в таб-баре (8×8, accent). Окантовки полотном здесь
  // нет намеренно: она нужна, когда точка лежит ПОВЕРХ иконки, а в строке ей нечего разделять.
  unreadDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: color.accent },
  note: { backgroundColor: color.surfaceSunk, borderRadius: radius.md, padding: 14, gap: 8 },
  noteHead: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  noteMark: {
    width: 20,
    height: 20,
    borderRadius: 7,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  noteWho: { fontFamily: font.semibold, fontSize: 13, color: color.primaryDeep, flexShrink: 1 },
  // Дата — метаданные, а не имя: одинаковый вес у обоих превратил бы строку в две подписи.
  noteWhen: { fontFamily: font.regular, fontSize: 13, color: color.muted, flexShrink: 0 },
  noteText: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.ink },
  skeletonLines: { gap: 7 },
});
