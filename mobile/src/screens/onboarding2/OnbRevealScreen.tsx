/**
 * Раскрытие первого образа (холст `Reveal`, `RevealLike`, `RevealMeh`; `08-wave1-spec.md` §4):
 * кадр на весь экран (видео, если готово и есть модуль), 2,4 с только «Это ты», затем «Как тебе?»
 * и «Не очень» / «♥ Нравится» (1 : 1,6). Ответ обязателен.
 *
 * «Нравится» (7а): сердечки от кнопки, интерфейс гаснет, бар 2.0 поднимается, мини-копия кадра
 * улетает в «Шкаф» с меткой «1» за 1,6 с, дальше «Сегодня». Тап — сразу к концу. Reduce motion —
 * кроссфейд 320 мс.
 * «Не очень» (7г): «Соберу по-другому», чипы без выбора, «Пропустить». Второй примерки нет.
 * Примерка не вышла после повторов — раскладка вещами «Не получилось собрать на тебе».
 */
import { Ionicons } from '@expo/vector-icons';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Animated,
  Easing,
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { completeOnboarding, getOnboardingAlternatives } from '../../api/onboarding';
import { reactToLook } from '../../api/today';
import { getLook } from '../../api/wardrobe';
import { RevealVideo } from '../../components/onboarding2/RevealVideo';
import { Button } from '../../components/ui/Button';
import { Img } from '../../components/ui/Img';
import { haptics } from '../../lib/haptics';
import { nativeVideo } from '../../lib/nativeVideo';
import { reportLookImage } from '../../lib/reportImage';
import { cachedRevealVideo, dropRevealVideo } from '../../lib/revealVideoCache';
import { tBucket } from '../../lib/tBucket';
import { track } from '../../lib/telemetry';
import { TAB2_ROW, TabBar2, tab2BottomPad } from '../../navigation/TabBar2';
import type { Onboarding2ParamList } from '../../navigation/types';
import { useOnboarding2 } from '../../store/onboarding2';
import { useTab2 } from '../../store/tab2';
import { useToast } from '../../store/toast';
import { color, easeOut, font } from '../../theme';
import type { OnboardingAlternative } from '../../types/onboarding';
import type { Look } from '../../types/wardrobe';
import { OnbBody, OnbHeader, OnbTitle } from './parts';

type Props = NativeStackScreenProps<Onboarding2ParamList, 'OnbReveal'>;

const EASE = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const ASK_DELAY = 2400;
const LAYOUT_VERSION = 1;

type MehReason = 'wrong_combo' | 'not_my_color' | 'bad_on_photo';
const MEH_CHIPS: { key: MehReason; label: string }[] = [
  { key: 'wrong_combo', label: 'Не то сочетание' },
  { key: 'not_my_color', label: 'Не мой цвет' },
  { key: 'bad_on_photo', label: 'Плохо легло на фото' },
];
/** Причины в словаре события `reveal_reaction` (сервер: fit|color|style|photo|other). */
const EVENT_REASON: Record<MehReason, string> = {
  wrong_combo: 'style',
  not_my_color: 'color',
  bad_on_photo: 'photo',
};

/** «Свитер оверсайз, прямые джинсы, пальто». */
export function compositionLine(titles: string[]): string {
  return titles
    .map((t, i) => (i === 0 ? t : t.charAt(0).toLowerCase() + t.slice(1)))
    .join(', ');
}

const SPARKS = [
  { dx: -70, dy: -90 },
  { dx: -30, dy: -120 },
  { dx: 20, dy: -110 },
  { dx: 60, dy: -80 },
  { dx: -90, dy: -40 },
  { dx: 90, dy: -45 },
];

