/* eslint-disable react-hooks/immutability -- Reanimated shared values (tx/ty) are mutated inside
   worklets by design; the React-Compiler immutability rule can't model the UI-thread mutation. */
import { Ionicons } from '@expo/vector-icons';
import { useIsFocused } from '@react-navigation/native';
import {
  forwardRef,
  type ReactNode,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import Animated, {
  cancelAnimation,
  Easing,
  Extrapolation,
  interpolate,
  ReduceMotion,
  runOnJS,
  type SharedValue,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withSequence,
  withSpring,
  withTiming,
} from 'react-native-reanimated';

import { deckNeedsMore, deckTailView, DECK_TAIL_COPY } from '../../lib/deckTail';
import { deckEndEdge } from '../../lib/feedEvents';
import type { DeckTail } from '../../lib/deckTail';
import { CardAttention, deckDwellPaused } from '../../lib/feedSignals';
import type { CardAttentionSnapshot } from '../../lib/feedSignals';
import { haptics } from '../../lib/haptics';
import { deckControlsGap, tryOnHitWidth } from '../../lib/narrowLayout';
import { leafGestureMove } from '../delight/AutumnLeaves';
import { track } from '../../lib/telemetry';
import { canTryOnGroup } from '../../lib/tryon';
import { color, font, radius, shadow } from '../../theme';
import type { FeedItem } from '../../types/item';
import { TgNudgeCard } from '../telegram/TgNudgeCard';
import { Button } from '../ui/Button';
import { prefetchImages } from '../ui/Img';
import { Skeleton } from '../ui/Skeleton';
import { FEED_CARD_POLAROID } from '../../lib/feedCard';
import { noteSwipe, noteTouched, shouldDemo } from '../../lib/swipeDemo';
import { pointsLabel } from '../../lib/format';
import { bannerTouch } from '../../store/bannerReveal';
import { SwipeCard } from './SwipeCard';

const PREFETCH_CARDS = 3; // warm the first photo of this many upcoming cards

type Direction = 'take' | 'skip';
type Frame = { x: number; y: number; w: number; h: number };

/** Сигналы, собранные ДЕКОЙ по верхней карточке (§4.1): её время видимости с паузами §4.2,
 * счётчик пролистанных фото, факт зума и открытие второго экрана (волна C). Позицию, сессию и
 * interaction_id добирает FeedScreen. */
export type CardSignals = CardAttentionSnapshot;
type CardSignalKind = 'photo' | 'zoom' | 'info_open' | 'info_close';

interface Props {
  items: FeedItem[];
  onSwipe?: (item: FeedItem, dir: Direction, signals: CardSignals | null) => void;
  /** Fired as the deck nears its end so the screen can append the next cursor page. */
  onNeedMore?: () => void;
  /** Хвост колоды (`lib/deckTail`): что рисовать, когда карточки на руках кончились. Без пропа
   * пустая дека сразу считается концом ленты, как раньше. */
  tail?: DeckTail;
  /** «Повторить» на упавшей догрузке. */
  onRetry?: () => void;
  /** #23: turns the end-of-deck dead-end into a demand→supply bridge — jumps to «Отдать». */
  onGive?: () => void;
  /** D-46: open try-on for a card's item (top-right corner tap on fit-groups). */
  onTryOn?: (item: FeedItem) => void;
  /** Play-P0: тап по чипу владелицы (первый в нижнем ряду чипов) → её публичный профиль. */
  onOwnerPress?: (item: FeedItem) => void;
  /** D-55 PR-M1 (owner): карточка «подключи Telegram» в колоде после каждого 10-го свайпа, пока
   * бот не подключён. undefined = нудж выключен (бот подключён, статус ещё неизвестен, Android —
   * D-171). */
  onTgConnect?: () => void;
  /** §4.2: внешние паузы dwell-часов — фон приложения, лента не в фокусе, полноэкранный
   * оверлей. Паузу от собственного tg-нуджа дека добавляет сама. */
  signalsPaused?: boolean;
  /** Корешок «Хочу забрать» (components/feed/ClaimStub): рендерится в cardArea ПОСЛЕ верхней
   * карточки и над endOverlay, когда колода кончилась. Стейт — у FeedScreen;
   * элемент передаётся всегда (внутри он сам решает, рисовать ли), чтобы уход доиграл. */
  claimStub?: ReactNode;
  /** Нудж бота стал верхней карточкой / ушёл — FeedScreen не показывает корешок, пока нудж наверху. */
  onTgNudgeChange?: (up: boolean) => void;
}

const SPRING = { damping: 18, stiffness: 170, reduceMotion: ReduceMotion.System };
const FLING_MS = 230;
/**
 * Выброс карточки ведёт `dragProgress` дальше порога (1) до этой отметки: задняя карточка за время
 * полёта доезжает РОВНО до позы верхней (масштаб 1, без сдвига вниз). Иначе она останавливалась
 * на 0,99 в ожидании `onSwiped`, а став верхней, доскакивала последний процент рывком (owner
 * 26.09, Android: «выезжает до точки, замирает, дёргается до места»). Во время перетаскивания
 * прогресс по-прежнему упирается в 1 — «вдох» задней карточки не меняется.
 */
const HANDOFF = 1.25;
/** id нуджа бота в `promoted`: у вещей id положительные, -1 — «никого не передают». */
const PROMO_ID = -2;

/**
 * Поза задней карточки (#2): чуть ниже и меньше, «вдох» вверх, пока верхнюю тянут. Общая у вещи и
 * нуджа бота: стопка одна, и карточка другого типа обязана лежать в ней так же.
 *
 * Поза задаётся ПРЯМО прогрессом, без пружины (owner 26.09, три видео по кадрам): пружина,
 * перезапускаемая на каждом кадре, не успевала за выбросом, и её недоделанный хвост при передаче
 * досчитывался скачком — «рывок» верхнего угла. Сдвиг и масштаб идут в одном темпе на всём пути до
 * HANDOFF: если сдвиг кончался на пороге, а масштаб доползал на выбросе, подъём шёл «быстро →
 * почти стоит → доползает» (замер записи симулятора 26.09: 131→126 за 50 мс, 126→123 за 300 мс).
 */
function backPose(p: number) {
  'worklet';
  return [
    { translateY: interpolate(p, [0, 1, HANDOFF], [8, 2, 0], Extrapolation.CLAMP) },
    { scale: interpolate(p, [0, 1, HANDOFF], [0.96, 0.99, 1], Extrapolation.CLAMP) },
  ];
}
/** Выброс с места отпускания: сразу в движении, замедление к позе верхней одним участком (по
 *  умолчанию у withTiming inOut — старт с нуля скорости, после отпускания пальца это заминка). */
const FLING_EASING = Easing.out(Easing.quad);
// Демонстрация свайпа (owner 2026-09-14, полароид). Кругов ✕/♥ на кромке больше нет, и зрячему
// человеку без них нечем понять, что карточку решают жестом. Карточка показывает жест сама:
// уезжает влево до штампа «МИМО», держит его, возвращается, потом так же вправо до «ХОЧУ» — и
// повторяет с паузой. Когда показывать и когда перестать навсегда — решает `lib/swipeDemo`:
// первое касание гасит до перезапуска, лайк И дизлайк — насовсем (кэш приложения).
// Первый заход с задержкой после подсказок фото и ручки, чтобы движения не наслаивались.
const DEMO_DELAY_MS = 1700;
const DEMO_REPEAT_MS = 7000;
const DEMO_OUT_MS = 460;
const DEMO_HOLD_MS = 900;
const DEMO_GAP_MS = 260;
const TRYON_HIT_H = 62; // top strip height of the try-on tap-zone (D-46)
/** Горизонтальные поля колоды — из `styles.deck`. Нужны, чтобы посчитать ширину карточки. */
const DECK_PAD_H = 12;
// Play-P0: слоп вокруг чипа владелицы — сам чип 28pt, добираем тап-таргет до ~44pt по вертикали.
const OWNER_SLOP_X = 6;
const OWNER_SLOP_Y = 9;
// Слоп вокруг инфо-блока. Блок и так крупный (вся нижняя полоса), 6 px нужны только чтобы тап по
// самому его краю не проваливался в листание фото.
const INFO_SLOP = 6;

interface CardHandle {
  fling: (dir: Direction) => void;
}

/** Хит-тест точки по фрейму со слопом — для ворклета тапа. Пустой фрейм (ещё не измерен) не бьёт. */
function inFrame(f: Frame, x: number, y: number, slopX: number, slopY: number): boolean {
  'worklet';
  return (
    f.w > 0 &&
    x >= f.x - slopX &&
    x <= f.x + f.w + slopX &&
    y >= f.y - slopY &&
    y <= f.y + f.h + slopY
  );
}

/**
 * One card. Rendered for BOTH the active (top, swipable) and the next (behind, peeking) slot —
 * keyed by `item.id` in the parent, so when a card moves from behind to active React reuses the
 * SAME instance: no remount, no <Image> reload, no flicker. Reanimated + gesture-handler drive
 * the drag on the UI thread; the parent advances the cursor on `onSwiped`.
 *
 * B-13: photo navigation is a TAP (left half = prev, right half = next), composed with the pan
 * via Gesture.Race — tap ≠ swipe, so it never competes with the «беру/мимо» decision drag.
 */
const Card = forwardRef<
  CardHandle,
  {
    item: FeedItem;
    active: boolean;
    onSwiped: (d: Direction) => void;
    /** Shared 0→1 drag intensity of the ACTIVE card — the back card reads it to breathe (#2). */
    dragProgress: SharedValue<number>;
    /** id карточки, которую прямо сейчас передают наверх: она держит позу верхней (HANDOFF),
     *  что бы ни было с `dragProgress`, пока не станет верхней сама. */
    promoted: SharedValue<number>;
    /** Set when this card is re-entering after an undo: it mounts off-screen and springs in (#3). */
    returning?: Direction | null;
    /** D-46: open try-on for this item (tap the card's top-right corner). Fit-groups only. */
    onTryOn?: (item: FeedItem) => void;
    /** Play-P0: открыть публичный профиль владелицы (тап по её чипу в нижнем ряду). */
    onOwnerPress?: (item: FeedItem) => void;
    /** §4.1 + волна C: сигналы вовлечения верхней карточки (пролистнула фото, зумила,
     * открыла или закрыла второй экран). */
    onSignal?: (kind: CardSignalKind) => void;
  }
>(function Card(
  { item, active, onSwiped, dragProgress, promoted, returning, onTryOn, onOwnerPress, onSignal },
  ref,
) {
  const { width } = useWindowDimensions();
  const itemId = item.id;
  // M-04: тап-зона примерки была константой 148 dp. На карточке 336 dp (окно 360) это верхняя
  // правая треть, на карточке 170 dp (леттербокс) — почти вся верхняя полоса, и пролистывание
  // фото в ней переставало работать. Потолок в половину карточки на живых телефонах не
  // срабатывает: 320 dp окна → карточка 296 → те же 148.
  const tryOnHitW = tryOnHitWidth(width - DECK_PAD_H * 2);
  const offX = width * 1.4; // how far off-screen a committed card flies
  const threshold = width * 0.25;
  // #3: an undone card mounts at the edge it flew to, then springs home — no teleport.
  const tx = useSharedValue(returning ? (returning === 'take' ? offX : -offX) : 0);
  const ty = useSharedValue(0);
  const cardW = useSharedValue(width);
  const crossed = useSharedValue(false); // #1 detent hysteresis: are we currently past the line?
  const [photoIndex, setPhotoIndex] = useState(0);
  const photoCount = item.photos.length;

  const stepPhoto = useCallback(
    (delta: number) => {
      setPhotoIndex((i) => Math.min(Math.max(i + delta, 0), Math.max(photoCount - 1, 0)));
    },
    [photoCount],
  );
  // Сигнал photo_views (§4.1): считаем РЕАЛЬНЫЕ смены кадра, не тапы (упор в край индекс не
  // меняет — эффект не срабатывает). Эффектом, а не внутри stepPhoto: колбэк из setState-
  // апдейтера — побочный эффект в чистой функции, а чтение ref в самом stepPhoto утаскивает
  // ref в render-созданный жест (react-hooks/refs).
  const prevPhotoIndex = useRef(0);
  useEffect(() => {
    if (photoIndex === prevPhotoIndex.current) return;
    prevPhotoIndex.current = photoIndex;
    onSignal?.('photo');
  }, [photoIndex, onSignal]);
  const onZoom = useCallback(() => onSignal?.('zoom'), [onSignal]);

  // #1: the detent «ЩЁЛК» — a light notch the moment the drag enters the commit zone. The
  // heavier «беру vs мимо» weight lands on release (onSwiped), not here.
  const detent = useCallback(() => haptics.tick(), []);

  // D-46: try-on offered only on fit-relevant groups; the tap lands in the card's top-right
  // corner (handled in the tap gesture below) and opens the sheet over the deck.
  const canTryOn = canTryOnGroup(item.group_key);
  const openTryOn = useCallback(() => onTryOn?.(item), [onTryOn, item]);
  // Play-P0: чип владелицы — первый в нижнем ряду чипов; его позиция плавает по контенту
  // (дефекты/заметка сдвигают ряд), поэтому фрейм приходит из SwipeCard через onLayout.
  const hasOwner = item.owner_id != null && !!item.owner_name && !!onOwnerPress;
  const openOwner = useCallback(() => onOwnerPress?.(item), [onOwnerPress, item]);
  const ownerFrame = useSharedValue<Frame>({ x: 0, y: 0, w: 0, h: 0 });
  const onOwnerFrame = useCallback(
    (f: Frame) => {
      ownerFrame.value = f;
    },
    [ownerFrame],
  );

  // Второй экран карточки (владелец 2026-09-11, итоговая механика вместо «дверей»): тап по
  // инфо-полосе — содержимое карточки уезжает влево, справа въезжает вся информация без фото.
  // Свайп на обоих экранах работает как обычно — это тот же pan на том же слоте. Стейт здесь:
  // тап по зонам ловит жест деки по их фреймам, а зеркало в shared value читает ворклет тапа.
  const [infoOpen, setInfoOpen] = useState(false);
  const infoOpenSV = useSharedValue(false);
  useEffect(() => {
    infoOpenSV.value = infoOpen;
  }, [infoOpen, infoOpenSV]);
  // Волна C, `info_opened`: деке уходит только факт открытия и закрытия, часы и порог живут в
  // её записи (`CardAttention`). Эффектом после коммита: слайд не ждёт ничего, запись идёт в ref.
  const prevInfoOpen = useRef(false);
  useEffect(() => {
    if (infoOpen === prevInfoOpen.current) return;
    prevInfoOpen.current = infoOpen;
    onSignal?.(infoOpen ? 'info_open' : 'info_close');
  }, [infoOpen, onSignal]);
  const backPillFrame = useSharedValue<Frame>({ x: 0, y: 0, w: 0, h: 0 });
  const onBackPillFrame = useCallback(
    (f: Frame) => {
      backPillFrame.value = f;
    },
    [backPillFrame],
  );
  const ownerRowFrame = useSharedValue<Frame>({ x: 0, y: 0, w: 0, h: 0 });
  const onOwnerRowFrame = useCallback(
    (f: Frame) => {
      ownerRowFrame.value = f;
    },
    [ownerRowFrame],
  );
  const openInfo = useCallback(() => {
    haptics.tick();
    setInfoOpen(true);
  }, []);
  const closeInfo = useCallback(() => {
    haptics.tick();
    setInfoOpen(false);
  }, []);

  // Действия для VoiceOver/TalkBack (полароид, owner 2026-09-14). Без кругов ✕/♥ решение
  // принимается только жестом, а жест скринридеру не назвать: у кнопок были подписи, у свайпа
  // нет. Карточка становится одним элементом с ротором действий — «Беру», «Мимо», «Подробнее»
  // (на втором экране — «Фото»), плюс «Примерить» и «Профиль хозяйки», когда они есть. Зрячий
  // пользователь этого не видит и не трогает: жесты и тап-зоны те же.
  const a11yActions = useMemo(
    () => [
      { name: 'take', label: 'Хочу' },
      { name: 'skip', label: 'Мимо' },
      { name: 'info', label: infoOpen ? 'Фото' : 'Подробнее' },
      ...(canTryOn ? [{ name: 'tryon', label: 'Примерить' }] : []),
      ...(hasOwner ? [{ name: 'owner', label: 'Профиль хозяйки' }] : []),
    ],
    [infoOpen, canTryOn, hasOwner],
  );
  const a11yLabel = `${item.title}, ${pointsLabel(item.price_points)}${
    hasOwner ? `, отдаёт ${item.owner_name}` : ''
  }`;

  // Тема подписи считается по blurhash'у ТЕКУЩЕГО кадра и меняется вместе с ним, без анимации
  // (фото само меняется резко). Декод — тридцать строк арифметики на смену кадра, но держать его
  // в мемо всё равно правильнее: рендер карточки идёт и от драга соседа.
  //

  // Фрейм инфо-блока (в координатах карточки) — тап-зона второго экрана: вся полоса, не пилюля.
  const infoFrame = useSharedValue<Frame>({ x: 0, y: 0, w: 0, h: 0 });
  const onInfoLayout = useCallback(
    (f: Frame) => {
      infoFrame.value = f;
    },
    [infoFrame],
  );

  // Button path (✕/✓): set from JS, commit when the fling finishes.
  const fling = useCallback(
    (dir: Direction) => {
      dragProgress.value = withTiming(HANDOFF, {
        duration: FLING_MS,
        easing: FLING_EASING,
        reduceMotion: ReduceMotion.System,
      });
      tx.value = withTiming(
        dir === 'take' ? offX : -offX,
        { duration: FLING_MS, reduceMotion: ReduceMotion.System },
        (finished) => {
          if (finished) runOnJS(onSwiped)(dir);
        },
      );
    },
    [tx, offX, onSwiped, dragProgress],
  );
  useImperativeHandle(ref, () => ({ fling }), [fling]);

  // #3: replay the fly-in for a card handed back by undo — it was initialised off-screen above.
  const didEnter = useRef(false);
  useEffect(() => {
    if (didEnter.current || !returning) return;
    didEnter.current = true;
    tx.value = withSpring(0, SPRING);
  }, [returning, tx]);

  // Демо свайпа — см. константы наверху. Под reduced motion не показывается: движение здесь и
  // есть сообщение, статичной замены у него нет. Таймеры настоящие и снимаются вместе с
  // карточкой: ушла раньше срока — следующая начнёт свой отсчёт заново.
  const reduceMotion = useReducedMotion();
  // Только пока лента на экране: сцены табов держатся смонтированными, и без этого демо крутило
  // бы карточку под невидимой лентой, отъедая главный поток у перехода между табами
  // (трасса Time Profiler 2026-09-14).
  const screenFocused = useIsFocused();
  useEffect(() => {
    if (!FEED_CARD_POLAROID || !active || !screenFocused || returning || reduceMotion || !shouldDemo())
      return;
    let timer: ReturnType<typeof setTimeout>;
    const cycle = () => {
      if (!shouldDemo()) return;
      const easing = Easing.out(Easing.cubic);
      // До ПОЛНОГО штампа, а не до половины: цель демо — показать слово, а не намекнуть на него.
      // Порог коммита при этом не срабатывает: детент и коммит живут в пане, не в `tx`.
      tx.value = withSequence(
        withTiming(-threshold, { duration: DEMO_OUT_MS, easing }),
        withDelay(DEMO_HOLD_MS, withSpring(0, SPRING)),
        withDelay(DEMO_GAP_MS, withTiming(threshold, { duration: DEMO_OUT_MS, easing })),
        withDelay(DEMO_HOLD_MS, withSpring(0, SPRING)),
      );
      timer = setTimeout(cycle, DEMO_REPEAT_MS);
    };
    timer = setTimeout(cycle, DEMO_DELAY_MS);
    return () => clearTimeout(timer);
  }, [active, screenFocused, returning, reduceMotion, threshold, tx]);

  // Шаг «кисточки» считается В ворклете: runOnJS-мостик дёргается только раз на ~26px
  // пути пальца, а не каждый кадр (иначе 60-120 вызовов/с на JS-поток во время свайпа).
  const brushLastX = useSharedValue(0);
  const brushLastY = useSharedValue(0);

  const pan = Gesture.Pan()
    .enabled(active)
    // Пинч-зум фото (PinchZoom в SwipeCard): второй палец должен доставаться пинчу,
    // а не превращаться в двухпальцевый свайп карточки.
    .maxPointers(1)
    .onBegin((e) => {
      crossed.value = false;
      brushLastX.value = e.absoluteX;
      brushLastY.value = e.absoluteY;
      // Первое касание гасит демо свайпа до перезапуска и снимает его бегущую анимацию — иначе
      // карточка, пойманная на полпути, доигрывала бы демо поверх пальца.
      runOnJS(noteTouched)();
      cancelAnimation(tx);
      tx.value = withSpring(0, SPRING);
      // D-172: плашки над лентой не въезжают под пальцем — колода сдвинулась бы посреди жеста.
      runOnJS(bannerTouch)(true);
    })
    .onUpdate((e) => {
      tx.value = e.translationX;
      ty.value = e.translationY;
      // Сезонная «кисточка» (owner 2026-08-27): захваченный декой пан обрывает сырые
      // touch-события к корню App — след листьев на главном жесте приложения кормится отсюда.
      const bdx = e.absoluteX - brushLastX.value;
      const bdy = e.absoluteY - brushLastY.value;
      if (bdx * bdx + bdy * bdy >= 26 * 26) {
        brushLastX.value = e.absoluteX;
        brushLastY.value = e.absoluteY;
        runOnJS(leafGestureMove)(e.absoluteX, e.absoluteY);
      }
      // #2: feed the drag intensity to the deck so the card behind breathes up toward «its turn».
      dragProgress.value = Math.min(Math.abs(e.translationX) / threshold, 1);
      // #1: one detent the instant the drag crosses into the commit zone; hysteresis re-arms it
      // only once you pull well back inside, so hovering on the line never machine-guns.
      const past = Math.abs(e.translationX) > threshold;
      if (past && !crossed.value) {
        crossed.value = true;
        runOnJS(detent)();
      } else if (!past && crossed.value && Math.abs(e.translationX) < threshold * 0.72) {
        crossed.value = false;
      }
    })
    .onEnd((e) => {
      const past = Math.abs(e.translationX) > threshold || Math.abs(e.velocityX) > 800;
      if (past) {
        const dir: Direction = e.translationX > 0 ? 'take' : 'skip';
        dragProgress.value = withTiming(HANDOFF, {
          duration: FLING_MS,
          easing: FLING_EASING,
          reduceMotion: ReduceMotion.System,
        });
        tx.value = withTiming(
          dir === 'take' ? offX : -offX,
          { duration: FLING_MS, reduceMotion: ReduceMotion.System },
          (finished) => {
            if (finished) runOnJS(onSwiped)(dir);
          },
        );
      } else {
        crossed.value = false;
        dragProgress.value = withSpring(0, SPRING);
        tx.value = withSpring(0, SPRING);
        ty.value = withSpring(0, SPRING);
      }
    })
    .onFinalize(() => {
      runOnJS(bannerTouch)(false);
    });

  // Tap-nav: left half → previous photo, right half → next (no wrap). D-46: the top-right corner
  // is a THIRD zone (checked first) that opens try-on — one tap handler, no second recognizer, so
  // it never fights the pan or the photo-nav (per the ux gate). Race(pan, tap): a drag activates
  // pan, a stationary tap activates tap — they never both win.
  const tap = Gesture.Tap()
    .enabled(active)
    .maxDuration(250)
    .onEnd((e, success) => {
      if (!success) return;
      // Второй экран карточки: зоны — пилюля «‹ Фото» и ряд хозяйки. Фото не листаются: их
      // тап-зоны уехали вместе с первым экраном.
      if (infoOpenSV.value) {
        if (inFrame(backPillFrame.value, e.x, e.y, OWNER_SLOP_X, OWNER_SLOP_Y)) {
          runOnJS(closeInfo)();
        } else if (hasOwner && inFrame(ownerRowFrame.value, e.x, e.y, 0, OWNER_SLOP_Y)) {
          runOnJS(openOwner)();
        }
        return;
      }
      if (canTryOn && e.y < TRYON_HIT_H && e.x > cardW.value - tryOnHitW) {
        runOnJS(openTryOn)();
        return;
      }
      // Play-P0: чип владелицы (первый в ряду чипов) → публичный профиль. Хит-тест по фрейму,
      // измеренному в SwipeCard, + слоп до ~44pt. Проверяется ДО фото-нав, чтобы не листать фото.
      if (hasOwner && inFrame(ownerFrame.value, e.x, e.y, OWNER_SLOP_X, OWNER_SLOP_Y)) {
        runOnJS(openOwner)();
        return;
      }
      // Весь инфо-блок — ручка второго экрана. Стоит ПОСЛЕ owner-чипа (он внутри полосы и ведёт
      // в профиль) и ДО фото-нав: тап по нижней трети карточки открывает второй экран, а листание
      // остаётся тапом по фото выше полосы (сознательный регресс, ux-гейт дверей §2).
      if (inFrame(infoFrame.value, e.x, e.y, INFO_SLOP, INFO_SLOP)) {
        runOnJS(openInfo)();
        return;
      }
      if (photoCount > 1) runOnJS(stepPhoto)(e.x < cardW.value / 2 ? -1 : 1);
    });

  const cardStyle = useAnimatedStyle(() => {
    // Back card (#2): rests slightly lower & smaller, then breathes UP as the top card is dragged
    // toward commit — the physical «манок» that pulls you into the next decision. Плавность даёт
    // сам `dragProgress`: за пальцем во время перетаскивания, пружиной при отмене, по времени при
    // выбросе — до HANDOFF, где задняя стоит ровно в позе верхней, и смена ветки стиля ничего не
    // двигает. Почему без пружины — у `backPose`.
    if (!active) {
      // Передаваемая наверх карточка стоит в позе верхней, пока смена не дошла до экрана:
      // `dragProgress` к этому моменту уже обнулён для НОВОЙ задней (см. onSwiped).
      const p = promoted.value === itemId ? HANDOFF : dragProgress.value;
      return { transform: backPose(p) };
    }
    return {
      transform: [
        { translateX: tx.value },
        { translateY: ty.value },
        { rotate: `${interpolate(tx.value, [-width, 0, width], [-10, 0, 10])}deg` },
        // Без пружины: к моменту передачи задняя уже в масштабе 1 (HANDOFF).
        { scale: 1 },
      ],
    };
  }, [active, width, itemId]);
  const takeOpacity = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [0, threshold], [0, 1], 'clamp') : 0,
  }));
  const skipOpacity = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [-threshold, 0], [1, 0], 'clamp') : 0,
  }));

  return (
    <GestureDetector gesture={Gesture.Race(pan, tap)}>
      <Animated.View
        style={[styles.cardSlot, cardStyle]}
        pointerEvents={active ? 'auto' : 'none'}
        onLayout={(e) => {
          cardW.value = e.nativeEvent.layout.width;
        }}
        accessible={FEED_CARD_POLAROID && active}
        accessibilityLabel={FEED_CARD_POLAROID && active ? a11yLabel : undefined}
        accessibilityActions={FEED_CARD_POLAROID && active ? a11yActions : undefined}
        onAccessibilityAction={(e) => {
          switch (e.nativeEvent.actionName) {
            case 'take':
              fling('take');
              return;
            case 'skip':
              fling('skip');
              return;
            case 'info':
              (infoOpen ? closeInfo : openInfo)();
              return;
            case 'tryon':
              openTryOn();
              return;
            case 'owner':
              openOwner();
              return;
            default:
              return;
          }
        }}
      >
        <SwipeCard
          item={item}
          photoIndex={photoIndex}
          active={active}
          onOwnerFrame={onOwnerFrame}
          onInfoLayout={onInfoLayout}
          onZoom={onZoom}
          infoOpen={infoOpen}
          onBackPillFrame={onBackPillFrame}
          onOwnerRowFrame={onOwnerRowFrame}
        />
        <Animated.View
          style={[styles.overlay, styles.overlayLeft, takeOpacity]}
          pointerEvents="none"
        >
          <View style={[styles.badge, styles.take]}>
            <Text style={[styles.badgeText, styles.takeText]}>ХОЧУ</Text>
          </View>
        </Animated.View>
        <Animated.View
          style={[styles.overlay, styles.overlayRight, skipOpacity]}
          pointerEvents="none"
        >
          <View style={[styles.badge, styles.skip]}>
            <Text style={[styles.badgeText, styles.skipText]}>МИМО</Text>
          </View>
        </Animated.View>
      </Animated.View>
    </GestureDetector>
  );
});

