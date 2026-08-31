import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, StyleSheet, Text, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { FEEDBACK_PAGE_SIZE, listFeedback, markFeedbackRead } from '../../api/feedback';
import type { FeedbackThread } from '../../api/feedback';
import {
  FeedbackThreadCard,
  FeedbackThreadCardSkeleton,
} from '../../components/feedback/FeedbackThreadCard';
import { Screen } from '../../components/ui/Screen';
import { appendUniquePage, canLoadMore, isLastPage } from '../../lib/paging';
import type { RootStackParamList } from '../../navigation/types';
import { useFeedbackUnread } from '../../store/feedback';
import { color, font, space } from '../../theme';

import { FeedbackComposeScreen } from './FeedbackComposeScreen';
import {
  feedbackScreenState,
  hasUnreadReply,
  isHistoryUnsupported,
  markThreadRead,
  shouldMarkRead,
} from './feedbackThread';

/**
 * D-72: «Написать нам» — история своих обращений и ответы команды.
 *
 * Экран ВЕТВИТСЯ на входе, а не морфится по ходу: грузим → (ошибка | пусто → форма | список).
 * Формы «пока грузим» тут нет намеренно. У вернувшегося человека она мелькнула бы неверным
 * экраном, а успей он начать печатать — текст пришлось бы выдёргивать из-под пальцев ради
 * списка, который приехал секундой позже.
 *
 * Форма при этом остаётся ровно той же: `FeedbackComposeScreen` рисуется целиком, без обёрток,
 * и она же открывается отдельным пушем по иконке в шапке списка. Один компонент на два входа —
 * чтобы «написать первое» и «написать ещё» не начали расходиться.
 */
