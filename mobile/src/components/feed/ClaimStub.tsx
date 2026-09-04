/* eslint-disable react-hooks/immutability -- Reanimated shared values мутируются по дизайну
   (UI-поток); правило React Compiler их не моделирует, как и в SwipeDeck. */
import { Ionicons } from '@expo/vector-icons';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AccessibilityInfo,
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import type { LayoutChangeEvent } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

import {
  CLAIM_COPY,
  CLAIM_MS,
  claimA11yShown,
  claimActionsFit,
  claimExitMs,
  claimFreeTail,
  claimInsufficientLine,
  claimLifetimeMs,
  claimTitle,
  pointsWord,
} from '../../lib/claimStub';
import type { ClaimDismissReason, ClaimLive, ClaimState } from '../../lib/claimStub';
import { windowFit } from '../../lib/narrowLayout';
import { photoRecyclingKey } from '../../lib/photoPager';
import { color, dur, easeOut, font, radius, shadow } from '../../theme';
import { Img } from '../ui/Img';

/**
 * «Корешок» (спека: docs/architecture/claim-prompt-spec.md, D-133). Карточка улетела вправо и оставила после себя
 * бумажный талон с её же фото: наклонён на −1.5°, живёт несколько секунд внизу колоды, по тапу
 * «Хочу забрать» выпрямляется (решение «легло ровно») и становится «Заявка отправлена ·
 * Отменить». Заявка в два шага вместо четырёх, не выходя из скан-режима.
 *
 * Где живёт: внутри `cardArea` деки, сиблингом после активной карточки (как TgNudgeCard),
 * `left/right 10`, `bottom 42` — выше инфо-блока карточки (46) и вне зоны контролов ✕/♥ (они
 * перекрывают карточку на ~34 pt снизу). БЕЗ zIndex: контролы ниже по дереву и рисуются поверх,
 * а с корешком не пересекаются. Тапы не долетают до пана карточки — корешок вне её
 * GestureDetector.
 *
 * Чем НЕ является: не плашка (верхний слот, ровная, с кантом) и не церемония (модалка, drench,
 * Lottie, `moment`). Три различителя — наклон, миниатюра вещи, розовая CTA.
 *
 * Вид один — полный. Компактную полосу владелец снял (2026-09-03): 52 pt не закрывают
 * инфо-блок следующей карточки и режут либо её название, либо чипы.
 *
 * Ряд действий — по замеру (`ActionRow`, правило в `claimActionsFit`): главная кнопка ширину не
 * уступает никогда (на окне 360 dp и при системном шрифте ×1.3 она резалась в «Хочу забр…»,
 * owner 2026-09-03). Второе действие ярлык тоже не уступает: «Оставить в избранном» всегда
 * целиком (owner 2026-09-03: «Оставить» не отвечает, где вещь). Уступает раскладка — не влезли
 * рядом, значит второе действие едет второй строкой под кнопкой во всю ширину корешка. Корешок
 * от этого выше на ~48 pt и растёт вверх (он прибит `bottom`), так что зазор до ✕/♥ не трогает.
 *
 * Крестик «Скрыть» в правом верхнем углу (owner 2026-09-03, «если захотят закрывать») — во всех
 * состояниях, кроме запроса в полёте. На предложении равен «Оставить в избранном»; после
 * отправки только прячет корешок, заявку не отзывает. Геометрия — см. `CloseButton`.
 *
 * Стейт — снаружи (`lib/claimStub` редьюсер в FeedScreen). Здесь только: отставание
 * отрисованного состояния на время анимаций входа/кроссфейда/ухода, таймер жизни с паузами,
 * a11y-озвучка и разметка состояний §4.
 */
interface Props {
  state: ClaimState;
  /** Пауза таймера: фон, лента не в фокусе, полноэкранный хост (тот же `signalsPaused`). */
  paused: boolean;
  onClaim: () => void;
  /** «Оставить в избранном» / «Позже». */
  onKeep: () => void;
  /** Крестик в углу: спрятать. На предложении родитель считает это как `onKeep`; после
   * отправки заявка остаётся (отменить её можно из «Сделок»). */
  onClose: () => void;
  onCancel: () => void;
  onRetry: () => void;
  /** 4.3 «Отдать вещь →». */
  onGive: () => void;
  /** 4.8 «В профиль». */
  onProfile: () => void;
  /** Таймер жизни вышел — родитель гасит состояние. */
  onExpire: () => void;
  /** Анимация ухода закончилась (родитель поднимает пуш-праймер, когда корешка уже нет). */
  onHidden: (reason: ClaimDismissReason | null) => void;
}

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
/** Трансформы: под reduced motion прыгают в конечное значение (статичный наклон остаётся). */
const T_ENTER = { duration: CLAIM_MS.enter, easing: EASING, reduceMotion: ReduceMotion.System };
const T_STRAIGHTEN = {
  duration: CLAIM_MS.straighten,
  easing: EASING,
  reduceMotion: ReduceMotion.System,
};
/** Кроссфейд содержимого — opacity, он разрешён и под reduced motion (в отличие от
 * трансформов), поэтому `Never`: иначе замена вещи схлопывалась бы в скачок. Половина 180. */