/**
 * Нудж «подключи Telegram» как ЗАПИСЬ колоды (owner 2026-10-01: «нужно сделать карточку
 * напоминалку про бота именно карточкой», TECHDEBT T-11).
 *
 * Раньше нудж ложился поверх колоды оверлеем со своим паном: появлялся рывком, сзади не лежал,
 * карточку позади не двигал — «как будто не лежит в колоде и ломает общую анимацию». Теперь он
 * живёт в стопке по законам вещи: пока наверху десятая вещь, он уже лежит за ней и дышит от
 * `dragProgress`; свайп вещи поднимает его той же передачей (`promoted`/HANDOFF); наверху его
 * таскают тем же паном с теми же константами, и за ним дышит следующая вещь.
 *
 * ОТЛИЧИЯ ОТ ВЕЩИ — только смысловые:
 * · любое направление значит «позже», и при драге в обе стороны проступает один нейтральный штамп
 *   «ПОЗЖЕ» (стиль «МИМО»). Без него правый жест, который на вещи значит «хочу», читался бы как
 *   «подключить»; а подключение — согласие на трансграничку (D-73) и даётся только тапом по кнопке;
 * · после «Подключить» карточка уходит БЕЗ штампа: «позже» на улетающей карточке спорило бы с
 *   только что сделанным тапом;
 * · ни `/swipes`, ни dwell, ни курсора пагинации, ни демо-жеста: это не вещь;
 * · хаптика только `tick` (детент и выброс): `commit` — вес «беру».
 */
