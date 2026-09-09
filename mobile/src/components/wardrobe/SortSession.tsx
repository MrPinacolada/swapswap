/* eslint-disable react-hooks/immutability -- Reanimated shared values (tx/ty) мутируются внутри
   ворклетов по построению; правило React-Compiler не умеет моделировать UI-поток. Прецедент —
   components/feed/SwipeDeck.tsx, с которого списан жест. */
import { Ionicons } from '@expo/vector-icons';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  ActivityIndicator,
  BackHandler,
  Pressable,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import Animated, {
  FadeIn,
  ReduceMotion,
  interpolate,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withSpring,
  withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { confirmDialog } from '../../store/dialog';
import { getReviewDeck, getWardrobeCategories, reviewWardrobeItem } from '../../api/wardrobe';
import { haptics } from '../../lib/haptics';
import { deckControlsGap } from '../../lib/narrowLayout';
import { track } from '../../lib/telemetry';
import { BUCKET_LABEL, bucketOf } from '../../lib/wardrobe';
import { SORT_DECK_CAP, sortSummaryLines } from '../../lib/wardrobeHome';
import type { RootStackParamList } from '../../navigation/types';
import { UNDO_TOAST_MS, useToast } from '../../store/toast';
import { color, font, radius, shadow, space, type } from '../../theme';
import type { WardrobeCustomCategory, WardrobeItem } from '../../types/wardrobe';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';
import { WardrobeItemSheet } from './WardrobeItemSheet';
import type { WardrobeItemHandle } from './WardrobeItemSheet';

/**
 * Сессия разбора («Витрина», docs/architecture/wardrobe-home-variants.md §5).
 *
 * **Что это по смыслу.** Единственный job гардероба, который двигает главную метрику (J2, мост
 * «не ношу → отдаю»), и единственный, у которого нет порога наполненности сверху. Whering продаёт
 * ровно это — «пролистать вещи и решить, от чего избавиться, не вставая с дивана», — а у нас жест
 * уже знаком по ленте.
 *
 * **Почему стековый экран, а не `<Modal>`.** Тап по карточке обязан открывать шторку вещи, а
 * `BottomSheetModal` рисуется порталом рядом с `NavigationContainer` — под любым нативным
 * Modal'ом его просто не видно. Из стекового экрана шторка ведёт себя как везде, и `useNavigation`
 * внутри неё живёт в своём дереве (память проекта: контент шторки рендерится ВНЕ навигатора,
 * см. инцидент 02.09).
 *
 * **Полярность жеста.** Направления те же, что в ленте (вправо = себе, влево = не себе), но
 * НАГРУЗКА инвертирована: в ленте последствие справа, здесь — слева. Поэтому налево переезжает и
 * визуальный вес: заливка give, белый текст. Крестик слева запрещён — он читается «выбросить», а
 * вещь идёт человеку; знак тот же, что несёт диск «Отдать» в баре.
 *
 * **«Отдаю» ничего не публикует.** Оно не отметка о разборе (её человек как раз не делал) и не
 * `POST /items`: вещь ложится в локальную стопку сессии, а карточку заполняют потом, руками.
 * Поэтому и кнопка итога называется «Заполнить и отдать», а не «Опубликовать».
 *
 * **Без геймификации.** Итог — расписка о сделанном: перечисляет, молчит про качество. Ни
 * «молодец», ни сравнения с прошлым разом, ни счётчика отданного (§4 п.8 + persona-fit §6:
 * оценочный итог — одна из трёх сторон, с которых приходит вина).
 */

/** Порог решения в точках. Мягче фидового (25% ширины ≈ 90–100pt): там за свайпом стоит заявка с
 *  замороженными баллами, здесь — отметка, которую отменяет один тап. */
/**
 * Дистанция срабатывания жеста. D-142 (владелец 2026-09-09: «карточка должна быть как в ленте с
 * теми же цифрами»): считается от ширины экрана ровно как в `SwipeDeck`, а не жёсткой
 * восьмидесяткой.
 *
 * Разница была не косметической. В ленте влево значит «мимо» — безобидно; здесь влево значит
 * «отдаю даром» — необратимо. При этом фиксированные 80 срабатывали РАНЬШЕ фидовой четверти
 * ширины на любом телефоне: выученный по ленте лёгкий флик отдавал вещь.
 */
const THRESHOLD_RATIO = 0.25;
const FLING_MS = 230;
const SPRING = { damping: 18, stiffness: 170, reduceMotion: ReduceMotion.System };

/** Два решения, как два направления в ленте. Третьего («потом», жест вниз) нет по слову
 *  владельца 2026-09-08: «не нужно добавлять третьего жеста» — вместо него кнопка «вернуть»
 *  посередине, как когда-то в ленте. Серверный `LATER` остаётся в контракте, UI его не шлёт. */
type Decision = 'give' | 'keep';

/** Тост-подтверждение с окном отмены. «Отдаю» подписано теплее остальных намеренно: это
 *  единственное решение сессии, у которого есть адресат, и оно же единственное, которого человек
 *  может стыдиться («приложение хочет, чтобы я всё раздала»). Слова «выбросить», «избавиться»,
 *  «хлам», «ненужное» на этом экране запрещены — вещь идёт человеку, а не на помойку. */
const UNDO_TEXT: Record<Decision, string> = {
  give: 'Пусть послужит ещё · Отменить',
  keep: 'Оставила себе · Отменить',
};

interface CardHandle {
  fling: (d: Decision) => void;
}

function pluralThings(n: number): string {
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return 'вещь';
  if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return 'вещи';
  return 'вещей';
}

/** Название вещи + её шкаф — «Джинсы · Низ». Полка (D-94) приоритетнее бакета: она и есть
 *  видимая категория вещи. */
function cardCaption(item: WardrobeItem, customs: WardrobeCustomCategory[]): string {
  const shelf = customs.find((c) => c.id === item.custom_category_id)?.name;
  return shelf ?? BUCKET_LABEL[bucketOf(item)];
}

/**
 * Одна карточка колоды. Ровно тот же приём, что в `SwipeDeck`: pan на UI-потоке через
 * reanimated + gesture-handler, `Gesture.Race` с тапом, коммит по `withTiming` с `runOnJS` в
 * конце — так решение приземляется ПОСЛЕ того, как карточка ушла, а не под пальцем.
 *
 * Отличие от фидовой одно: тап открывает шторку вещи, а не листает фото — у вещи гардероба
 * кадр один.
 */
const SortCard = forwardRef<
  CardHandle,
  {
    item: WardrobeItem;
    caption: string;
    active: boolean;
    onDecided: (d: Decision) => void;
    onOpen: () => void;
  }
>(function SortCard({ item, caption, active, onDecided, onOpen }, ref) {
  const { width } = useWindowDimensions();
  const offX = width * 1.4;
  const threshold = width * THRESHOLD_RATIO;
  const tx = useSharedValue(0);
  const ty = useSharedValue(0);
  const crossed = useSharedValue(false);

  const detent = useCallback(() => haptics.tick(), []);

  // Путь кнопок под колодой: та же анимация ухода, тот же коммит в конце — решение приземляется
  // ПОСЛЕ того, как карточка ушла, а не под пальцем.
  const fling = useCallback(
    (d: Decision) => {
      const t = { duration: FLING_MS, reduceMotion: ReduceMotion.System };
      tx.value = withTiming(d === 'keep' ? offX : -offX, t, (finished) => {
        if (finished) runOnJS(onDecided)(d);
      });
    },
    [tx, offX, onDecided],
  );
  useImperativeHandle(ref, () => ({ fling }), [fling]);

  const pan = Gesture.Pan()
    .enabled(active)
    .maxPointers(1)
    .onBegin(() => {
      crossed.value = false;
    })
    .onUpdate((e) => {
      tx.value = e.translationX;
      ty.value = e.translationY;
      // Один детент на вход в зону коммита; гистерезис перевзводит его только когда палец
      // заметно вернулся внутрь — иначе зависание на границе строчит очередью.
      const reach = Math.abs(e.translationX);
      const past = reach > threshold;
      if (past && !crossed.value) {
        crossed.value = true;
        runOnJS(detent)();
      } else if (!past && crossed.value && reach < threshold * 0.72) {
        crossed.value = false;
      }
    })
    .onEnd((e) => {
      const t = { duration: FLING_MS, reduceMotion: ReduceMotion.System };
      const right = e.translationX > threshold || e.velocityX > 800;
      const left = e.translationX < -threshold || e.velocityX < -800;
      if (right || left) {
        tx.value = withTiming(right ? offX : -offX, t, (f) => {
          if (f) runOnJS(onDecided)(right ? 'keep' : 'give');
        });
        return;
      }
      crossed.value = false;
      tx.value = withSpring(0, SPRING);
      ty.value = withSpring(0, SPRING);
    });

  // Тап — подробности вещи. Race с паном: перетаскивание активирует пан, неподвижное касание —
  // тап, и оба никогда не выигрывают разом.
  const tap = Gesture.Tap()
    .enabled(active)
    .maxDuration(250)
    .onEnd((_e, success) => {
      if (success) runOnJS(onOpen)();
    });

  const cardStyle = useAnimatedStyle(() => {
    if (!active) {
      return { transform: [{ translateY: 10 }, { scale: 0.96 }], opacity: 0.9 };
    }
    return {
      // Карточка уже побывала «следующей» с opacity 0.9 — Reanimated не сбрасывает свойство,
      // которого нет в новом стиле, и сквозь верхнюю карточку просвечивало название следующей
      // (симулятор 2026-09-07). Задаём opacity явно.
      opacity: 1,
      transform: [
        { translateX: tx.value },
        { translateY: ty.value },
        { rotate: `${interpolate(tx.value, [-width, 0, width], [-9, 0, 9])}deg` },
      ],
    };
  }, [active, width]);
  const giveOpacity = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [-threshold, 0], [1, 0], 'clamp') : 0,
  }));
  const keepOpacity = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [0, threshold], [0, 1], 'clamp') : 0,
  }));

  // Карточка — грамматика ленты (`SwipeCard`), а не своя плита с вырезкой: фото на всю карточку,
  // название поверх снизу тенью, факт о вещи чипом (owner 2026-09-08: «свайп-лента как
  // основная, а не новые придумки»). Показываем ОРИГИНАЛ, как в ленте, — вырезка с альфой в
  // «cover» режется по краям; оригинала нет только у чужих вещей, а их в колоде не бывает.
  const uri = item.original_photo_url ?? item.photo;

  return (
    <GestureDetector gesture={Gesture.Race(pan, tap)}>
      <Animated.View
        style={[styles.cardSlot, cardStyle]}
        pointerEvents={active ? 'auto' : 'none'}
        accessibilityLabel={`${item.title ?? 'Вещь'}, ${caption}`}
        accessibilityHint="Свайп влево — отдать даром, вправо — оставить себе, тап — подробности"
      >
        <View style={styles.card}>
          <Img
            uri={uri}
            style={styles.photo}
            contentFit="cover"
            recyclingKey={`sort-${item.id}-${uri}`}
          />
          {/* Верхний ряд карточки — тот же слот, где лента держит баллы и примерку. Здесь он
              говорит о принадлежности: без этого со второй карточки экран неотличим от ленты
              чужих вещей (оба ревью 2026-09-08). Непрозрачный, как чип владелицы в ленте:
              полупрозрачный белый на светлом фото не читается. */}
          <View style={styles.ownPill} pointerEvents="none">
            <Text style={styles.ownPillText}>Из твоего шкафа</Text>
          </View>
          <View style={styles.info} pointerEvents="none">
            <Text style={styles.title} numberOfLines={2} maxFontSizeMultiplier={1.2}>
              {item.title ?? 'Без названия'}
            </Text>
            <View style={styles.row}>
              <View style={styles.chip}>
                <Text style={styles.chipText} numberOfLines={1}>
                  {caption}
                </Text>
              </View>
            </View>
          </View>
        </View>

        {/* Штампы — метрики и якоря ленты (`SwipeDeck.badge`): штамп стоит на стороне,
            ПРОТИВОПОЛОЖНОЙ движению, и остаётся в поле зрения, пока карточка уезжает; кант 4,
            26pt, ЗАГЛАВНЫМИ. Крестика нет ни на одной стороне. */}
        <Animated.View style={[styles.stamp, styles.stampRight, giveOpacity]} pointerEvents="none">
          <View style={[styles.stampBox, styles.stampGive]}>
            <Text style={[styles.stampText, styles.stampGiveText]}>ОТДАЮ ДАРОМ</Text>
          </View>
        </Animated.View>
        <Animated.View style={[styles.stamp, styles.stampLeft, keepOpacity]} pointerEvents="none">
          <View style={[styles.stampBox, styles.stampKeep]}>
            <Text style={[styles.stampText, styles.stampKeepText]}>ОСТАВЛЯЮ СЕБЕ</Text>
          </View>
        </Animated.View>
      </Animated.View>
    </GestureDetector>
  );
});