const T_FADE = {
  duration: CLAIM_MS.crossfade / 2,
  easing: EASING,
  reduceMotion: ReduceMotion.Never,
};
/** Наклон в покое (предложение) и после решения (выпрямился). Вход стартует с −4°. */
const TILT_REST = -1.5;
const TILT_ENTER = -4;
const INSET = 10;
const INSET_NARROW = 6;
/** Отступ от низа cardArea. План звал 54 (= инфо-блок карточки 46 + 8), но так из-под корешка
 * на 8–12 pt выглядывали чипы карточки под ним, а наклон поднимал правый угол ещё на 4.5 pt —
 * читалось как глюк, а не как «бумага легла на карточку». 42: нижний наклонённый край ложится
 * ровно на линию инфо-блока (46 − 4.5 ≈ 42), до ✕/♥ (перекрывают карточку на 28/34) остаётся
 * ≥ 9 pt. */
const BOTTOM = 42;
/** Миниатюра 56, выступает за верх корешка на 10 pt (paddingTop 12 + 10). */
const THUMB = 56;
const THUMB_OVERHANG = 10;
const PAD_TOP = 12;
const PAD_H = 14;
/** Ряд действий: зазор и паддинги кнопок — их знает замер (естественная ширина = ярлык + 2×). */
const ACTIONS_GAP = 12;
const CTA_PAD_H = 16;
const TEXT_ACTION_PAD_H = 8;
/** Зазор между строками, когда второе действие переехало под кнопку. Не 12: у текстового
 * действия своя высота 44 вокруг ярлыка в 18, то есть сверху уже есть ~13 pt воздуха, и полный
 * зазор развалил бы пару на два несвязанных блока. 4 + 13 читается как одна группа. */
const ACTIONS_ROW_GAP = 4;
/** Крестик: глиф 18, тап-зона 44 (hitSlop добивает), отступ 10/10 от угла. hitSlop в RN не
 * выходит за рамки родителя, поэтому зона живёт в отдельной абсолютной полосе прямо под
 * бумагой, а не внутри строки контента. */
const CLOSE_ICON = 18;
const CLOSE_TARGET = 44;
const CLOSE_INSET = 10;

function restTilt(s: ClaimLive): number {
  switch (s.phase) {
    // Решение состоялось (или откатилось после состоявшегося) — корешок лежит ровно.
    case 'sending':
    case 'sent':
    case 'already_sent':
    case 'cancelling':
    case 'cancelled':
    case 'accepted':
      return 0;
    default:
      return TILT_REST;
  }
}

/** Что считать «тем же содержимым» для кроссфейда: вещь + группа состояний. Тап → спиннер
 * меняется мгновенно (обратная связь < 50 мс), остальное перетекает. */
function contentKey(s: ClaimLive): string {
  const group =
    s.phase === 'sending' ? 'offer' : s.phase === 'cancelling' ? 'sent' : s.phase;
  return `${s.item.id}:${group}:${s.insufficient == null ? 'ok' : 'short'}`;
}

function announcement(s: ClaimLive): string {
  switch (s.phase) {
    case 'offer':
      return s.insufficient
        ? `Сохранила «${s.item.title}». ${claimInsufficientLine(s.insufficient)}.`
        : claimA11yShown(s.item, s.free);
    case 'sending':
      return CLAIM_COPY.sending_a11y;
    case 'sent':
      return `${CLAIM_COPY.sent_title}. ${CLAIM_COPY.sent_sub}.`;
    case 'already_sent':
      return `${CLAIM_COPY.already_sent_title}. ${CLAIM_COPY.sent_sub}.`;
    case 'cancelling':
      return CLAIM_COPY.sent_action;
    case 'cancelled':
      return `${CLAIM_COPY.cancelled_title}. ${s.refavorited ? CLAIM_COPY.cancelled_sub : CLAIM_COPY.cancelled_sub_feed}.`;
    case 'accepted':
      return `${CLAIM_COPY.accepted_title}. ${s.message ?? CLAIM_COPY.accepted_fallback}`;
    case 'taken':
      return `${CLAIM_COPY.taken_title}. ${CLAIM_COPY.taken_sub}`;
    case 'owner_gone':
      return `${CLAIM_COPY.owner_gone_title}. ${s.message ?? CLAIM_COPY.owner_gone_fallback}`;
    case 'insufficient':
      return s.insufficient
        ? `${claimInsufficientLine(s.insufficient)}.`
        : `${CLAIM_COPY.error_title}.`;
    case 'name_required':
      return `${CLAIM_COPY.name_title}. ${CLAIM_COPY.name_sub}`;
    case 'error':
      return `${CLAIM_COPY.error_title}. ${s.message ?? CLAIM_COPY.error_sub}`;
  }
}