export function OnbRevealScreen({ navigation }: Props) {
  const insets = useSafeAreaInsets();
  const { width, height } = useWindowDimensions();
  const reduce = useReducedMotion();
  const showToast = useToast((s) => s.show);
  const state = useOnboarding2((s) => s.state);
  const finish = useOnboarding2((s) => s.finish);
  const tryon = state?.tryon ?? null;
  const lookId = tryon?.look_id ?? null;
  const failed = tryon == null || tryon.result_url == null;
  const remoteVideo = !failed && tryon?.video_url != null && nativeVideo != null ? tryon.video_url : null;
  // Ролик, скачанный экраном ожидания, играет с телефона (D-187); нет файла — по ссылке.
  const video = remoteVideo != null && lookId != null ? (cachedRevealVideo(lookId) ?? remoteVideo) : remoteVideo;
  // Уходя с раскрытия, файл с роликом её тела удаляем с телефона.
  useEffect(() => () => (lookId != null ? dropRevealVideo(lookId) : undefined), [lookId]);

  const [view, setView] = useState<'reveal' | 'meh'>('reveal');
  const [look, setLook] = useState<Look | null>(null);
  const [reasons, setReasons] = useState<MehReason[]>([]);
  const [flying, setFlying] = useState(false);
  const [alts, setAlts] = useState<OnboardingAlternative[]>([]);
  // Время монтирования ставит эффект: в рендере `Date.now()` нечист (react-hooks/purity).
  const shownAt = useRef(0);
  useEffect(() => {
    shownAt.current = Date.now();
  }, []);
  const leaving = useRef(false);
  // «Нравится»: «вход пройден» уходит на сервер в начале полёта, а не после него — иначе после 1,6 с
  // анимации экран ещё ждал два запроса подряд с погасшим кадром (владелец 29.10, Android).
  const completing = useRef<Promise<void> | null>(null);

  const [ask] = useState(() => new Animated.Value(0));
  const [breath] = useState(() => new Animated.Value(0));
  const [fly] = useState(() => new Animated.Value(0));

  // «Другие сочетания» (7г) — картинками, без примерки (владелец 19.10); грузим, когда открылся 7г.
  useEffect(() => {
    if (view !== 'meh') return;
    getOnboardingAlternatives()
      .then(setAlts)
      .catch(() => undefined);
  }, [view]);

  useEffect(() => {
    if (lookId == null) return;
    getLook(lookId)
      .then(setLook)
      .catch(() => undefined);
  }, [lookId]);

  useEffect(() => {
    if (failed) return;
    track('client:reveal_shown', { kind: video ? 'video' : 'photo' });
    Animated.sequence([
      Animated.delay(ASK_DELAY),
      Animated.timing(ask, { toValue: 1, duration: 320, easing: EASE, useNativeDriver: true }),
      Animated.delay(380),
      Animated.timing(breath, { toValue: 1, duration: 300, easing: EASE, useNativeDriver: true }),
      Animated.timing(breath, { toValue: 0, duration: 300, easing: EASE, useNativeDriver: true }),
    ]).start();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [failed]);

  const close = useCallback(async () => {
    if (leaving.current) return;
    leaving.current = true;
    try {
      await finish(completing.current ?? undefined);
    } catch {
      completing.current = null;
      leaving.current = false;
      showToast('Нет связи. Попробуй ещё раз.');
    }
  }, [finish, showToast]);

  const answer = useCallback(
    (reaction: 'like' | 'meh', why: MehReason[] = []) => {
      if (lookId == null) return Promise.resolve();
      return reactToLook(lookId, reaction, why).then(
        () => undefined,
        () => undefined,
      );
    },
    [lookId],
  );

  const onLike = useCallback(() => {
    if (flying) return;
    haptics.moment();
    void answer('like');
    track('client:look_reaction', { kind: 'onboarding', reaction: 'like', surface: 'reveal' });
    track('client:reveal_reaction', {
      reaction: 'like',
      reasons: 'none',
      layout: LAYOUT_VERSION,
      t: tBucket(Date.now() - shownAt.current),
    });
    const done = completeOnboarding();
    done.catch(() => undefined); // ошибку покажет close() в конце полёта
    completing.current = done;
    setFlying(true);
    Animated.timing(fly, {
      toValue: 1,
      duration: reduce ? 320 : 1600,
      easing: reduce ? Easing.linear : Easing.linear,
      useNativeDriver: true,
    }).start(() => {
      useTab2.getState().bumpWardrobe();
      void close();
    });
  }, [answer, close, fly, flying, reduce]);

  const onMeh = useCallback(() => {
    haptics.tick();
    void answer('meh');
    track('client:look_reaction', { kind: 'onboarding', reaction: 'meh', surface: 'reveal' });
    setView('meh');
  }, [answer]);

  const toggleReason = (r: MehReason) => {
    haptics.tick();
    setReasons((prev) => {
      const next = prev.includes(r) ? prev.filter((x) => x !== r) : [...prev, r];
      void answer('meh', next);
      return next;
    });
  };

  const leaveMeh = () => {
    track('client:reveal_reaction', {
      reaction: 'meh',
      reasons: reasons.length ? reasons.map((r) => EVENT_REASON[r]).join(',') : 'none',
      layout: LAYOUT_VERSION,
      t: tBucket(Date.now() - shownAt.current),
    });
    void close();
  };

  const composition = compositionLine(tryon?.titles ?? []);
  const source = tryon?.all_hearted === false ? 'Подобрано для тебя.' : 'Из того, что ты отметила.';
  const items = (look?.items ?? []).map((li) => li.item);

  // ── Примерка не вышла: раскладка вещами ───────────────────────────────────────────────────
  if (failed) {
    return (
      <View style={[styles.flatRoot, { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 16 }]}>
        <ScrollView contentContainerStyle={styles.pad}>
          <OnbTitle>Не получилось собрать на тебе</OnbTitle>
          <OnbBody>Вот образ вещами. Завтра утром на «Сегодня» будет новый.</OnbBody>
          <View style={styles.flatGrid}>
            {items.map((it) => (
              <Img key={it.id} uri={it.photo} style={styles.flatImg} contentFit="contain" />
            ))}
          </View>
        </ScrollView>
        <View style={styles.pad}>
          <Button label="Дальше" onPress={() => void close()} style={styles.cta} />
        </View>
      </View>
    );
  }

  // ── 7г «Соберу по-другому» ────────────────────────────────────────────────────────────────
  if (view === 'meh') {
    return (
      <View style={[styles.flatRoot, { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 16 }]}>
        <ScrollView contentContainerStyle={styles.pad}>
          <OnbHeader
            left={
              <Pressable
                onPress={() => setView('reveal')}
                accessibilityRole="button"
                accessibilityLabel="Назад к образу"
                style={styles.backToLook}
              >
                <Image source={{ uri: tryon?.result_url ?? undefined }} style={styles.backThumb} />
                <Text style={styles.backText}>Первый образ</Text>
              </Pressable>
            }
            onLater={reasons.length ? undefined : leaveMeh}
            laterLabel="Пропустить"
          />
          <OnbTitle>Соберу по-другому</OnbTitle>
          <OnbBody>Бывает: вещи пока случайные. Что не так? Можно не отвечать.</OnbBody>
          <View style={styles.chips} accessibilityLabel="Что не так">
            {MEH_CHIPS.map((c) => {
              const on = reasons.includes(c.key);
              return (
                <Pressable
                  key={c.key}
                  onPress={() => toggleReason(c.key)}
                  accessibilityRole="button"
                  accessibilityState={{ selected: on }}
                  style={[styles.chip, on && styles.chipOn]}
                >
                  <Text style={[styles.chipText, on && styles.chipTextOn]}>{c.label}</Text>
                </Pressable>
              );
            })}
          </View>
          {reasons.includes('bad_on_photo') ? (
            <View style={styles.retakeBox}>
              <Text style={styles.retakeText}>Новое фото примерю завтра утром первым.</Text>
              <Button
                label="Переснять фото"
                variant="ghost"
                onPress={() => navigation.replace('OnbPhoto', { retake: true })}
                style={styles.ghost}
              />
            </View>
          ) : null}
          {alts.length ? (
            <>
              <View style={styles.altHead}>
                <Text style={styles.altTitle}>Другие сочетания</Text>
                <Text style={styles.altNote}>{source === 'Подобрано для тебя.' ? 'подобрано для тебя' : 'из того, что ты отметила'}</Text>
              </View>
              <ScrollView
                horizontal
                showsHorizontalScrollIndicator={false}
                style={styles.altRow}
                contentContainerStyle={styles.altRowContent}
              >
                {alts.map((a) => (
                  <View key={a.caption + a.items.map((i) => i.product_id).join('-')} style={styles.altCard}>
                    <View style={styles.altTiles} accessibilityLabel={a.caption}>
                      <Img uri={a.items[0]?.photo} style={styles.altBig} contentFit="cover" />
                      <View style={styles.altCol}>
                        {a.items.slice(1, 3).map((it) => (
                          <Img key={it.product_id} uri={it.photo} style={styles.altSmall} contentFit="cover" />
                        ))}
                      </View>
                    </View>
                    <Text style={styles.altCaption} numberOfLines={2}>
                      {a.caption}
                    </Text>
                  </View>
                ))}
              </ScrollView>
            </>
          ) : null}
        </ScrollView>
        {reasons.length ? (
          <View style={styles.pad}>
            <Button label="Готово" onPress={leaveMeh} style={styles.cta} />
          </View>
        ) : null}
      </View>
    );
  }

  // ── 7 / 7а раскрытие ──────────────────────────────────────────────────────────────────────
  const barH = TAB2_ROW + tab2BottomPad(insets.bottom) + 1;
  const uiOpacity = fly.interpolate({ inputRange: [0, 0.15, 0.2, 1], outputRange: [1, 1, 0, 0] });
  const photoOpacity = reduce
    ? fly.interpolate({ inputRange: [0, 1], outputRange: [1, 0] })
    : fly.interpolate({ inputRange: [0, 0.3, 0.42, 1], outputRange: [1, 1, 0, 0] });
  const barY = fly.interpolate({ inputRange: [0, 0.2, 0.32, 1], outputRange: [barH, barH, 0, 0] });
  // Мини-копия: из центра в иконку «Шкаф» (второй из пяти слотов).
  const miniX0 = width / 2 - 28;
  const miniY0 = height * 0.4;
  const miniX1 = (width - 16) * (1.5 / 5) + 8 - 28;
  const miniY1 = height - barH + 2 - 38;
  const miniOpacity = fly.interpolate({ inputRange: [0, 0.24, 0.26, 0.7, 0.78, 1], outputRange: [0, 0, 1, 1, 0, 0] });
  const miniX = fly.interpolate({ inputRange: [0, 0.3, 0.72, 1], outputRange: [miniX0, miniX0, miniX1, miniX1] });
  const miniY = fly.interpolate({ inputRange: [0, 0.3, 0.72, 1], outputRange: [miniY0, miniY0, miniY1, miniY1] });
  const miniScale = fly.interpolate({ inputRange: [0, 0.3, 0.72, 1], outputRange: [1, 1, 0.45, 0.45] });
  const ping = fly.interpolate({ inputRange: [0, 0.72, 0.9, 1], outputRange: [0, 0, 1, 1] });

  return (
    // Под гаснущим кадром — фон приложения, а не чёрный: полёт кончается баром на бумаге, как вход
    // в «Сегодня», а не чёрным экраном с баром.
    <View style={[styles.root, flying && styles.rootFlying]}>
      <Pressable
        style={StyleSheet.absoluteFill}
        onLongPress={() => (lookId != null ? void reportLookImage(lookId) : undefined)}
        onPress={flying ? () => fly.stopAnimation(() => fly.setValue(1)) : undefined}
        accessibilityLabel={`Ты в образе: ${composition}`}
        accessibilityHint="Долгое нажатие: пожаловаться на картинку"
      >
        <Animated.View style={[StyleSheet.absoluteFill, { opacity: photoOpacity }]}>
          <Img uri={tryon?.result_url} style={StyleSheet.absoluteFill} contentFit="cover" contentPosition={{ top: '18%' }} />
          {video ? <RevealVideo url={video} /> : null}
        </Animated.View>
      </Pressable>

      <Animated.View pointerEvents="box-none" style={[StyleSheet.absoluteFill, { opacity: uiOpacity }]}>
        <View pointerEvents="none" style={styles.shadeTop} />
        <View pointerEvents="none" style={styles.shadeBottom} />
        {/* Холст `Reveal`: 34 от низа артборда — это и есть безопасная зона, не сверх неё. */}
        <View pointerEvents="box-none" style={[styles.copy, { bottom: Math.max(insets.bottom, 16) }]}>
          <Text style={styles.title} accessibilityRole="header">
            Это ты
          </Text>
          <Text style={styles.sub}>
            {composition ? `${composition}. ${source}` : source}
          </Text>
          <Animated.View
            style={{
              opacity: ask,
              transform: reduce ? [] : [{ translateY: ask.interpolate({ inputRange: [0, 1], outputRange: [12, 0] }) }],
            }}
          >
            <Text style={styles.ask}>Как тебе?</Text>
            <View style={styles.answers}>
              <Pressable
                onPress={onMeh}
                disabled={flying}
                accessibilityRole="button"
                style={({ pressed }) => [styles.meh, pressed && styles.pressed]}
              >
                <Text style={styles.mehText}>Не очень</Text>
              </Pressable>
              <Animated.View
                style={[
                  styles.likeWrap,
                  !reduce && { transform: [{ scale: breath.interpolate({ inputRange: [0, 1], outputRange: [1, 1.04] }) }] },
                ]}
              >
                <Pressable
                  onPress={onLike}
                  disabled={flying}
                  accessibilityRole="button"
                  accessibilityLabel="Нравится"
                  style={({ pressed }) => [styles.like, pressed && styles.likePressed]}
                >
                  <Ionicons name="heart" size={20} color={color.white} />
                  <Text style={styles.likeText}>Нравится</Text>
                </Pressable>
                {flying && !reduce
                  ? SPARKS.map((s, i) => (
                      <Animated.View
                        key={i}
                        pointerEvents="none"
                        style={[
                          styles.spark,
                          {
                            opacity: fly.interpolate({ inputRange: [0, 0.03, 0.2, 1], outputRange: [0, 1, 0, 0] }),
                            transform: [
                              { translateX: fly.interpolate({ inputRange: [0, 0.2], outputRange: [0, s.dx], extrapolate: 'clamp' }) },
                              { translateY: fly.interpolate({ inputRange: [0, 0.2], outputRange: [0, s.dy], extrapolate: 'clamp' }) },
                              { scale: fly.interpolate({ inputRange: [0, 0.2], outputRange: [0.4, 1], extrapolate: 'clamp' }) },
                            ],
                          },
                        ]}
                      >
                        <Ionicons name="heart" size={14} color={i % 2 ? color.onDeepAccent : color.white} />
                      </Animated.View>
                    ))
                  : null}
              </Animated.View>
            </View>
          </Animated.View>
        </View>
      </Animated.View>

      {flying ? (
        <>
          {!reduce ? (
            <Animated.View
              pointerEvents="none"
              style={[
                styles.mini,
                { opacity: miniOpacity, transform: [{ translateX: miniX }, { translateY: miniY }, { scale: miniScale }] },
              ]}
            >
              <Img uri={tryon?.result_url} style={StyleSheet.absoluteFill} contentFit="cover" contentPosition={{ top: '18%' }} />
            </Animated.View>
          ) : null}
          <Animated.View pointerEvents="none" style={[styles.fakeBar, { transform: [{ translateY: barY }] }]}>
            <TabBar2 active="Today" onPress={() => undefined} wardrobeBadge={0} />
            <Animated.View
              style={[
                styles.ping,
                {
                  left: (width - 16) * (1.5 / 5) + 8 - 14,
                  opacity: ping.interpolate({ inputRange: [0, 0.5, 1], outputRange: [0, 1, 0] }),
                  transform: [{ scale: ping.interpolate({ inputRange: [0, 1], outputRange: [0.6, 1.6] }) }],
                },
              ]}
            />
          </Animated.View>
        </>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#141113' },
  rootFlying: { backgroundColor: color.bg },
  shadeTop: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 0,
    height: 150,
    experimental_backgroundImage: 'linear-gradient(rgba(20,17,19,0.55), rgba(20,17,19,0))',
  },
  shadeBottom: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    height: 400,
    experimental_backgroundImage: 'linear-gradient(rgba(20,17,19,0), rgba(20,17,19,0.86) 58%)',
  },
  copy: { position: 'absolute', left: 24, right: 24 },
  title: {
    fontFamily: font.display,
    fontSize: 30,
    lineHeight: 34,
    letterSpacing: -0.6,
    color: color.white,
    textShadowColor: 'rgba(0,0,0,0.3)',
    textShadowRadius: 10,
  },
  sub: { marginTop: 6, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: 'rgba(255,255,255,0.82)' },
  ask: { marginTop: 26, fontFamily: font.semibold, fontSize: 17, lineHeight: 22, color: color.white },
  answers: { marginTop: 14, flexDirection: 'row', gap: 10 },
  meh: {
    flex: 1,
    height: 56,
    borderRadius: 13,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(255,255,255,0.12)',
    borderWidth: 1.5,
    borderColor: 'rgba(255,255,255,0.32)',
  },
  mehText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  likeWrap: { flex: 1.6 },
  like: {
    height: 56,
    borderRadius: 13,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: color.accentDeep,
    borderWidth: 1.5,
    borderColor: 'rgba(245,198,166,0.55)',
  },
  likePressed: { transform: [{ scale: 0.96 }] },
  likeText: { fontFamily: font.bold, fontSize: 17, color: color.white },
  pressed: { opacity: 0.8 },
  spark: { position: 'absolute', left: '50%', top: 18, marginLeft: -7 },
  mini: {
    position: 'absolute',
    left: 0,
    top: 0,
    width: 56,
    height: 76,
    borderRadius: 8,
    overflow: 'hidden',
    borderWidth: 2,
    borderColor: color.surface,
  },
  fakeBar: { position: 'absolute', left: 0, right: 0, bottom: 0 },
  ping: {
    position: 'absolute',
    top: 8,
    width: 28,
    height: 28,
    borderRadius: 14,
    borderWidth: 2,
    borderColor: color.accentDeep,
  },
  flatRoot: { flex: 1, backgroundColor: color.bg },
  pad: { paddingHorizontal: 24 },
  flatGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginTop: 22 },
  flatImg: { width: '47%', aspectRatio: 0.8, borderRadius: 16, backgroundColor: color.surface },
  cta: { minHeight: 56, marginTop: 8 },
  ghost: { minHeight: 48, marginTop: 10 },
  backToLook: { flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: 44 },
  backThumb: { width: 32, height: 40, borderRadius: 8, backgroundColor: color.surfaceSunk },
  backText: { fontFamily: font.semibold, fontSize: 14, color: color.muted },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 14 },
  chip: {
    height: 44,
    paddingHorizontal: 16,
    borderRadius: 999,
    backgroundColor: color.surface,
    borderWidth: 1.5,
    borderColor: color.line,
    justifyContent: 'center',
  },
  chipOn: { backgroundColor: color.ink, borderColor: color.ink },
  chipText: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  chipTextOn: { color: color.white },
  retakeBox: { marginTop: 22 },
  // «Другие сочетания» (холст `RevealMeh`): карточки 160 × 212, крупная слева и две справа.
  altHead: { marginTop: 24, flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', gap: 12 },
  altTitle: { fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: color.ink },
  altNote: { fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted },
  altRow: { marginTop: 12, marginRight: -24 },
  altRowContent: { gap: 12, paddingRight: 24 },
  altCard: { width: 160, gap: 8 },
  altTiles: {
    height: 212,
    padding: 6,
    flexDirection: 'row',
    gap: 4,
    backgroundColor: color.surface,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: color.line,
  },
  altBig: { width: 92, borderRadius: 12 },
  altCol: { flex: 1, gap: 4 },
  altSmall: { flex: 1, borderRadius: 12 },
  altCaption: { fontFamily: font.semibold, fontSize: 14, lineHeight: 20, color: color.ink },
  retakeText: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
});
