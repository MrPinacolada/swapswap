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
import { ActivityIndicator, Pressable, StyleSheet, Text, View, useWindowDimensions } from 'react-native';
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
import { getWardrobe, getWardrobeCategories, reviewWardrobeItem } from '../../api/wardrobe';
import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import { BUCKET_LABEL, bucketOf } from '../../lib/wardrobe';
import { sortSessionDeck, sortSummaryLines } from '../../lib/wardrobeHome';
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
const THRESHOLD = 80;
const FLING_MS = 230;
const SPRING = { damping: 18, stiffness: 170, reduceMotion: ReduceMotion.System };

type Decision = 'give' | 'keep' | 'later';

/** Тост-подтверждение с окном отмены. «Отдаю» подписано теплее остальных намеренно: это
 *  единственное решение сессии, у которого есть адресат, и оно же единственное, которого человек
 *  может стыдиться («приложение хочет, чтобы я всё раздала»). Слова «выбросить», «избавиться»,
 *  «хлам», «ненужное» на этом экране запрещены — вещь идёт человеку, а не на помойку. */
const UNDO_TEXT: Record<Decision, string> = {
  give: 'Пусть послужит ещё · Отменить',
  keep: 'Оставила себе · Отменить',
  later: 'Отложила · Отменить',
};

interface CardHandle {
  fling: (d: Decision) => void;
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
 * Отличий от фидовой два: третье направление (вниз = «Потом») и то, что тап открывает шторку
 * вещи, а не листает фото — у вещи гардероба кадр один.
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
  const { width, height } = useWindowDimensions();
  const offX = width * 1.4;
  const offY = height * 0.9;
  const tx = useSharedValue(0);
  const ty = useSharedValue(0);
  const crossed = useSharedValue(false);

  const detent = useCallback(() => haptics.tick(), []);

  // Путь кнопок (три пилюли под колодой): та же анимация ухода, тот же коммит в конце — решение
  // приземляется ПОСЛЕ того, как карточка ушла, а не под пальцем.
  const fling = useCallback(
    (d: Decision) => {
      const t = { duration: FLING_MS, reduceMotion: ReduceMotion.System };
      if (d === 'later') {
        ty.value = withTiming(offY, t, (finished) => {
          if (finished) runOnJS(onDecided)('later');
        });
        return;
      }
      tx.value = withTiming(d === 'keep' ? offX : -offX, t, (finished) => {
        if (finished) runOnJS(onDecided)(d);
      });
    },
    [tx, ty, offX, offY, onDecided],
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
      const reach = Math.max(Math.abs(e.translationX), Math.max(e.translationY, 0));
      const past = reach > THRESHOLD;
      if (past && !crossed.value) {
        crossed.value = true;
        runOnJS(detent)();
      } else if (!past && crossed.value && reach < THRESHOLD * 0.72) {
        crossed.value = false;
      }
    })
    .onEnd((e) => {
      const t = { duration: FLING_MS, reduceMotion: ReduceMotion.System };
      const down = e.translationY > THRESHOLD && e.translationY > Math.abs(e.translationX);
      const right = e.translationX > THRESHOLD || e.velocityX > 800;
      const left = e.translationX < -THRESHOLD || e.velocityX < -800;
      if (down) {
        ty.value = withTiming(offY, t, (f) => {
          if (f) runOnJS(onDecided)('later');
        });
        return;
      }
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
    opacity: active ? interpolate(tx.value, [-THRESHOLD, 0], [1, 0], 'clamp') : 0,
  }));
  const keepOpacity = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [0, THRESHOLD], [0, 1], 'clamp') : 0,
  }));
  const laterOpacity = useAnimatedStyle(() => ({
    opacity: active ? interpolate(ty.value, [0, THRESHOLD], [0, 1], 'clamp') : 0,
  }));

  const showCutout = item.has_cutout && item.display_mode === 'AUTO' && item.bg_status === 'DONE';

  return (
    <GestureDetector gesture={Gesture.Race(pan, tap)}>
      <Animated.View
        style={[styles.cardSlot, cardStyle]}
        pointerEvents={active ? 'auto' : 'none'}
        accessibilityLabel={`${item.title ?? 'Вещь'}, ${caption}`}
      >
        <View style={styles.card}>
          <View style={styles.cardPhoto}>
            <Img
              uri={item.photo}
              style={StyleSheet.absoluteFill}
              contentFit={showCutout ? 'contain' : 'cover'}
              recyclingKey={`sort-${item.id}-${item.photo}`}
            />
          </View>
          <Text style={styles.cardTitle} numberOfLines={1}>
            {item.title ?? 'Без названия'}
          </Text>
          <Text style={styles.cardSub} numberOfLines={1}>
            {caption}
          </Text>
        </View>

        {/* Бейдж стоит на той стороне, куда идёт палец: зелёный вес физически слева, там же, где
            последствие (гейт UX §4). Крестика нет ни на одной стороне. */}
        <Animated.View style={[styles.stamp, styles.stampLeft, giveOpacity]} pointerEvents="none">
          <View style={[styles.stampBox, styles.stampGive]}>
            <Text style={[styles.stampText, styles.stampGiveText]}>Отдаю даром</Text>
          </View>
        </Animated.View>
        <Animated.View style={[styles.stamp, styles.stampRight, keepOpacity]} pointerEvents="none">
          <View style={[styles.stampBox, styles.stampKeep]}>
            <Text style={[styles.stampText, styles.stampKeepText]}>Оставляю себе</Text>
          </View>
        </Animated.View>
        <Animated.View style={[styles.stampDown, laterOpacity]} pointerEvents="none">
          <View style={[styles.stampBox, styles.stampLater]}>
            <Text style={[styles.stampText, styles.stampLaterText]}>Потом</Text>
          </View>
        </Animated.View>
      </Animated.View>
    </GestureDetector>
  );
});