export function ClaimStub({
  state,
  paused,
  onClaim,
  onKeep,
  onClose,
  onCancel,
  onRetry,
  onGive,
  onProfile,
  onExpire,
  onHidden,
}: Props) {
  const { width } = useWindowDimensions();
  const fit = windowFit(width);
  const reduce = useReducedMotion();

  // Отрисованное состояние отстаёт от `state` на время анимаций: уход играет по уже снятому
  // состоянию, замена вещи — кроссфейдом на месте. `shownRef` — то же для эффектов без
  // лишних зависимостей.
  const [shown, setShown] = useState<ClaimLive | null>(null);
  const shownRef = useRef<ClaimLive | null>(null);
  const pendingRef = useRef<ClaimLive | null>(null);
  const exitingRef = useRef(false);
  const exitReasonRef = useRef<ClaimDismissReason | null>(null);
  // Колбэки — через ref: таймер и анимации не должны перезапускаться от новой стрелки в пропе.
  const cb = useRef({ onExpire, onHidden });
  useEffect(() => {
    cb.current = { onExpire, onHidden };
  }, [onExpire, onHidden]);

  const tx = useSharedValue(0);
  const ty = useSharedValue(0);
  const tilt = useSharedValue(TILT_ENTER);
  const alpha = useSharedValue(0);
  const content = useSharedValue(1);
  const check = useSharedValue(0);

  const commit = useCallback((next: ClaimLive | null) => {
    shownRef.current = next;
    setShown(next);
  }, []);
  const swapPending = useCallback(() => {
    if (pendingRef.current) commit(pendingRef.current);
    content.value = withTiming(1, T_FADE);
  }, [commit, content]);
  const finishExit = useCallback(() => {
    exitingRef.current = false;
    commit(null);
    cb.current.onHidden(exitReasonRef.current);
  }, [commit]);

  useEffect(() => {
    const prev = shownRef.current;
    if (state.phase === 'idle') {
      if (!prev || exitingRef.current) return;
      exitingRef.current = true;
      exitReasonRef.current = state.reason;
      // Уход: opacity → 0, translateY +12. По свайпу короче, чтобы не спорить с полётом.
      const ms = claimExitMs(state.reason);
      ty.value = withTiming(12, { duration: ms, easing: EASING, reduceMotion: ReduceMotion.System });
      alpha.value = withTiming(
        0,
        { duration: ms, easing: EASING, reduceMotion: ReduceMotion.Never },
        (finished) => {
          if (finished) runOnJS(finishExit)();
        },
      );
      return;
    }
    if (!prev || exitingRef.current) {
      // Вход (или повторный вход поверх недоигранного ухода): справа, откуда улетела карточка,
      // с оседанием наклона −4° → −1.5°. Reduced motion: кроссфейд 180, наклон статичный.
      exitingRef.current = false;
      pendingRef.current = state;
      commit(state);
      content.value = 1;
      check.value = state.phase === 'sent' || state.phase === 'already_sent' ? 1 : 0;
      tx.value = 40;
      ty.value = 0;
      tilt.value = TILT_ENTER;
      tx.value = withTiming(0, T_ENTER);
      tilt.value = withTiming(restTilt(state), T_ENTER);
      alpha.value = withTiming(1, {
        duration: reduce ? dur.d1 : dur.d2,
        easing: EASING,
        reduceMotion: ReduceMotion.Never,
      });
      return;
    }
    // Живое → живое.
    pendingRef.current = state;
    const busy = state.phase === 'sending' || state.phase === 'cancelling';
    if (busy || contentKey(prev) === contentKey(state)) {
      commit(state);
    } else {
      // Кроссфейд содержимого на месте, без повторного въезда (замена вещи, смена CTA-ряда).
      content.value = withTiming(0, T_FADE, (finished) => {
        if (finished) runOnJS(swapPending)();
      });
    }
    tilt.value = withTiming(restTilt(state), T_STRAIGHTEN);
    // Галочка на миниатюре: scale 0.6 → 1 вместе с выпрямлением.
    const withCheck = state.phase === 'sent' || state.phase === 'already_sent';
    const hadCheck = prev.phase === 'sent' || prev.phase === 'already_sent';
    if (withCheck && !hadCheck) {
      check.value = 0.6;
      check.value = withTiming(1, T_STRAIGHTEN);
    } else if (!withCheck && state.phase !== 'cancelling') {
      check.value = 0;
    }
  }, [state, reduce, commit, swapPending, finishExit, tx, ty, tilt, alpha, content, check]);

  // ── Таймер жизни: пауза, пока палец на корешке, запрос в полёте, приложение в фоне ──────────
  const [pressed, setPressed] = useState(false);
  const [screenReader, setScreenReader] = useState(false);
  useEffect(() => {
    let alive = true;
    void AccessibilityInfo.isScreenReaderEnabled().then((v) => {
      if (alive) setScreenReader(v);
    });
    const sub = AccessibilityInfo.addEventListener('screenReaderChanged', setScreenReader);
    return () => {
      alive = false;
      sub.remove();
    };
  }, []);
  const remaining = useRef<number | null>(null);
  const timerKey = shown ? `${contentKey(shown)}:${shown.phase}:${shown.first}` : null;
  useEffect(() => {
    // Новое состояние — новый отсчёт (таймер перезапускается при замене вещи, §5).
    remaining.current =
      shownRef.current && timerKey != null
        ? claimLifetimeMs(shownRef.current, screenReader)
        : null;
  }, [timerKey, screenReader]);
  // Во время ухода таймер может дотикать — onExpire уйдёт в уже пустое состояние и станет no-op
  // (редьюсер), так что отдельно гасить его на exit не нужно.
  const running = timerKey != null && !paused && !pressed;
  useEffect(() => {
    if (!running || remaining.current == null) return;
    const startedAt = Date.now();
    const timer = setTimeout(() => {
      remaining.current = null;
      cb.current.onExpire();
    }, remaining.current);
    return () => {
      clearTimeout(timer);
      if (remaining.current != null) {
        remaining.current = Math.max(remaining.current - (Date.now() - startedAt), 0);
      }
    };
  }, [running, timerKey, screenReader]);

  // ── A11y: озвучка появления и смены состояния ───────────────────────────────────────────────
  const announced = useRef<string | null>(null);
  useEffect(() => {
    if (!shown) {
      announced.current = null;
      return;
    }
    const key = `${shown.item.id}:${shown.phase}`;
    if (announced.current === key) return;
    announced.current = key;
    AccessibilityInfo.announceForAccessibility(announcement(shown));
  }, [shown]);

  const rootAnim = useAnimatedStyle(() => ({
    opacity: alpha.value,
    transform: [
      { translateX: tx.value },
      { translateY: ty.value },
      { rotate: `${tilt.value}deg` },
    ],
  }));
  const contentAnim = useAnimatedStyle(() => ({ opacity: content.value }));
  const checkAnim = useAnimatedStyle(() => ({
    opacity: check.value > 0 ? 1 : 0,
    transform: [{ scale: check.value }],
  }));

  if (!shown) return null;
  const s = shown;
  const inset = fit.narrow ? INSET_NARROW : INSET;
  const busy = s.phase === 'sending' || s.phase === 'cancelling';

  return (
    <Animated.View
      style={[styles.root, { left: inset, right: inset }, rootAnim]}
      accessibilityLiveRegion="polite"
    >
      <Pressable
        // Без onPress: обёртка нужна ради pressIn/pressOut — палец на бумаге держит таймер.
        onPressIn={() => setPressed(true)}
        onPressOut={() => setPressed(false)}
        accessible={false}
        style={styles.paper}
      >
        <Animated.View style={contentAnim}>
          <Body
            s={s}
            busy={busy}
            checkAnim={checkAnim}
            onClaim={onClaim}
            onKeep={onKeep}
            onCancel={onCancel}
            onRetry={onRetry}
            onGive={onGive}
            onProfile={onProfile}
          />
        </Animated.View>
        {/* Вне кроссфейда содержимого: крестик — константа корешка, при замене вещи стоит. */}
        <CloseButton disabled={busy} onPress={onClose} />
      </Pressable>
    </Animated.View>
  );
}