export function SortSession() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const { width } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const reduceMotion = useReducedMotion();

  // `null` — ещё грузим. Пустой массив — знаем, что разбирать нечего; путать эти два состояния
  // здесь особенно дорого: «Всё на месте» на неотвеченном запросе — прямая неправда.
  const [deck, setDeck] = useState<WardrobeItem[] | null>(null);
  const [customs, setCustoms] = useState<WardrobeCustomCategory[]>([]);
  const [loadError, setLoadError] = useState(false);
  const [cursor, setCursor] = useState(0);
  const [counts, setCounts] = useState({ keep: 0, give: 0 });
  const [pile, setPile] = useState<WardrobeItem[]>([]);
  const detailRef = useRef<WardrobeItemHandle>(null);
  /**
   * Очередь запросов НА ВЕЩЬ. Без неё отмена на медленной сети могла лечь на сервер РАНЬШЕ
   * отменяемого решения: две независимые отправки, порядок доставки не гарантирован, и «оставляю»
   * оставалось записанным — вещь молча выпадала из разбора на неделю, хотя человек её вернул.
   *
   * Last-write-wins на сервере (см. `set_review`) правилен ровно при том условии, что «последняя
   * запись» это последнее РЕШЕНИЕ, а не последний долетевший пакет.
   */
  const chain = useRef(new Map<number, Promise<unknown>>());
  const sendReview = useCallback((id: number, decision: 'keep' | 'later' | 'reset') => {
    const prev = chain.current.get(id) ?? Promise.resolve();
    const next = prev.then(() => reviewWardrobeItem(id, decision));
    chain.current.set(
      id,
      next.catch(() => undefined),
    );
    return next;
  }, []);
  /** Отмены за сессию — шаг воронки: много отмен значит, что жест понимают неверно. */
  const undosRef = useRef(0);
  const startedRef = useRef(0);
  /** Итог шлём РОВНО один раз: экран уходит и по кнопке, и по свайпу, и по стрелке Android. */
  const endedRef = useRef(false);
  const cardRef = useRef<CardHandle>(null);

  // Признак ошибки снимает ВЫЗЫВАЮЩИЙ («Повторить»), а не сама загрузка: синхронный setState в
  // теле эффекта — каскадный рендер и ошибка линта (тот же приём, что в `WardrobeScreen`).
  const load = useCallback(() => {
    // D-142: колода приезжает с сервера. Раньше клиент тянул ВЕСЬ шкаф и отбирал её сам
    // (`sortSessionDeck`), а с пагинацией списка он собирал бы её из первой страницы, то есть из
    // начала шкафа, а не из того, что реально ждёт разбора.
    getReviewDeck(SORT_DECK_CAP)
      .then((rows) => {
        setDeck(rows);
        track('client:wardrobe_sort', { event: 'opened', deck_size: rows.length });
      })
      .catch(() => {
        setDeck(null);
        setLoadError(true);
      });
    getWardrobeCategories()
      .then(setCustoms)
      .catch(() => undefined); // подпись карточки переживёт бакетом — это не повод рушить сессию
  }, []);

  useEffect(() => {
    // Метка старта — в эффекте, а не в `useRef(Date.now())`: вызывать нечистую функцию во время
    // рендера нельзя (React Compiler), а первый рендер и монтирование здесь совпадают.
    startedRef.current = Date.now();
    load();
  }, [load]);

  const current = deck?.[cursor] ?? null;
  const next = deck?.[cursor + 1] ?? null;

  /** Последнее решение — единственное, что можно отменить (как в ленте). Ref: его читает
   *  замыкание тоста, и повторное нажатие не должно откатить дважды. */
  const lastRef = useRef<{ item: WardrobeItem; d: Decision; index: number } | null>(null);

  /** Отмена последнего решения. Возвращает ровно ту карточку, а не «шаг назад». Идемпотентна:
   *  второй вызов не находит решения и молчит. */
  const undoLast = useCallback(() => {
    const last = lastRef.current;
    if (last == null) return;
    lastRef.current = null;
    const { item, d, index } = last;
    haptics.oops();
    undosRef.current += 1;
    setCounts((c) => ({ ...c, [d]: Math.max(0, c[d] - 1) }));
    if (d === 'give') setPile((p) => p.filter((x) => x.id !== item.id));
    // Молчим на ошибке: отметку вернуть не вышло, но карточка на экране — человек решит заново.
    else void sendReview(item.id, 'reset').catch(() => undefined);
    setCursor(index);
  }, [sendReview]);

  const decide = useCallback(
    (item: WardrobeItem, d: Decision, index: number) => {
      // Грамматика lib/haptics: «оставляю» — ambient arrive, «отдаю» — решение с телом.
      // `moment` не трогаем.
      if (d === 'keep') haptics.arrive();
      else haptics.commit();
      lastRef.current = { item, d, index };
      setCursor(index + 1);
      setCounts((c) => ({ ...c, [d]: c[d] + 1 }));
      if (d === 'give') {
        setPile((p) => [...p, item]);
        // Решение «отдаю» на сервер не уходит вовсе — стопка живёт на экране до заполнения
        // карточек. Значит и посчитать его может только клиент.
        track('client:wardrobe_sort', { event: 'give', position: index + 1 });
      } else {
        void sendReview(item.id, d).catch((e: unknown) => {
          // Отметка не легла — возвращаем карточку сами (если человек ещё не ушёл дальше) и
          // говорим прямо. Тост одноместный: ошибка сверху undo-тоста и так его съедает, так
          // пусть хотя бы состояние экрана совпадает со словами.
          if (lastRef.current?.item.id === item.id) undoLast();
          showToast(
            e instanceof ApiClientError ? e.message : 'Отметка не сохранилась — проверь связь.',
          );
        });
      }
      showToast(UNDO_TEXT[d], {
        variant: 'undo',
        durationMs: UNDO_TOAST_MS,
        onPress: undoLast,
      });
    },
    [showToast, undoLast, sendReview],
  );

  const onDecided = useCallback(
    (d: Decision) => {
      if (current == null) return;
      decide(current, d, cursor);
    },
    [current, cursor, decide],
  );

  const openDetail = useCallback(() => {
    if (current == null) return;
    track('client:tap', { target: 'wardrobe_item_open', source: 'deck' });
    detailRef.current?.open(current);
  }, [current]);

  const onItemChanged = useCallback((wi: WardrobeItem) => {
    setDeck((prev) => (prev ?? []).map((i) => (i.id === wi.id ? wi : i)));
    setPile((prev) => prev.map((i) => (i.id === wi.id ? wi : i)));
  }, []);
  const onItemDeleted = useCallback((id: number) => {
    setDeck((prev) => (prev ?? []).filter((i) => i.id !== id));
    setPile((prev) => prev.filter((i) => i.id !== id));
  }, []);

  /**
   * Итог сессии — последний шаг воронки (D-142). Только клиент знает, сколько карточек показали,
   * чем сессия кончилась и пользовались ли отменой: решение «отдаю» на сервер до публикации не
   * уходит вовсе, а конец сессии сервер не видит в принципе.
   *
   * Шлём ровно один раз: экран закрывается по кнопке, по свайпу и по аппаратной стрелке.
   */
  const endSession = useCallback(
    (reason: 'finished' | 'closed' | 'filled') => {
      if (endedRef.current) return;
      endedRef.current = true;
      track('client:wardrobe_sort', {
        event: 'ended',
        reason,
        seen: cursor,
        kept: counts.keep,
        given: counts.give,
        undos: undosRef.current,
        exhausted: deck != null && cursor >= deck.length,
        pile: pile.length,
        duration_sec: Math.round((Date.now() - startedRef.current) / 1000),
      });
    },
    [cursor, counts.keep, counts.give, deck, pile.length],
  );

  /** Черновики по одной: первая вещь стопки открывается сразу, остальные едут очередью. `replace`,
   *  а не `push`: возвращаться в разобранную колоду не к чему, и «назад» из формы обязан вести в
   *  гардероб, а не в пустую сессию. */
  const fillAndGive = useCallback(() => {
    const [first, ...rest] = pile;
    if (first == null) return;
    haptics.commit();
    endSession('filled');
    nav.replace('WardrobeGive', {
      source: 'sort',
      wardrobeItemId: first.id,
      queue: rest.map((i) => i.id),
    });
  }, [nav, pile, endSession]);

  /** «Ещё фото» из расписки: закрываем разбор и открываем шторку добавления на табе гардероба.
   *  Своей шторки у этого экрана нет и заводить её незачем — она одна на весь гардероб. */
  const addMore = useCallback(() => {
    haptics.tick();
    endSession('closed');
    nav.navigate('Tabs', { screen: 'Wardrobe', params: { addSeq: Date.now() } });
  }, [nav, endSession]);

  /** Выход. Стопка «отдаю» живёт только здесь (на сервер уходит уже черновик), поэтому уйти с
   *  непустой стопкой молча нельзя — это потеря ровно тех решений, ради которых экран построен. */
  const close = useCallback(() => {
    if (pile.length === 0) {
      endSession('closed');
      nav.goBack();
      return;
    }
    void confirmDialog({
      title: `В стопке ${pile.length} ${pluralThings(pile.length)}`,
      body: 'Заполним карточки сейчас? Если выйти, стопка не сохранится.',
      confirmLabel: 'Заполнить и отдать',
      cancelLabel: 'Выйти без них',
      danger: false,
    }).then((ok) => {
      if (ok) fillAndGive();
      else {
        endSession('closed');
        nav.goBack();
      }
    });
  }, [nav, pile.length, fillAndGive, endSession]);

  // Аппаратная стрелка Android идёт МИМО кнопки закрытия, и стопка терялась молча — ровно то, от
  // чего экран защищает диалогом. Перехватываем и уводим в тот же `close`.
  //
  // Краевой свайп iOS закрыт отдельно, в опциях роута (`gestureEnabled: false`): жест отменить
  // нечем, он завершается раньше, чем можно спросить.
  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      close();
      return true; // событие съедено: уход разрешает только `close`
    });
    return () => sub.remove();
  }, [close]);

  // Колода кончилась — сессия закончилась сама. Отдельно от `close`: расписку человек может
  // разглядывать сколько угодно, а событие про итог должно уйти в момент, когда итог наступил.
  useEffect(() => {
    if (deck != null && cursor >= deck.length && deck.length > 0) endSession('finished');
  }, [deck, cursor, endSession]);

  const summary = useMemo(() => sortSummaryLines(counts), [counts]);
  const decided = counts.keep + counts.give;
  const caption = current ? cardCaption(current, customs) : '';
  const nextCaption = next ? cardCaption(next, customs) : '';

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.topBar}>
        <Pressable
          onPress={close}
          hitSlop={12}
          style={styles.closeBtn}
          accessibilityRole="button"
          accessibilityLabel="Закрыть разбор"
        >
          <Ionicons name="close" size={24} color={color.ink} />
        </Pressable>
        <Text style={styles.topTitle}>Разбор</Text>
        {/* Симметричная пустышка — заголовок держится по центру и не ездит от длины подписи. */}
        <View style={styles.closeBtn} />
      </View>

      {deck == null && loadError ? (
        <View style={styles.center}>
          <Text style={styles.emptyTitle}>Не получилось открыть разбор</Text>
          <Text style={styles.emptyBody}>Проверь связь и попробуй ещё раз.</Text>
          <View style={styles.centerAction}>
            <Button
              label="Повторить"
              onPress={() => {
                setLoadError(false);
                load();
              }}
            />
          </View>
        </View>
      ) : deck == null ? (
        <View style={styles.center}>
          <ActivityIndicator color={color.primary} />
        </View>
      ) : current != null ? (
        <>
          {/* Одна строка на два смысла, и переход между ними — не экономия места. Пока решений
              нет, тут инструкция; как только первое сделано, инструкция отработала, а нужным
              становится ход СЕССИИ. Ход — не долг: колода капнута заранее, «3 из 8» говорит
              «осталось немного», а не «ты должна восемь». Счётчика в заголовке нет намеренно —
              там он стал бы TODO-бейджем, от которых этот экран и уходил. */}
          <Text style={styles.hint}>
            {decided === 0
              ? 'Влево отдаю даром · вправо оставляю себе'
              : `Осталось ${deck.length - cursor} ${pluralThings(deck.length - cursor)}`}
          </Text>
          {/* Раскладка колоды — как в ленте (`SwipeDeck`): карточка занимает площадь, а две
              круглые кнопки СЕДЛАЮТ её нижний край (полоса под карточкой — ровно под них).
              Никаких подписей под кнопками и третьей кнопки: у ленты их нет, «потом» — жест
              вниз, и подсказка сверху его называет (owner 2026-09-08). */}
          <View style={styles.deck}>
            <View style={styles.cardArea}>
              {next != null ? (
                <SortCard
                  key={next.id}
                  item={next}
                  caption={nextCaption}
                  active={false}
                  onDecided={onDecided}
                  onOpen={openDetail}
                />
              ) : null}
              <SortCard
                key={current.id}
                ref={cardRef}
                item={current}
                caption={caption}
                active
                onDecided={onDecided}
                onOpen={openDetail}
              />
            </View>
            {/* Две кнопки ровно как в ленте (`SwipeDeck.controls`): 62 слева, 68 справа, тот же
                зазор `deckControlsGap`. Форма и размеры — ленты, цвета и знаки — по смыслу
                разбора (гейт UX 2026-09-08): слева зелёная заливка с белым подарком — единственный
                глиф Ionicons, значащий «дарю» без оттенка «удаляю»; справа белый контур с графитовой
                галочкой — «оставляю, вопрос закрыт». Сердце здесь нельзя: в ленте оно «беру чужое».
                Средней кнопки «вернуть» нет (owner) — отмена живёт в тосте. */}
            <View style={[styles.controls, { gap: deckControlsGap(width) }]}>
              <Pressable
                onPress={() => cardRef.current?.fling('give')}
                style={({ pressed }) => [styles.action, styles.giveBtn, pressed && styles.pressed]}
                accessibilityRole="button"
                accessibilityLabel="Отдаю даром"
              >
                <Ionicons name="gift" size={28} color={color.white} />
              </Pressable>
              <Pressable
                onPress={() => cardRef.current?.fling('keep')}
                style={({ pressed }) => [styles.action, styles.keepBtn, pressed && styles.pressed]}
                accessibilityRole="button"
                accessibilityLabel="Оставляю себе"
              >
                <Ionicons name="checkmark" size={32} color={color.ink} />
              </Pressable>
            </View>
          </View>

          {/* Видимая стопка «отдаю» (оба ревью 2026-09-08: стопка жила только в стейте, и
              человек не мог проверить себя перед необратимым шагом). Место держим всегда, иначе
              появление первой вещи дёргало бы кнопки. Подпись про «отправим, когда заполнишь» —
              здесь же: раскрывать это надо в момент первого «отдаю», а не в конце. */}
          <View style={styles.pileRow}>
            {pile.length > 0 ? (
              <>
                <View style={styles.pileThumbs}>
                  {pile.slice(-4).map((it, i) => (
                    <Img
                      key={it.id}
                      uri={it.original_photo_url ?? it.photo}
                      style={[styles.pileThumb, i > 0 ? styles.pileThumbNext : null]}
                      contentFit="cover"
                      recyclingKey={`pile-${it.id}`}
                    />
                  ))}
                </View>
                <View style={styles.pileText}>
                  <Text style={styles.pileTitle} numberOfLines={1}>
                    Отдаю даром · {pile.length}
                  </Text>
                  <Text style={styles.pileSub} numberOfLines={1}>
                    Отправим, когда заполнишь карточки
                  </Text>
                </View>
              </>
            ) : null}
          </View>

          <View style={{ height: Math.max(insets.bottom, space.md) }} />
        </>
      ) : (
        <Animated.View
          style={styles.center}
          entering={reduceMotion ? undefined : FadeIn.duration(220).reduceMotion(ReduceMotion.System)}
        >
          {decided === 0 ? (
            <>
              <Text style={styles.emptyTitle}>Всё на месте</Text>
              <Text style={styles.emptyBody}>Загляни, когда захочется разобрать ещё.</Text>
            </>
          ) : (
            <>
              <Text style={styles.emptyTitle}>Разобрали</Text>
              {/* Расписка показывает ВЕЩИ, а не только числа: строка «Отдаю даром — 2» без
                  единой миниатюры не давала проверить себя перед заполнением карточек. */}
              {pile.length > 0 ? (
                <View style={styles.summaryThumbs}>
                  {pile.map((it) => (
                    <Img
                      key={it.id}
                      uri={it.original_photo_url ?? it.photo}
                      style={styles.summaryThumb}
                      contentFit="cover"
                      recyclingKey={`sum-${it.id}`}
                    />
                  ))}
                </View>
              ) : null}
              <View style={styles.receipt}>
                {summary.map((row) => (
                  <Text key={row.key} style={styles.receiptLine}>
                    {row.text}
                  </Text>
                ))}
              </View>
            </>
          )}
          <View style={styles.centerAction}>
            {pile.length > 0 ? (
              <Button label="Заполнить и отдать" variant="give" onPress={fillAndGive} />
            ) : null}
            {/* D-142: «Ещё фото» вернулась — спека (§5) обещала её в расписке, а в коде её не
                было. Смысл ровно в том, что колода кончилась: разбирать больше нечего, и
                единственное осмысленное продолжение — донести в шкаф ещё вещей. Ghost, а не
                вторая заливка: главное действие тут отдача, а это выход в соседний сценарий. */}
            <Button label="Ещё фото" variant="ghost" onPress={addMore} />
            <Button label="Закрыть" variant="ghost" onPress={close} />
          </View>
        </Animated.View>
      )}

      <WardrobeItemSheet ref={detailRef} onChanged={onItemChanged} onDeleted={onItemDeleted} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space.gutter,
    paddingTop: space.sm,
    paddingBottom: space.sm,
  },
  topTitle: { ...type.screen },
  closeBtn: { width: 32, height: 32, alignItems: 'center', justifyContent: 'center' },
  center: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: 8,
  },
  centerAction: { alignSelf: 'stretch', gap: 10, marginTop: space.lg },
  emptyTitle: {
    fontFamily: font.display,
    fontSize: 22,
    letterSpacing: -0.5,
    color: color.ink,
    textAlign: 'center',
  },
  emptyBody: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
  },
  // Расписка: ровные строки без иконок, галочек и процентов — перечисление сделанного.
  receipt: { marginTop: space.sm, gap: 4, alignItems: 'center' },
  receiptLine: { fontFamily: font.medium, fontSize: 16, color: color.ink },
  hint: {
    fontFamily: font.regular,
    fontSize: 13,
    color: color.muted,
    textAlign: 'center',
    paddingHorizontal: space.gutter,
    paddingBottom: space.sm,
  },
  // Те же 12 по бокам и 38 снизу, что у `SwipeDeck.deck`: полоса под карточкой — под кнопки,
  // которые седлают её край (Tinder: наполовину на карточке, наполовину под ней).
  deck: { flex: 1, paddingHorizontal: 12, paddingBottom: 38 },
  cardArea: { flex: 1 },
  cardSlot: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  // Карточка ленты: фото на всю площадь, скругление xl, тень float (`SwipeCard.card`).
  card: {
    flex: 1,
    borderRadius: radius.xl,
    overflow: 'hidden',
    backgroundColor: color.surface,
    ...shadow.float,
  },
  photo: { flex: 1 },
  // Инфо-блок как в ленте: над ~34pt, которые кнопки накрывают снизу; заголовок белым с тенью
  // вместо скрима — на тёмных фото не видна, на светлых не даёт заголовку раствориться.
  info: { position: 'absolute', left: 0, right: 0, bottom: 46, paddingHorizontal: 18, gap: 10 },
  title: {
    color: color.white,
    fontFamily: font.bold,
    fontSize: 22,
    textShadowColor: 'rgba(0,0,0,0.45)',
    textShadowOffset: { width: 0, height: 1 },
    textShadowRadius: 6,
  },
  row: { flexDirection: 'row', gap: 8 },
  // Графит с прозрачностью, не белый 0.22: на светлых фото (стена за пальто) белый чип
  // растворялся вместе с текстом.
  chip: {
    backgroundColor: 'rgba(39,33,40,0.55)',
    borderRadius: radius.pill,
    paddingVertical: 5,
    paddingHorizontal: 12,
  },
  chipText: { color: color.white, fontSize: 13, fontFamily: font.semibold },
  // Пилюля принадлежности — материал чипа владелицы в ленте: непрозрачный белый, тёмный текст.
  ownPill: {
    position: 'absolute',
    top: 22,
    left: 14,
    backgroundColor: 'rgba(255,255,255,0.94)',
    borderRadius: radius.pill,
    paddingVertical: 6,
    paddingHorizontal: 12,
  },
  ownPillText: { color: color.ink, fontSize: 13, fontFamily: font.semibold },
  // Штампы — метрики `SwipeDeck.badge`: кант 4, 26pt display, −11°, отступ 30 от края.
  stamp: { position: 'absolute', top: 30 },
  stampLeft: { left: 30 },
  stampRight: { right: 30 },
  stampBox: {
    borderWidth: 4,
    borderRadius: radius.md,
    paddingVertical: 7,
    paddingHorizontal: 16,
    transform: [{ rotate: '-11deg' }],
  },
  // Зелёный — «отдаю», как заливка левой кнопки; роза запрещена (значит «беру чужое»).
  stampGive: { borderColor: color.give, backgroundColor: 'rgba(74,107,84,0.16)' },
  stampGiveText: { color: color.giveDeep },
  stampKeep: { borderColor: color.ink, backgroundColor: 'rgba(39,33,40,0.12)' },
  stampKeepText: { color: color.ink },
  stampText: { fontFamily: font.display, letterSpacing: -0.5, fontSize: 26 },
  // Стопка «отдаю» под колодой: миниатюры внахлёст + счётчик и подпись про отправку.
  pileRow: {
    minHeight: 52,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingHorizontal: space.gutter,
    paddingTop: 6,
  },
  pileThumbs: { flexDirection: 'row' },
  pileThumb: {
    width: 36,
    height: 36,
    borderRadius: 11,
    borderWidth: 2,
    borderColor: color.bg,
    backgroundColor: color.surfaceSunk,
  },
  pileThumbNext: { marginLeft: -10 },
  pileText: { flexShrink: 1 },
  pileTitle: { fontFamily: font.semibold, fontSize: 14, color: color.giveDeep },
  pileSub: { fontFamily: font.regular, fontSize: 12.5, color: color.muted },
  summaryThumbs: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'center',
    gap: 8,
    marginTop: space.md,
    maxWidth: 320,
  },
  summaryThumb: {
    width: 56,
    height: 56,
    borderRadius: 14,
    backgroundColor: color.surfaceSunk,
  },
  // Кнопки — копия геометрии ленты (`SwipeDeck.controls/action`): абсолютно у низа колоды,
  // седлают край карточки; левая 62, правая 68. Цвета — по смыслу разбора, не ленты: слева
  // зелёная заливка «отдаю» (вес там, где последствие), справа контур с галочкой «оставляю»;
  // роза здесь запрещена (значит «беру чужое»), крестика нет ни на одной стороне.
  controls: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 12,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 5,
  },
  action: {
    width: 62,
    height: 62,
    borderRadius: 31,
    alignItems: 'center',
    justifyContent: 'center',
    ...shadow.card,
  },
  // Левая — как «Пропустить» в ленте: белая с кантом; знак «отдаю» зелёный, тот же плюс, что
  // на диске «Отдать» в баре. Крестика нет: «отдать» — не «выбросить».
  // Слева — зелёное пятно с белым знаком, один в один диск «Отдать» в баре: узнавание
  // бесплатное, вес там, где последствие.
  giveBtn: { backgroundColor: color.give },
  // Правая — габарит «Беру» из ленты (68), но белый контур: «оставляю себе» — исход без
  // последствий и не должен быть самым тяжёлым пятном экрана.
  keepBtn: {
    width: 68,
    height: 68,
    borderRadius: 34,
    backgroundColor: color.surface,
    borderWidth: 1.5,
    borderColor: color.line,
  },
  pressed: { transform: [{ scale: 0.92 }] },
});