export function FeedbackScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const setUnread = useFeedbackUnread((s) => s.set);
  const signal = useFeedbackUnread((s) => s.signal);

  const [threads, setThreads] = useState<FeedbackThread[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [open, setOpen] = useState<readonly number[]>([]);
  const openRef = useRef<readonly number[]>([]);

  const seq = useRef(0);
  const nextPage = useRef(1);
  const exhausted = useRef(false);
  const fetchingMore = useRef(false);

  const loadFirst = useCallback(() => {
    const s = ++seq.current;
    nextPage.current = 1;
    exhausted.current = false;
    fetchingMore.current = false;
    listFeedback(1)
      .then((list) => {
        if (s !== seq.current) return;
        exhausted.current = isLastPage(list.length, FEEDBACK_PAGE_SIZE);
        nextPage.current = 2;
        setThreads(list);
        setFailed(false);
      })
      .catch((e: unknown) => {
        if (s !== seq.current) return;
        // Ручки истории на сервере ещё нет: OTA доезжает до людей раньше деплоя бэка (тот же
        // перекос ловили на `/wardrobe/model`). Стена «не удалось загрузить» вместо рабочей
        // формы была бы поломкой на ровном месте — писать нам можно и без истории.
        if (e instanceof ApiClientError && isHistoryUnsupported(e.status)) {
          exhausted.current = true;
          setThreads([]);
          setFailed(false);
          return;
        }
        setFailed(true);
      });
  }, []);

  // Перезагрузка на каждом фокусе: так список подхватывает только что отправленное обращение,
  // когда человек возвращается из формы. Список на экране при этом не стирается — упавший
  // перезаход оставляет уже показанное (правило в `feedbackScreenState`).
  useFocusEffect(
    useCallback(() => {
      loadFirst();
    }, [loadFirst]),
  );

  // Ответ прилетел по сокету, пока экран открыт. Бампа достаточно: сам ответ приезжает списком,
  // и класть текст реплики в WS-кадр незачем.
  const seenSignal = useRef(signal);
  useEffect(() => {
    if (seenSignal.current === signal) return;
    seenSignal.current = signal;
    loadFirst();
  }, [signal, loadFirst]);

  // Точка в профиле — производная от списка, а не второй источник правды.
  useEffect(() => {
    if (threads != null) setUnread(hasUnreadReply(threads));
  }, [threads, setUnread]);

  const retry = useCallback(() => {
    setFailed(false);
    setThreads(null);
    loadFirst();
  }, [loadFirst]);

  const loadMore = useCallback(() => {
    if (
      !canLoadMore({
        loading: fetchingMore.current,
        exhausted: exhausted.current,
        loaded: threads?.length ?? null,
      })
    ) {
      return;
    }
    const s = seq.current;
    const page = nextPage.current;
    fetchingMore.current = true;
    setLoadingMore(true);
    listFeedback(page)
      .then((more) => {
        if (s !== seq.current) return; // список перезагрузили — страница уже не о том
        exhausted.current = isLastPage(more.length, FEEDBACK_PAGE_SIZE);
        if (more.length > 0) {
          nextPage.current = page + 1;
          setThreads((cur) => appendUniquePage(cur, more));
        }
      })
      // Молча: список на экране остаётся, следующий скролл попробует ту же страницу снова.
      .catch(() => undefined)
      .finally(() => {
        if (s !== seq.current) return;
        fetchingMore.current = false;
        setLoadingMore(false);
      });
  }, [threads]);

  /**
   * Разворачивание карточки — и есть «прочитал». Не открытие списка: список показывает три
   * строки СВОЕГО текста и ни слова из ответа, так что погасить точку на входе значило бы
   * потерять ответ, который человек ещё не видел.
   */
  const toggle = useCallback((thread: FeedbackThread) => {
    // Развёрнутое читается из ref, а не из state: `/read` зависит от того, РАЗВОРАЧИВАЕМ мы
    // сейчас карточку или сворачиваем, и вычислять это внутри setState-апдейтера нельзя —
    // апдейтер может быть вызван повторно, а запрос повторно уйти не должен.
    const expanding = !openRef.current.includes(thread.id);
    openRef.current = expanding
      ? [...openRef.current, thread.id]
      : openRef.current.filter((id) => id !== thread.id);
    setOpen(openRef.current);
    if (!shouldMarkRead({ expanding, thread })) return;
    markFeedbackRead(thread.id)
      .then(() => setThreads((cur) => markThreadRead(cur, thread.id)))
      // Курсор серверный: не отметилось сейчас — отметится на следующем открытии. Ронять на
      // это карточку с текстом ответа перед глазами было бы хуже самой ошибки.
      .catch(() => undefined);
  }, []);

  const state = feedbackScreenState({ threads, failed });

  // Обращений нет — экран это и есть форма, ровно сегодняшняя, без обёрток и отличий.
  if (state === 'compose') return <FeedbackComposeScreen />;

  if (state !== 'list') {
    // Пока не знаем, что показывать, заголовок — тот же, по которому сюда пришли из меню: он
    // верен в обеих развязках, а «Твои обращения» над будущей формой было бы враньём.
    return (
      <Screen title="Написать нам" onBack={() => nav.goBack()}>
        {state === 'failed' ? (
          <View style={styles.failure}>
            {/* Тач-цель у текстовой ссылки добирается hitSlop'ом до 44pt: сама строка ниже. */}
            <Pressable
              onPress={retry}
              hitSlop={{ top: 14, bottom: 14, left: 20, right: 20 }}
              accessibilityRole="button"
            >
              <Text style={styles.retry}>Не удалось загрузить. Повторить</Text>
            </Pressable>
          </View>
        ) : (
          <View style={styles.skeletons}>
            <FeedbackThreadCardSkeleton />
            <FeedbackThreadCardSkeleton />
            <FeedbackThreadCardSkeleton />
          </View>
        )}
      </Screen>
    );
  }

  return (
    <Screen
      title="Твои обращения"
      onBack={() => nav.goBack()}
      headerRight={
        // «Написать ещё» — иконкой в шапке. Не плавающей кнопкой и не полосой внизу: полоса
        // внизу читается как поле чата (а треда тут нет), FAB над списком из трёх карточек
        // навязывает «пиши ещё».
        <Pressable
          onPress={() => nav.navigate('FeedbackCompose')}
          hitSlop={12}
          style={styles.headerBtn}
          accessibilityRole="button"
          accessibilityLabel="Написать нам"
        >
          <Ionicons name="create-outline" size={22} color={color.ink} />
        </Pressable>
      }
    >
      <FlatList
        data={threads ?? []}
        keyExtractor={(t) => String(t.id)}
        contentContainerStyle={styles.list}
        renderItem={({ item }) => (
          <FeedbackThreadCard
            thread={item}
            expanded={open.includes(item.id)}
            onToggle={() => toggle(item)}
          />
        )}
        onEndReached={loadMore}
        onEndReachedThreshold={0.6}
        ListFooterComponent={
          loadingMore ? <ActivityIndicator color={color.muted} style={styles.more} /> : null
        }
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { padding: space.gutter, gap: 12 },
  skeletons: { padding: space.gutter, gap: 12 },
  failure: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32 },
  retry: {
    fontFamily: font.semibold,
    fontSize: 15,
    color: color.primaryDeep,
    textDecorationLine: 'underline',
    textAlign: 'center',
  },
  headerBtn: { width: 32, height: 32, alignItems: 'center', justifyContent: 'center' },
  more: { marginTop: 16 },
});