// ── Содержимое ────────────────────────────────────────────────────────────────────────────────

interface BodyProps {
  s: ClaimLive;
  busy: boolean;
  onClaim: () => void;
  onKeep: () => void;
  onCancel: () => void;
  onRetry: () => void;
  onGive: () => void;
  onProfile: () => void;
}

function Body({ checkAnim, ...p }: BodyProps & { checkAnim: ReturnType<typeof useAnimatedStyle> }) {
  const { s } = p;
  const short = s.insufficient;
  const offerLike = s.phase === 'offer' || s.phase === 'sending' || s.phase === 'insufficient';
  const dim = s.phase === 'taken' || s.phase === 'owner_gone' || s.phase === 'accepted';
  const showCheck = s.phase === 'sent' || s.phase === 'already_sent' || s.phase === 'cancelling';

  let lines: React.ReactNode;
  if (offerLike) {
    lines = (
      <>
        <Text style={styles.lead} maxFontSizeMultiplier={1.4}>
          {CLAIM_COPY.lead}
        </Text>
        <Text style={styles.title} numberOfLines={1} maxFontSizeMultiplier={1.3}>
          {claimTitle(s.item)}
        </Text>
        {short ? (
          // Две строки, не многоточие: при двузначных числах «· 18 в заявках» иначе отрезалось бы,
          // а это ровно объяснение, почему свободно меньше, чем на карте баланса.
          <Text style={styles.shortLine} numberOfLines={2} maxFontSizeMultiplier={1.3}>
            {claimInsufficientLine(short)}
          </Text>
        ) : (
          <Text style={styles.priceLine} numberOfLines={1} maxFontSizeMultiplier={1.3}>
            <Text style={styles.priceNumber}>{s.item.price}</Text>
            <Text style={styles.priceWord}> {pointsWord(s.item.price)}</Text>
            <Text style={styles.priceTail}>{claimFreeTail(s.free)}</Text>
          </Text>
        )}
      </>
    );
  } else {
    const [title, sub] = titleAndSub(s);
    lines = (
      <>
        <Text style={styles.title} numberOfLines={1} maxFontSizeMultiplier={1.3}>
          {title}
        </Text>
        <Text style={styles.sub} numberOfLines={2} maxFontSizeMultiplier={1.4}>
          {sub}
        </Text>
      </>
    );
  }

  return (
    <>
      <View style={styles.row}>
        <View style={[styles.thumbWrap, dim && styles.thumbDim]}>
          <Img
            uri={s.item.photo}
            style={styles.thumb}
            recyclingKey={photoRecyclingKey(s.item.id)}
            blurhash={s.item.blurhash}
          />
          {showCheck ? (
            <Animated.View style={[styles.check, checkAnim]} pointerEvents="none">
              <Ionicons name="checkmark" size={12} color={color.white} />
            </Animated.View>
          ) : null}
        </View>
        <View style={styles.texts}>{lines}</View>
      </View>
      {s.phase === 'offer' && s.first && !short ? (
        // Две фразы — две строки: в одну не влезает, а естественный перенос оставлял сироту
        // «часов.» на второй.
        <Text style={styles.firstLine} maxFontSizeMultiplier={1.4}>
          {CLAIM_COPY.first_line.replace('. ', '.\n')}
        </Text>
      ) : null}
      <Actions {...p} />
    </>
  );
}