export function SortSession() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const reduceMotion = useReducedMotion();

  // `null` — ещё грузим. Пустой массив — знаем, что разбирать нечего; путать эти два состояния
  // здесь особенно дорого: «Всё на месте» на неотвеченном запросе — прямая неправда.
  const [deck, setDeck] = useState<WardrobeItem[] | null>(null);
  const [customs, setCustoms] = useState<WardrobeCustomCategory[]>([]);
  const [loadError, setLoadError] = useState(false);
  const [cursor, setCursor] = useState(0);
  const [counts, setCounts] = useState({ keep: 0, give: 0, later: 0 });
  const [pile, setPile] = useState<WardrobeItem[]>([]);
  // Одна подпись на сессию, при ПЕРВОМ свайпе влево: «отдаю» не публикует, и человек обязан
  // узнать это в момент, когда он это сделал, а не из кнопки в конце.
  const [pileHinted, setPileHinted] = useState(false);
  const detailRef = useRef<WardrobeItemHandle>(null);
  const cardRef = useRef<CardHandle>(null);

  // Признак ошибки снимает ВЫЗЫВАЮЩИЙ («Повторить»), а не сама загрузка: синхронный setState в
  // теле эффекта — каскадный рендер и ошибка линта (тот же приём, что в `WardrobeScreen`).
  const load = useCallback(() => {
    getWardrobe()
      .then((page) => setDeck(sortSessionDeck(page.items)))
      .catch(() => {
        setDeck(null);
        setLoadError(true);
      });
    getWardrobeCategories()
      .then(setCustoms)
      .catch(() => undefined); // подпись карточки переживёт бакетом — это не повод рушить сессию
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const current = deck?.[cursor] ?? null;
  const next = deck?.[cursor + 1] ?? null;

  /** Отмена последнего решения. Возвращает ровно ту карточку, а не «шаг назад»: индекс приезжает
   *  из замыкания тоста, и устареть он не может — тост односlotный, следующее решение его
   *  заменяет вместе с обработчиком. */
  const undo = useCallback((item: WardrobeItem, d: Decision, index: number) => {
    haptics.oops();
    setCounts((c) => ({ ...c, [d]: Math.max(0, c[d] - 1) }));
    if (d === 'give') setPile((p) => p.filter((x) => x.id !== item.id));
    // Молчим на ошибке: отметку вернуть не вышло, но карточка на экране — человек решит заново.
    else void reviewWardrobeItem(item.id, 'reset').catch(() => undefined);
    setCursor(index);
  }, []);

  const decide = useCallback(
    (item: WardrobeItem, d: Decision, index: number) => {
      // Грамматика lib/haptics: «оставляю» — ambient arrive, «отдаю» — решение с телом,
      // «потом» — ничего (это не решение, а отсрочка). `moment` не трогаем.
      if (d === 'keep') haptics.arrive();
      else if (d === 'give') haptics.commit();
      setCursor(index + 1);
      setCounts((c) => ({ ...c, [d]: c[d] + 1 }));
      if (d === 'give') {
        setPile((p) => [...p, item]);
        setPileHinted(true);
      } else {
        void reviewWardrobeItem(item.id, d).catch((e: unknown) => {
          // Отметка не легла — говорим об этом прямо: молча вещь вернулась бы в колоду завтра,
          // и человек решил бы, что разбор не работает.
          showToast(
            e instanceof ApiClientError ? e.message : 'Отметка не сохранилась — проверь связь.',
          );
        });
      }
      showToast(UNDO_TEXT[d], {
        variant: 'action',
        durationMs: UNDO_TOAST_MS,
        onPress: () => undo(item, d, index),
      });
    },
    [showToast, undo],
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

  const close = useCallback(() => nav.goBack(), [nav]);

  /** Черновики по одной: первая вещь стопки открывается сразу, остальные едут очередью. `replace`,
   *  а не `push`: возвращаться в разобранную колоду не к чему, и «назад» из формы обязан вести в
   *  гардероб, а не в пустую сессию. */
  const fillAndGive = useCallback(() => {
    const [first, ...rest] = pile;
    if (first == null) return;
    haptics.commit();
    nav.replace('WardrobeGive', {
      wardrobeItemId: first.id,
      queue: rest.map((i) => i.id),
    });
  }, [nav, pile]);

  const summary = useMemo(() => sortSummaryLines(counts), [counts]);
  const decided = counts.keep + counts.give + counts.later;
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
              ? 'Влево отдаю даром · вправо оставляю · вниз потом'
              : `${cursor + 1} из ${deck.length}`}
          </Text>
          <View style={styles.deck}>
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

          {/* Одна строка на сессию — про то, что «отдаю» ничего не отправляет. Держим место
              всегда (высота строки), иначе её появление дёргало бы кнопки вверх-вниз. */}
          <Text style={[styles.pileHint, pileHinted ? null : styles.pileHintHidden]}>
            Складываем в стопку. Отправим, когда заполнишь карточку.
          </Text>

          <View style={[styles.controls, { paddingBottom: Math.max(insets.bottom, space.md) }]}>
            <Pressable
              onPress={() => cardRef.current?.fling('give')}
              style={({ pressed }) => [styles.btnGive, pressed ? styles.btnPressed : null]}
              accessibilityRole="button"
              accessibilityLabel="Отдаю даром"
            >
              <Ionicons name="add" size={20} color={color.white} />
              <Text style={styles.btnGiveText}>Отдаю даром</Text>
            </Pressable>
            <Pressable
              onPress={() => cardRef.current?.fling('later')}
              style={({ pressed }) => [styles.btnLater, pressed ? styles.btnPressed : null]}
              accessibilityRole="button"
              accessibilityLabel="Потом"
            >
              <Text style={styles.btnLaterText}>Потом</Text>
            </Pressable>
            <Pressable
              onPress={() => cardRef.current?.fling('keep')}
              style={({ pressed }) => [styles.btnKeep, pressed ? styles.btnPressed : null]}
              accessibilityRole="button"
              accessibilityLabel="Оставляю себе"
            >
              <Text style={styles.btnKeepText}>Оставляю себе</Text>
            </Pressable>
          </View>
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
  deck: { flex: 1, marginHorizontal: space.gutter },
  cardSlot: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  // Материал «Ателье»: бумажная плита с волосяным кантом, вещь внутри — не карточка ленты с
  // фото на всю площадь. Тут смотрят на ВЕЩЬ, а не на объявление.
  card: {
    flex: 1,
    backgroundColor: color.surface,
    borderRadius: radius.xl,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    paddingHorizontal: space.md,
    paddingTop: space.md,
    paddingBottom: space.lg,
    alignItems: 'center',
    ...shadow.card,
  },
  cardPhoto: { flex: 1, alignSelf: 'stretch', marginBottom: space.md },
  cardTitle: { ...type.h3, textAlign: 'center' },
  cardSub: { fontFamily: font.regular, fontSize: 14, color: color.muted, marginTop: 2 },
  stamp: { position: 'absolute', top: 34 },
  stampLeft: { left: 22 },
  stampRight: { right: 22 },
  stampDown: { position: 'absolute', bottom: 44, alignSelf: 'center' },
  stampBox: {
    borderWidth: 3,
    borderRadius: radius.md,
    paddingVertical: 6,
    paddingHorizontal: 14,
    transform: [{ rotate: '-9deg' }],
  },
  // Слева ЗАЛИВКА: последствие тут, и вес обязан быть тут же.
  stampGive: { backgroundColor: color.give, borderColor: color.giveDeep },
  stampGiveText: { color: color.white },
  // Справа — графитовый контур без заливки. Роза запрещена: она значит «беру чужое».
  stampKeep: { borderColor: color.ink, backgroundColor: 'rgba(39,33,40,0.06)' },
  stampKeepText: { color: color.ink },
  stampLater: { borderColor: color.muted, backgroundColor: 'rgba(107,94,100,0.08)' },
  stampLaterText: { color: color.muted },
  stampText: { fontFamily: font.display, letterSpacing: -0.4, fontSize: 18 },
  pileHint: {
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 18,
    color: color.muted,
    textAlign: 'center',
    paddingHorizontal: space.gutter,
    paddingTop: space.sm,
  },
  pileHintHidden: { opacity: 0 },
  controls: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 10,
    paddingHorizontal: space.gutter,
    paddingTop: space.md,
  },
  btnGive: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    flex: 1.2,
    minHeight: 52,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    backgroundColor: color.give,
  },
  btnGiveText: { fontFamily: font.semibold, fontSize: 15, color: color.white },
  // «Потом» — ghost и мельче: это не третий равновесный выбор, а отсрочка.
  btnLater: {
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 52,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
  },
  btnLaterText: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  btnKeep: {
    alignItems: 'center',
    justifyContent: 'center',
    flex: 1.2,
    minHeight: 52,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    borderWidth: 1.5,
    borderColor: color.ink,
  },
  btnKeepText: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  btnPressed: { opacity: 0.7 },
});