const PromoCard = forwardRef<
  CardHandle,
  {
    active: boolean;
    onSwiped: (d: Direction) => void;
    dragProgress: SharedValue<number>;
    promoted: SharedValue<number>;
    onConnect: () => void;
  }
>(function PromoCard({ active, onSwiped, dragProgress, promoted, onConnect }, ref) {
  const { width } = useWindowDimensions();
  const offX = width * 1.4;
  const threshold = width * 0.25;
  const tx = useSharedValue(0);
  const ty = useSharedValue(0);
  const crossed = useSharedValue(false);
  const stamp = useSharedValue(1);
  const detent = useCallback(() => haptics.tick(), []);

  const fling = useCallback(
    (dir: Direction) => {
      dragProgress.value = withTiming(HANDOFF, {
        duration: FLING_MS,
        easing: FLING_EASING,
        reduceMotion: ReduceMotion.System,
      });
      tx.value = withTiming(
        dir === 'take' ? offX : -offX,
        { duration: FLING_MS, reduceMotion: ReduceMotion.System },
        (finished) => {
          if (finished) runOnJS(onSwiped)(dir);
        },
      );
    },
    [tx, offX, onSwiped, dragProgress],
  );
  useImperativeHandle(ref, () => ({ fling }), [fling]);

  const connect = useCallback(() => {
    stamp.value = 0;
    fling('skip');
    onConnect();
  }, [stamp, fling, onConnect]);

  const pan = Gesture.Pan()
    .enabled(active)
    .maxPointers(1)
    .onBegin(() => {
      crossed.value = false;
      stamp.value = 1;
      runOnJS(bannerTouch)(true);
    })
    .onUpdate((e) => {
      tx.value = e.translationX;
      ty.value = e.translationY;
      dragProgress.value = Math.min(Math.abs(e.translationX) / threshold, 1);
      const past = Math.abs(e.translationX) > threshold;
      if (past && !crossed.value) {
        crossed.value = true;
        runOnJS(detent)();
      } else if (!past && crossed.value && Math.abs(e.translationX) < threshold * 0.72) {
        crossed.value = false;
      }
    })
    .onEnd((e) => {
      const past = Math.abs(e.translationX) > threshold || Math.abs(e.velocityX) > 800;
      if (past) {
        const dir: Direction = e.translationX > 0 ? 'take' : 'skip';
        dragProgress.value = withTiming(HANDOFF, {
          duration: FLING_MS,
          easing: FLING_EASING,
          reduceMotion: ReduceMotion.System,
        });
        tx.value = withTiming(
          dir === 'take' ? offX : -offX,
          { duration: FLING_MS, reduceMotion: ReduceMotion.System },
          (finished) => {
            if (finished) runOnJS(onSwiped)(dir);
          },
        );
      } else {
        crossed.value = false;
        dragProgress.value = withSpring(0, SPRING);
        tx.value = withSpring(0, SPRING);
        ty.value = withSpring(0, SPRING);
      }
    })
    .onFinalize(() => {
      runOnJS(bannerTouch)(false);
    });

  const cardStyle = useAnimatedStyle(() => {
    if (!active) {
      const p = promoted.value === PROMO_ID ? HANDOFF : dragProgress.value;
      return { transform: backPose(p) };
    }
    return {
      transform: [
        { translateX: tx.value },
        { translateY: ty.value },
        { rotate: `${interpolate(tx.value, [-width, 0, width], [-10, 0, 10])}deg` },
        { scale: 1 },
      ],
    };
  }, [active, width]);
  // Штамп проступает с той стороны, откуда тянут, как у вещи: вправо — слева, влево — справа.
  const laterFromRight = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [0, threshold], [0, 1], 'clamp') * stamp.value : 0,
  }));
  const laterFromLeft = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [-threshold, 0], [1, 0], 'clamp') * stamp.value : 0,
  }));
  const laterBadge = (
    <View style={[styles.badge, styles.skip]}>
      <Text style={[styles.badgeText, styles.skipText]}>ПОЗЖЕ</Text>
    </View>
  );

  return (
    <GestureDetector gesture={pan}>
      <Animated.View
        style={[styles.cardSlot, cardStyle]}
        // Сзади кнопка «Подключить» не нажимается и не читается скринридером: карточку не видно.
        pointerEvents={active ? 'auto' : 'none'}
        accessibilityElementsHidden={!active}
        importantForAccessibility={active ? 'auto' : 'no-hide-descendants'}
        accessible={active}
        accessibilityLabel={active ? 'Telegram: дарим две примерки за подключение' : undefined}
        accessibilityActions={
          active
            ? [
                { name: 'connect', label: 'Подключить' },
                { name: 'later', label: 'Позже' },
              ]
            : undefined
        }
        onAccessibilityAction={(e) => {
          if (e.nativeEvent.actionName === 'connect') connect();
          else if (e.nativeEvent.actionName === 'later') fling('skip');
        }}
      >
        <TgNudgeCard onConnect={connect} />
        <Animated.View style={[styles.overlay, styles.overlayLeft, laterFromRight]} pointerEvents="none">
          {laterBadge}
        </Animated.View>
        <Animated.View style={[styles.overlay, styles.overlayRight, laterFromLeft]} pointerEvents="none">
          {laterBadge}
        </Animated.View>
      </Animated.View>
    </GestureDetector>
  );
});