function titleAndSub(s: ClaimLive): [string, string] {
  switch (s.phase) {
    case 'sent':
    case 'cancelling':
      return [CLAIM_COPY.sent_title, CLAIM_COPY.sent_sub];
    case 'already_sent':
      return [CLAIM_COPY.already_sent_title, CLAIM_COPY.sent_sub];
    case 'cancelled':
      return [
        CLAIM_COPY.cancelled_title,
        s.refavorited ? CLAIM_COPY.cancelled_sub : CLAIM_COPY.cancelled_sub_feed,
      ];
    case 'accepted':
      return [CLAIM_COPY.accepted_title, s.message ?? CLAIM_COPY.accepted_fallback];
    case 'taken':
      return [CLAIM_COPY.taken_title, CLAIM_COPY.taken_sub];
    case 'owner_gone':
      return [CLAIM_COPY.owner_gone_title, s.message ?? CLAIM_COPY.owner_gone_fallback];
    case 'name_required':
      return [CLAIM_COPY.name_title, CLAIM_COPY.name_sub];
    case 'error':
      return [CLAIM_COPY.error_title, s.message ?? CLAIM_COPY.error_sub];
    default:
      return [claimTitle(s.item), ''];
  }
}

/**
 * Ряд действий по состоянию. Пары «CTA + второе действие» идут через `ActionRow` (замер);
 * «Отменить» после отправки — одно действие справа, мерить нечего.
 */
function Actions({ s, busy, onClaim, onKeep, onCancel, onRetry, onGive, onProfile }: BodyProps) {
  switch (s.phase) {
    case 'offer':
    case 'sending':
    case 'insufficient': {
      const short = s.insufficient != null;
      return (
        <ActionRow
          cta={{
            label: CLAIM_COPY.cta,
            onPress: onClaim,
            disabled: short,
            loading: s.phase === 'sending',
          }}
          secondary={
            short
              ? { label: CLAIM_COPY.insufficient_link, onPress: onGive, tone: 'give' }
              : { label: CLAIM_COPY.secondary, onPress: onKeep, disabled: busy }
          }
        />
      );
    }
    case 'sent':
    case 'cancelling':
      return (
        <View style={[styles.actions, styles.actionsEnd]}>
          <TextAction
            label={CLAIM_COPY.sent_action}
            onPress={onCancel}
            tone="rose"
            loading={s.phase === 'cancelling'}
          />
        </View>
      );
    case 'name_required':
      return (
        <ActionRow
          cta={{ label: CLAIM_COPY.name_cta, onPress: onProfile }}
          secondary={{ label: CLAIM_COPY.name_secondary, onPress: onKeep }}
        />
      );
    case 'error':
      return (
        <ActionRow
          cta={{ label: CLAIM_COPY.error_cta, onPress: onRetry }}
          secondary={{ label: CLAIM_COPY.secondary, onPress: onKeep }}
        />
      );
    default:
      // already_sent / cancelled / accepted / taken / owner_gone: сообщение без действий,
      // корешок гаснет сам (крестик остаётся).
      return null;
  }
}

interface CtaSpec {
  label: string;
  onPress: () => void;
  disabled?: boolean;
  loading?: boolean;
}

interface SecondarySpec {
  label: string;
  onPress: () => void;
  tone?: 'muted' | 'give';
  disabled?: boolean;
}

/**
 * «CTA + второе действие»: либо оба в ряд, либо кнопка во всю ширину и второе действие второй
 * строкой под ней. Кнопка не сжимается и ярлык не режет (`flexShrink: 0`, `numberOfLines={1}`),
 * второе действие ярлык не сокращает — уступает только раскладка.
 *
 * Решение — по живому замеру (`claimActionsFit`), а не по ширине окна: ряд отдаёт свою ширину
 * через `onLayout`, оба ярлыка — тоже (`numberOfLines={1}` и без сжатия, поэтому замеренная
 * ширина текста и есть его естественная ширина, уже с системным масштабом шрифта внутри).
 * Таблица ширин здесь врала бы дважды: и про шрифт, и про окно (леттербокс M-04).
 *
 * Почему первый кадр не мигает. Замер приходит вторым проходом лэйаута, и на первом раскладка
 * выбрана без него, поэтому важно, чтобы первый проход не мог оказаться уродливым:
 *   1. ряд размечен `flexWrap` + `flexGrow` у кнопки — Yoga делает ту же арифметику нативно, в
 *      том же проходе: не влезло, второе действие само уходит на вторую строку, а кнопка,
 *      оставшись на первой одна, растягивается на всю ширину. То есть ГЕОМЕТРИЯ первого кадра
 *      уже правильная, замер уточняет только косметику (растянуть второе действие на всю ширину
 *      и центрировать ярлык, зажать межстрочный зазор);
 *   2. этот кадр и так не виден: ряд монтируется либо на входе корешка (`alpha` 0 → 1), либо в
 *      кроссфейде содержимого (`content` 0 → 1) — обе анимации начинаются с нуля. Смена ярлыков
 *      без кроссфейда бывает только в паре offer↔sending, где ярлыки те же и мерить нечего.
 * Оценка по `useWindowDimensions` + `PixelRatio.getFontScale()` дала бы то же самое, но ценой
 * таблицы «ярлык → ширина в pt», которая молча устаревает с первой же правкой копии.
 */
function ActionRow({ cta, secondary }: { cta: CtaSpec; secondary: SecondarySpec }) {
  const [rowW, setRowW] = useState(0);
  const [ctaLabelW, setCtaLabelW] = useState(0);
  const [secondaryLabelW, setSecondaryLabelW] = useState(0);
  const measured = rowW > 0 && ctaLabelW > 0 && secondaryLabelW > 0;
  const fit = measured
    ? claimActionsFit({
        row: rowW,
        cta: ctaLabelW + CTA_PAD_H * 2,
        gap: ACTIONS_GAP,
        secondary: secondaryLabelW + TEXT_ACTION_PAD_H * 2,
      })
    : 'row';
  const stack = fit === 'stack';
  return (
    <View
      style={[styles.actions, stack ? styles.actionsStack : null]}
      onLayout={(e: LayoutChangeEvent) => setRowW(e.nativeEvent.layout.width)}
    >
      <Cta {...cta} onLabelLayout={(e) => setCtaLabelW(e.nativeEvent.layout.width)} />
      <TextAction
        label={secondary.label}
        onPress={secondary.onPress}
        tone={secondary.tone}
        disabled={secondary.disabled}
        // Под кнопкой ярлыку разрешено сломаться на две строки: там он растянут на всю ширину
        // корешка, и в окне уровня M-04 (~130 pt ряда) единственная альтернатива переносу —
        // многоточие, то есть ровно та обрезанная фраза, ради которой всё и переделывалось.
        wrap={stack}
        onLabelLayout={(e) => setSecondaryLabelW(e.nativeEvent.layout.width)}
      />
    </View>
  );
}

// ── Кнопки ────────────────────────────────────────────────────────────────────────────────────