/** Tinder-style deck: active card on top, next card statically behind (same component, id-keyed). */
export function SwipeDeck({
  items,
  onSwipe,
  onNeedMore,
  tail,
  onRetry,
  onGive,
  onTryOn,
  onOwnerPress,
  onTgConnect,
  signalsPaused,
  claimStub,
  onTgNudgeChange,
}: Props) {
  const [cursor, setCursor] = useState(0);
  const [returning, setReturning] = useState<Direction | null>(null); // #3: a card mid-undo-return
  const dragProgress = useSharedValue(0); // #2: active card's 0→1 drag, drives the back card's breath
  // Карточка, которую передают наверх (см. `Card.promoted`), — до конца смены в позе верхней.
  const promoted = useSharedValue(-1);
  const activeRef = useRef<CardHandle>(null);
  // D-55 PR-M1: счёт свайпов сессии деки; после каждого 10-го наверх поднимается нудж бота.
  const swipeCount = useRef(0);
  // Нудж — запись колоды (T-11): он стоит ПЕРЕД вещью `items[promoAt]`. Курсор ленты он не
  // двигает: пока он наверху, `current` — вещь, лежащая за ним.
  const [promoAt, setPromoAt] = useState<number | null>(null);
  const current = items[cursor];
  const next = items[cursor + 1];
  const promoOn = onTgConnect != null && promoAt != null;
  // Нудж никогда не последний в колоде: за ним обязана лежать вещь (ux-гейт 2026-10-01).
  const promoTop = promoOn && promoAt === cursor && current != null;
  const promoBehind = promoOn && promoAt === cursor + 1 && current != null && next != null;
  // M-04: «мимо» (62) и «беру» (68) с зазором 96 занимают 226 dp. В леттербокс-окне (~194 dp)
  // обе кнопки наполовину уезжали за края экрана — не косметика, а отказ главного действия
  // ленты. Зазор остаётся прежним на всём, что шире 242 dp, то есть на любом живом телефоне.
  const { width: winW } = useWindowDimensions();
  const controlsGap = deckControlsGap(winW);

  // §4.1–4.2: сигналы верхней карточки. Часы стартуют, когда карточка становится топовой, и
  // копят время только без пауз: внешних (проп `signalsPaused` — фон/фокус/полноэкранные хосты)
  // и собственной — tg-нудж наверху колоды, вещь под ним не видно.
  const cardSignals = useRef<CardAttention | null>(null);
  // Корешок «Хочу забрать» часы НЕ останавливает (I1): фото следующей карточки под ним видно, и
  // решение по ней человек принимает, глядя на него. Почему — в `deckDwellPaused`.
  const dwellPaused = deckDwellPaused({ external: signalsPaused ?? false, tgNudge: promoTop });
  useEffect(() => onTgNudgeChange?.(promoTop), [promoTop, onTgNudgeChange]);
  const currentId = current?.id;
  useEffect(() => {
    if (currentId != null && cardSignals.current?.id !== currentId) {
      // Новая топовая карточка — свежая запись (часы рождаются сразу в правильном состоянии
      // паузы: смена карточки под оверлеем не должна начать счёт).
      cardSignals.current = new CardAttention(currentId, dwellPaused);
    } else {
      cardSignals.current?.setPaused(dwellPaused);
    }
  }, [currentId, dwellPaused]);
  const onCardSignal = useCallback((kind: CardSignalKind) => {
    const rec = cardSignals.current;
    if (!rec) return;
    if (kind === 'photo') rec.notePhoto();
    else if (kind === 'zoom') rec.noteZoom();
    else rec.setInfoOpen(kind === 'info_open');
  }, []);

  // Pull the next page as the deck nears its end (cursor-paginated, D-18). Порог — три карточки
  // (`deckNeedsMore`, план ленты Ф2); пустую деку в ожидании страницы рисует хвост `tail`.
  useEffect(() => {
    if (onNeedMore && deckNeedsMore(items.length, cursor)) onNeedMore();
  }, [cursor, items.length, onNeedMore]);

  // D-60: «досмотрела деку до конца» — сигнал тонкого предложения. Один раз на опустошение
  // (защёлка взводится, когда карточки снова появились), не на каждый ре-рендер пустого состояния.
  // Только настоящий конец (UX-гейт волны C): пустая дека в ожидании страницы или с упавшей
  // догрузкой — это не «каталог кончился», и смешивать их в одном событии нельзя.
  // Аналитика v2: рядом `client:deck_end` с именем ленты — общий ряд конца колоды для всех трёх
  // лент (Shop и Kids шлёт `ShopSwipeDeck`). Эта дека — только Даром, отсюда `feed: 'free'`.
  // `deck_exhausted` остаётся: на нём стоят прежние ряды отчётов.
  const tailView = deckTailView(tail);
  const exhaustedTracked = useRef(false);
  useEffect(() => {
    const edge = deckEndEdge(exhaustedTracked.current, {
      hasCard: current != null,
      atEnd: items.length > 0 && tailView === 'end',
    });
    exhaustedTracked.current = edge.sent;
    if (edge.send) {
      track('client:deck_exhausted');
      track('client:deck_end', { feed: 'free' });
    }
  }, [current, items.length, tailView]);

  // B-14: image prefetch — Tinder-style instant loads (Image.prefetch warms the RN cache, no deps).
  // Within-card: ALL photos of the current + next card → tapping through photos is instant.
  // Look-ahead: the FIRST photo of the next few cards → a forward swipe never waits on the network.
  useEffect(() => {
    const warm = new Set<string>();
    for (const it of [items[cursor], items[cursor + 1]]) {
      it?.photos.forEach((u) => warm.add(u));
    }
    for (let i = cursor + 1; i <= cursor + PREFETCH_CARDS && i < items.length; i++) {
      const first = items[i]?.photos[0];
      if (first) warm.add(first);
    }
    prefetchImages([...warm]);
  }, [cursor, items]);

  const onSwiped = useCallback(
    (dir: Direction) => {
      const item = items[cursor];
      if (item) {
        // #1 directional release weight: «беру» lands with body (you just froze points), «мимо» is
        // a frictionless dismiss — so the frequent skip never fatigues but every take feels chosen.
        if (dir === 'take') haptics.commit();
        else haptics.tick();
        // Демо жеста: лайк И дизлайк — механика понята, подсказка больше не нужна (кэш).
        noteSwipe(dir);
        // §4.1: собранные декой сигналы карточки едут вместе с решением. Запись сверяется по
        // itemId (гонка ремоунта/сброса не должна приклеить чужие часы), промах → null-довесок.
        const rec = cardSignals.current;
        const signals = rec && rec.id === item.id ? rec.snapshot() : null;
        onSwipe?.(item, dir, signals); // take = «в избранное» (D-18); skip = «мимо». Fire-and-forget.
      }
      setReturning(null); // a fresh decision cancels any pending undo-entrance
      // Нудж лежал за этой вещью — теперь он поднимается наверх. Если за ним не оказалось вещи
      // (страница ещё не пришла), он выпадает: последним в колоде он не бывает.
      const promoNext = promoOn && promoAt === cursor + 1;
      const promoUp = promoNext && items[cursor + 1] != null;
      // Передача (owner 26.09, два регресса подряд): следующая карточка закрепляется в позе
      // верхней, и только ПОТОМ прогресс обнуляется — сразу, до рендера. Новая задняя
      // монтируется уже в позе «сзади» (не видна из-под верхней), а передаваемая не откатывается
      // назад на кадры, пока React не сделал её верхней.
      promoted.value = promoUp ? PROMO_ID : (items[cursor + 1]?.id ?? -1);
      dragProgress.value = 0;
      setCursor((c) => c + 1);
      if (promoNext && !promoUp) setPromoAt(null);
      // D-55 PR-M1 (owner): нудж бота после каждого 10-го свайпа (с 2026-08-21; было каждые 5).
      // После 9-го он ложится ЗА десятую вещь, чтобы подняться наверх её же свайпом (T-11).
      if (onTgConnect) {
        swipeCount.current += 1;
        if (swipeCount.current % 10 === 9 && items[cursor + 2] != null) setPromoAt(cursor + 2);
      } else if (promoAt != null) {
        setPromoAt(null);
      }
    },
    [items, cursor, onSwipe, onTgConnect, dragProgress, promoted, promoOn, promoAt],
  );
  // Нудж убран (свайп, кнопка, «Подключить»): наверх поднимается вещь, лежавшая за ним, той же
  // передачей, что и при свайпе вещи.
  const onPromoSwiped = useCallback(() => {
    haptics.tick();
    promoted.value = items[cursor]?.id ?? -1;
    dragProgress.value = 0;
    setPromoAt(null);
  }, [items, cursor, dragProgress, promoted]);
  const promoCard = (active: boolean) =>
    onTgConnect ? (
      <PromoCard
        key="tg-promo"
        ref={active ? activeRef : undefined}
        active={active}
        onSwiped={onPromoSwiped}
        dragProgress={dragProgress}
        promoted={promoted}
        onConnect={onTgConnect}
      />
    ) : null;

  if (!current) {
    return (
      <View style={styles.root}>
        <View style={[styles.deck, FEED_CARD_POLAROID && styles.deckPolaroid]}>
          {/* Тот же cardArea, что у колоды: корешок обязан показываться и над концом ленты —
              правый свайп по последней карточке ради него и досматривают до конца. */}
          <View style={styles.cardArea}>
            {tailView === 'loading' ? (
              // Следующая страница в пути: силуэт карточки на её же месте, тот же скелетон, что у
              // первой загрузки ленты. Конец ленты тут был бы неправдой (UX-гейт волны C).
              <View
                style={styles.tailLoading}
                accessible
                accessibilityRole="progressbar"
                accessibilityLabel={DECK_TAIL_COPY.loadingA11y}
              >
                <Skeleton width="100%" height="100%" rounded={radius.xl} />
              </View>
            ) : tailView === 'failed' ? (
              <View style={styles.endOverlay}>
                <Text style={styles.endTitle}>{DECK_TAIL_COPY.failedTitle}</Text>
                <Text style={styles.endBody}>{DECK_TAIL_COPY.failedBody}</Text>
                {onRetry ? (
                  <Button label={DECK_TAIL_COPY.retry} onPress={onRetry} style={styles.endCta} />
                ) : null}
              </View>
            ) : (
              <View style={styles.endOverlay}>
                {/* Без «рядом» и длинного тире: под запретом в строках приложения с 09-02. */}
                <Text style={styles.endTitle}>Ты пересмотрела всё</Text>
                <Text style={styles.endBody}>
                  Новое появляется каждый день. А пока, может, дома есть вещь, которая ищет новую
                  хозяйку?
                </Text>
                {onGive ? (
                  <Button label="Отдать вещь" variant="give" onPress={onGive} style={styles.endCta} />
                ) : null}
              </View>
            )}
            {claimStub}
          </View>
        </View>
      </View>
    );
  }

  return (
    <View style={styles.root}>
      <View style={[styles.deck, FEED_CARD_POLAROID && styles.deckPolaroid]}>
        <View style={styles.cardArea}>
          {/* The back card is rendered first. When the cursor advances it keeps its key and becomes
              the top → same instance, no remount, no flicker. Нудж бота — такая же запись: сзади
              он лежит вместо следующей вещи, наверху — над текущей (T-11). */}
          {promoBehind ? (
            promoCard(false)
          ) : promoTop ? (
            <Card
              key={current.id}
              item={current}
              active={false}
              onSwiped={onSwiped}
              dragProgress={dragProgress}
              promoted={promoted}
            />
          ) : next ? (
            <Card
              key={next.id}
              item={next}
              active={false}
              onSwiped={onSwiped}
              dragProgress={dragProgress}
              promoted={promoted}
            />
          ) : null}
          {promoTop ? (
            promoCard(true)
          ) : (
            <Card
              key={current.id}
              ref={activeRef}
              item={current}
              active
              onSwiped={onSwiped}
              dragProgress={dragProgress}
              promoted={promoted}
              returning={returning}
              onTryOn={onTryOn}
              onOwnerPress={onOwnerPress}
              onSignal={onCardSignal}
            />
          )}
          {/* Корешок — после верхней карточки, до контролов (они рисуются поверх, как и над
              карточкой). Под нуджем бота не показываем: вещь под ним не видно. */}
          {!promoTop ? claimStub : null}
        </View>
      </View>

      {/* Средней кнопки «Вернуть» больше нет (owner 2026-08-14): по центру под карточкой теперь
          сидит диск «Отдать», выглядывающий из бара, и undo сталкивался с ним лоб в лоб. Механика
          undo-возврата карточки (returning/`fling` назад) в Card сохранена — жест может вернуться
          другой поверхностью. */}
      {/* Кнопки НЕ прячутся, когда наверху нудж бота (owner 2026-08-21: «иначе моргающие кнопки
          ещё хуже») — они действуют на ту карточку, которая реально наверху. Нудж сам и есть
          верхняя карточка: ✕ уводит его влево, ♥ вправо, и на вылете виден штамп «ПОЗЖЕ» — обе
          значат «позже», подключение только кнопкой на самой карточке (D-73). Скринридеру обе
          так и называются (impeccable 2026-10-01). */}
      {/* «Полароид» (lib/feedCard.ts): кругов на кромке нет — решение принимается свайпом, а
          под карточкой теперь белая полоса, и кнопкам на ней негде стоять. Undo-жест и
          `fling` в Card сохранены: контролы могут вернуться другой поверхностью. */}
      {FEED_CARD_POLAROID ? null : (
      <View style={[styles.controls, { gap: controlsGap }]}>
        <Pressable
          onPress={() => {
            bannerTouch(false); // D-172: выброс кнопкой — тоже активность, плашка подождёт
            activeRef.current?.fling('skip');
          }}
          style={({ pressed }) => [styles.action, styles.skipBtn, pressed && styles.pressed]}
          accessibilityRole="button"
          accessibilityLabel={promoTop ? 'Позже' : 'Пропустить'}
        >
          <Ionicons name="close" size={28} color={color.ink} />
        </Pressable>
        <Pressable
          onPress={() => {
            bannerTouch(false);
            activeRef.current?.fling('take');
          }}
          style={({ pressed }) => [styles.action, styles.takeBtn, pressed && styles.pressed]}
          accessibilityRole="button"
          accessibilityLabel={promoTop ? 'Позже' : 'Беру'}
        >
          {/* Owner-override: white heart (gate suggested bookmark, but heart matches the
              «Избранное» tab — take = в избранное). White, like the original ✓ glyph. */}
          <Ionicons name="heart" size={30} color={color.white} />
        </Pressable>
      </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingTop: 4, paddingBottom: 8 },
  // paddingBottom leaves a strip below the card so the controls can STRADDLE its bottom edge
  // (Tinder: buttons half-on the card, half hanging below) instead of sitting fully over the photo.
  deck: { flex: 1, paddingHorizontal: DECK_PAD_H, paddingBottom: 38 },
  // Полароид: кругов на кромке нет, и диск «Отдать» на ленте больше не выглядывает из бара
  // (TabNavigator под тем же флагом) — карточке остаётся только воздух до бара. Сорок было
  // коридором под диск, и без него полоса читалась пустой (owner 2026-09-14: «пространство
  // между нав-баром и карточкой осиротело»).
  deckPolaroid: { paddingBottom: 12 },
  cardArea: { flex: 1 },
  cardSlot: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  overlay: { position: 'absolute', top: 30 },
  overlayLeft: { left: 30 },
  overlayRight: { right: 30 },
  badge: {
    borderWidth: 4,
    borderRadius: radius.md,
    paddingVertical: 7,
    paddingHorizontal: 16,
    transform: [{ rotate: '-11deg' }],
  },
  take: { borderColor: color.accent, backgroundColor: 'rgba(210,113,142,0.16)' },
  skip: { borderColor: color.ink, backgroundColor: 'rgba(39,33,40,0.12)' },
  badgeText: { fontFamily: font.display, letterSpacing: -0.5, fontSize: 26 },
  takeText: { color: color.accentDeep },
  skipText: { color: color.ink },
  // Straddle the card's bottom edge (Tinder): centred on the card border via the deck's
  // paddingBottom (38) ≈ half the ~68px button, so buttons are half-on the card, half below.
  controls: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 12,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    // 96 = прежние 22 + убранная кнопка undo 52 + 22: «мимо» и «беру» стоят там же, где стояли
    // при трёх кнопках, а центр остаётся свободным коридором под диск «Отдать», выглядывающий из
    // бара (owner 2026-08-14: «кнопки сердца с крестиком надо развести, чтобы плюс не мешал»).
    // Значение перебивается `deckControlsGap(width)` на месте использования — на живом телефоне
    // оно отдаёт ровно эти 96, ужимается только в окне уже 242 dp (M-04).
    gap: 96,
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
  skipBtn: { backgroundColor: color.surface, borderWidth: 1.5, borderColor: color.line },
  takeBtn: { width: 68, height: 68, borderRadius: 34, backgroundColor: color.accent },
  pressed: { transform: [{ scale: 0.92 }] },
  // Скелетон догрузки занимает ровно слот карточки: пришедшая страница встаёт без прыжка.
  tailLoading: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  endOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    padding: 32,
    gap: 8,
  },
  endTitle: { fontSize: 22, fontFamily: font.display, letterSpacing: -0.5, color: color.ink },
  endBody: {
    fontSize: 15,
    fontFamily: font.regular,
    color: color.muted,
    textAlign: 'center',
    lineHeight: 22,
    maxWidth: 280,
  },
  endCta: { marginTop: 24, alignSelf: 'stretch', maxWidth: 320 },
});