/**
 * Крестик «Скрыть». Глиф `close` 18 `muted` без подложки — на бумаге нет хрома, как и у
 * текстовых действий. Неактивен, пока запрос в полёте (как вторичное действие).
 *
 * Угол 10/10, тап-зона 44×44 упирается в угол бумаги (hitSlop несимметричный); колонка текста
 * отступает справа на всю зону, так что ни лид, ни заголовок в неё не заходят.
 */
function CloseButton({ disabled, onPress }: { disabled: boolean; onPress: () => void }) {
  return (
    <View style={styles.closeWrap} pointerEvents="box-none">
      <Pressable
        onPress={onPress}
        disabled={disabled}
        hitSlop={{
          top: CLOSE_INSET,
          right: CLOSE_INSET,
          bottom: CLOSE_TARGET - CLOSE_ICON - CLOSE_INSET,
          left: CLOSE_TARGET - CLOSE_ICON - CLOSE_INSET,
        }}
        accessibilityRole="button"
        accessibilityLabel={CLAIM_COPY.close}
        accessibilityState={{ disabled }}
        style={({ pressed }) => [
          styles.close,
          pressed ? styles.closePressed : null,
          disabled ? styles.ctaDisabled : null,
        ]}
      >
        <Ionicons name="close" size={CLOSE_ICON} color={color.muted} />
      </Pressable>
    </View>
  );
}

/** CTA: заливка `primaryDeep` + белый текст (B-44, ≥6.5:1), `radius.btn` 13 — прямоугольник,
 * не пилюля. 48 pt. Disabled — как у `Button`. Ярлык рисуется всегда, под спиннером —
 * прозрачным: он держит ширину кнопки (иначе она схлопывалась бы вокруг спиннера) и даёт
 * замер `onLabelLayout` для `ActionRow`. */
function Cta({
  label,
  onPress,
  disabled,
  loading,
  onLabelLayout,
}: CtaSpec & { onLabelLayout: (e: LayoutChangeEvent) => void }) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled || loading}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: !!disabled, busy: !!loading }}
      style={({ pressed }) => [
        styles.cta,
        pressed && !disabled ? styles.ctaPressed : null,
        disabled ? styles.ctaDisabled : null,
      ]}
    >
      <Text
        style={[styles.ctaText, loading ? styles.ctaTextHidden : null]}
        numberOfLines={1}
        maxFontSizeMultiplier={1.3}
        onLayout={onLabelLayout}
      >
        {label}
      </Text>
      {loading ? <ActivityIndicator color={color.white} style={StyleSheet.absoluteFill} /> : null}
    </Pressable>
  );
}

/** Вторичное текстовое действие, 44 pt. `give` — только для «Отдать вещь →» (закон цвета),
 * `rose` — «Отменить» после отправки. `wrap` — ярлыку разрешены две строки (см. `ActionRow`). */
function TextAction({
  label,
  onPress,
  tone = 'muted',
  disabled,
  loading,
  wrap,
  onLabelLayout,
}: {
  label: string;
  onPress: () => void;
  tone?: 'muted' | 'give' | 'rose';
  disabled?: boolean;
  loading?: boolean;
  wrap?: boolean;
  onLabelLayout?: (e: LayoutChangeEvent) => void;
}) {
  const tint = tone === 'give' ? color.giveDeep : tone === 'rose' ? color.primaryDeep : color.muted;
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled || loading}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: !!disabled, busy: !!loading }}
      style={({ pressed }) => [
        styles.textAction,
        pressed ? styles.textActionPressed : null,
        disabled ? styles.ctaDisabled : null,
      ]}
    >
      {loading ? (
        <ActivityIndicator color={tint} />
      ) : (
        <Text
          style={[styles.textActionLabel, { color: tint }]}
          numberOfLines={wrap ? 2 : 1}
          maxFontSizeMultiplier={1.3}
          onLayout={onLabelLayout}
        >
          {label}
        </Text>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  // Внутри cardArea деки; `bottom` — см. BOTTOM. БЕЗ zIndex (см. шапку).
  root: { position: 'absolute', bottom: BOTTOM },
  paper: {
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    paddingTop: PAD_TOP,
    paddingBottom: 12,
    paddingHorizontal: PAD_H,
    ...shadow.float,
  },
  // Полоса крестика (см. CloseButton): квадрат 44 в углу, глиф прижат к 10/10. `box-none`: сама
  // полоса тапы не ловит, мимо крестика палец попадает на бумагу (пауза таймера), как и везде.
  closeWrap: {
    position: 'absolute',
    top: 0,
    right: 0,
    width: CLOSE_TARGET,
    height: CLOSE_TARGET,
    paddingTop: CLOSE_INSET,
    paddingRight: CLOSE_INSET,
    alignItems: 'flex-end',
  },
  close: {
    width: CLOSE_ICON,
    height: CLOSE_ICON,
    alignItems: 'center',
    justifyContent: 'center',
  },
  closePressed: { opacity: 0.6 },
  row: { flexDirection: 'row', gap: 12, alignItems: 'flex-start' },
  // Полароид, подсунутый под уголок: выступает за верхний край корешка на 10 pt.
  thumbWrap: {
    width: THUMB + 4,
    height: THUMB + 4,
    marginTop: -(PAD_TOP + THUMB_OVERHANG),
    borderRadius: radius.md + 2,
    borderWidth: 2,
    borderColor: color.surface,
    backgroundColor: color.surfaceSunk,
    overflow: 'hidden',
    ...shadow.card,
  },
  thumb: { width: THUMB, height: THUMB, borderRadius: radius.md },
  thumbDim: { opacity: 0.55 },
  // Бейдж-галочка после отправки: круг 18 primaryDeep, чек белый, в правом нижнем углу.
  check: {
    position: 'absolute',
    right: 2,
    bottom: 2,
    width: 18,
    height: 18,
    borderRadius: 9,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Справа колонка не доходит до тап-зоны крестика (44 от края бумаги): лид и заголовок в его
  // полосе, при увеличенном шрифте заголовок режется многоточием, а не залезает под глиф.
  texts: { flex: 1, minWidth: 0, gap: 1, paddingRight: CLOSE_TARGET - PAD_H },
  lead: { fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted },
  title: { fontFamily: font.semibold, fontSize: 16, lineHeight: 20, color: color.ink },
  // 13/18, как у строки первой заявки: в колонке 246 pt «Проверь связь и попробуй ещё раз.» на
  // 14 pt оставляла сироту «раз.», на 13 влезает целиком; двухфразные подстроки ломаются по точке.
  sub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted, marginTop: 1 },
  priceLine: { lineHeight: 26, marginTop: 1 },
  // Unbounded — разрешённая роль «крупные числа». Только число; слово и хвост — Golos.
  priceNumber: {
    fontFamily: font.display,
    fontSize: 20,
    letterSpacing: -0.4,
    color: color.accentDeep,
  },
  priceWord: { fontFamily: font.medium, fontSize: 14, color: color.accentDeep },
  priceTail: { fontFamily: font.regular, fontSize: 14, color: color.muted },
  shortLine: {
    fontFamily: font.semibold,
    fontSize: 14,
    lineHeight: 20,
    marginTop: 4,
    color: color.accentDeep,
  },
  firstLine: {
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 18,
    color: color.muted,
    marginTop: 6,
  },
  // `flexWrap` — см. ActionRow: до замера Yoga сама уводит второе действие на вторую строку, а
  // кнопка, оставшись на первой одна, растягивается на всю ширину (`flexGrow`). Первый кадр
  // геометрически совпадает с `actionsStack`, поэтому подмена стиля после замера не «прыгает».
  actions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    columnGap: ACTIONS_GAP,
    rowGap: ACTIONS_ROW_GAP,
    marginTop: 10,
  },
  // Замер сказал «не влезаем»: столбик. `stretch` даёт кнопке всю ширину корешка, а текстовому
  // действию под ней — полосу тапа во всю ширину с ярлыком по центру (44 pt высоты остаются).
  // `nowrap` обязателен: в переносящем контейнере строка меряется по содержимому, а не по
  // родителю, и `stretch` растягивал кнопку до ширины самого широкого ярлыка (172 pt вместо 288).
  actionsStack: { flexDirection: 'column', flexWrap: 'nowrap', alignItems: 'stretch' },
  actionsEnd: { justifyContent: 'flex-end', marginTop: 2 },
  // Не `flex: 1` (basis 0 → кнопке доставался остаток после второго действия — «Хочу забр…»):
  // естественная ширина, рост в остаток, без сжатия. Уступает раскладка ряда (ActionRow).
  cta: {
    flexGrow: 1,
    flexShrink: 0,
    flexBasis: 'auto',
    minHeight: 48,
    borderRadius: radius.btn,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: CTA_PAD_H,
  },
  ctaPressed: { opacity: 0.85 },
  ctaDisabled: { opacity: 0.4 },
  ctaText: { fontFamily: font.semibold, fontSize: 15, color: color.white },
  ctaTextHidden: { opacity: 0 },
  textAction: {
    minHeight: 44,
    paddingHorizontal: TEXT_ACTION_PAD_H,
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
  },
  textActionPressed: { opacity: 0.6 },
  // `textAlign` нужен только для переноса в столбике (M-04): пока ярлык в одну строку, его
  // центрирует контейнер, а вот две строки без него легли бы по левому краю.
  textActionLabel: { fontFamily: font.medium, fontSize: 14, textAlign: 'center' },
});
