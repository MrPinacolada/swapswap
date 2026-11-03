/**
 * «Пока примеряю» входа 2.0 (холст `WaitFigure`, `OnbStars`, `WaitHold`; `08-wave1-spec.md` §3):
 * сверху статус примерки, ниже мерки (каждый ответ сохраняется сразу), город шторкой, затем
 * день рождения (6б) и экран ожидания 6а со шторкой пушей П1. Образ готов раньше — плашка
 * «Образ готов» с «Смотрю образ»; на 6а готовый образ раскрывается сам.
 *
 * Без примерки (`photoSkipped`: фото отложено или примерить не из чего) — те же мерки, город и день
 * рождения без плашки статуса, потом «Сегодня». Просьбы о пуше здесь нет: она обещает пуш о
 * готовом образе, а утренние пуши спрашивает «Сегодня» (П4). «Потом» на каждом шаге пропускает
 * только этот шаг (владелец 19.10).
 */
import { Ionicons } from '@expo/vector-icons';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { Animated, Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import Reanimated, { FadeIn, FadeOut, useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { patchFit, putOnboardingState } from '../../api/onboarding';
import { getLook, getTryOnModel } from '../../api/wardrobe';
import { BirthStep } from '../../components/onboarding2/BirthStep';
import { CitySheet, type CitySheetHandle } from '../../components/onboarding2/CitySheet';
import { FigureTiles, HeightRuler, SIZES_BOTTOM, SIZES_TOP, SizeRow } from '../../components/onboarding2/FitParts';
import { NIGHT } from '../../components/onboarding2/Wheel';
import { Button } from '../../components/ui/Button';
import { askPushPrimer } from '../../lib/pushPrimer';
import { prefetchRevealVideo, REVEAL_VIDEO_CACHE } from '../../lib/revealVideoCache';
import { tBucket } from '../../lib/tBucket';
import { track } from '../../lib/telemetry';
import type { Onboarding2ParamList } from '../../navigation/types';
import { useOnboarding2 } from '../../store/onboarding2';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { Fit } from '../../types/onboarding';
import type { Look } from '../../types/wardrobe';
import { OnbHeader, RunBar } from './parts';
import { isTerminal, useTryonWatch, videoPending } from './useTryonWatch';

type Props = NativeStackScreenProps<Onboarding2ParamList, 'OnbWait'>;
type Phase = 'fit' | 'birth' | 'hold';

const SLOW_MS = 45_000;
const FLAT_MS = 90_000;
/** Видео входа: «Дольше обычного» и предел ожидания (рендер видео у воркера — до 240 с). */
const VIDEO_SLOW_MS = 60_000;
const VIDEO_WAIT_MS = 270_000;
/** Готовый ролик качается в кэш до раскрытия (D-187); дольше — раскрытие по ссылке. */
const VIDEO_CACHE_WAIT_MS = 20_000;

function Pulse({ tint }: { tint: string }) {
  const reduce = useReducedMotion();
  const [v] = useState(() => new Animated.Value(0.35));
  useEffect(() => {
    if (reduce) return;
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(v, { toValue: 1, duration: 700, useNativeDriver: true }),
        Animated.timing(v, { toValue: 0.35, duration: 700, useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [reduce, v]);
  return <Animated.View style={[styles.pulse, { backgroundColor: tint, opacity: reduce ? 1 : v }]} />;
}

export function OnbWaitScreen({ navigation, route }: Props) {
  useTryonWatch();
  const noTryon = route.params != null;
  const photoSkipped = route.params?.photoSkipped ?? false;
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const state = useOnboarding2((s) => s.state);
  const tryon = state?.tryon ?? null;
  const frameReady = tryon != null && isTerminal(tryon) && tryon.status !== 'consent_missing';
  // Видео — эффект входа (владелец 26.10): готовый кадр ждёт видео на этом экране. Не дольше
  // VIDEO_WAIT_MS: видео не вышло или застряло — раскрытие на фото, а не вечное ожидание.
  const pendingVideo = videoPending(tryon);
  const [videoSlow, setVideoSlow] = useState(false);
  const [videoGaveUp, setVideoGaveUp] = useState(false);
  useEffect(() => {
    if (!pendingVideo) return undefined;
    const slowTimer = setTimeout(() => setVideoSlow(true), VIDEO_SLOW_MS);
    const giveUpTimer = setTimeout(() => setVideoGaveUp(true), VIDEO_WAIT_MS);
    return () => {
      clearTimeout(slowTimer);
      clearTimeout(giveUpTimer);
    };
  }, [pendingVideo]);
  const [phase, setPhase] = useState<Phase>('fit');
  const [fit, setFit] = useState<Fit>({
    figure: null,
    height_cm: null,
    size_top: null,
    size_bottom: null,
    size_shoe: null,
  });
  const [look, setLook] = useState<Look | null>(null);
  const [modelUrl, setModelUrl] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const citySheet = useRef<CitySheetHandle>(null);
  const cityAsked = useRef(false);
  const [startedAt] = useState(() => Date.now());
  const revealed = useRef(false);
  const leaving = useRef(false);

  // Город — шторкой поверх мерок, один раз и без выбора по умолчанию.
  useEffect(() => {
    if (cityAsked.current || state == null) return;
    cityAsked.current = true;
    if (!state.city) setTimeout(() => citySheet.current?.open(), 400);
  }, [state]);

  // Состав образа: появляется, когда воркер перенёс вещи в Шкаф.
  const lookId = tryon?.look_id ?? null;
  const titlesKey = (tryon?.titles ?? []).join('|');
  useEffect(() => {
    if (lookId == null) return;
    getLook(lookId)
      .then(setLook)
      .catch(() => undefined);
  }, [lookId, titlesKey]);

  // Готовый ролик — сначала в кэш, потом раскрытие (D-187): 30.10 на мобильной сети он не успел
  // начаться за всё раскрытие. Ссылку берём из стора в момент старта: presign новый на каждом опросе.
  const hasVideo = tryon?.video_url != null;
  const [cacheSettled, setCacheSettled] = useState(false);
  const [cacheGaveUp, setCacheGaveUp] = useState(false);
  useEffect(() => {
    if (lookId == null || !hasVideo || !REVEAL_VIDEO_CACHE) return undefined;
    const url = useOnboarding2.getState().state?.tryon?.video_url;
    if (url == null) return undefined;
    let alive = true;
    const t = setTimeout(() => setCacheGaveUp(true), VIDEO_CACHE_WAIT_MS);
    void prefetchRevealVideo(lookId, url).then(() => {
      if (alive) setCacheSettled(true);
    });
    return () => {
      alive = false;
      clearTimeout(t);
    };
  }, [lookId, hasVideo]);
  const caching = hasVideo && REVEAL_VIDEO_CACHE && !cacheSettled && !cacheGaveUp;
  const waitingVideo = frameReady && (pendingVideo || caching) && !videoGaveUp;
  const ready = frameReady && !waitingVideo;

  useEffect(() => {
    getTryOnModel()
      .then((m) => setModelUrl(m.chosen_url))
      .catch(() => undefined);
  }, []);

  // Часы для «Дольше обычного» и раскладки: считаются от входа на этот экран (см. `elapsed`).
  useEffect(() => {
    if (phase !== 'hold' || ready) return;
    const t = setInterval(() => setNow(Date.now()), 5000);
    return () => clearInterval(t);
  }, [phase, ready]);

  const toReveal = useCallback(() => {
    if (revealed.current) return;
    revealed.current = true;
    track('client:onboarding_step', { step: 6, t: tBucket(Date.now() - startedAt) });
    navigation.replace('OnbReveal');
  }, [navigation, startedAt]);

  // На 6а готовый образ раскрывается сам: человек уже ответил на всё и ждёт только его.
  useEffect(() => {
    if (phase === 'hold' && ready) toReveal();
  }, [phase, ready, toReveal]);

  const enterHold = useCallback(() => {
    setPhase('hold');
    void askPushPrimer('onboarding_wait');
  }, []);

  /** Вход без примерки закончен: шаг `done` на сервере, затем «Сегодня». */
  const leave = useCallback(async () => {
    if (leaving.current) return;
    leaving.current = true;
    try {
      await putOnboardingState({ step: 'done', photo_skipped: photoSkipped });
    } catch {
      // 409: шаг уже ушёл дальше на другом устройстве — закрываем вход как есть.
    }
    try {
      await useOnboarding2.getState().finish();
    } catch {
      leaving.current = false;
      showToast('Нет связи. Попробуй ещё раз.');
    }
  }, [photoSkipped, showToast]);

  const afterFit = useCallback(() => {
    if (noTryon) {
      if (state?.birth_done) void leave();
      else setPhase('birth');
      return;
    }
    // День рождения не пропускаем из-за готового образа: с живой примеркой (~40 с) он готов раньше
    // почти всегда, и знак терялся бы. Прыжок к образу — кнопкой «Смотрю образ» в плашке.
    if (!state?.birth_done) {
      setPhase('birth');
      return;
    }
    if (ready) toReveal();
    else enterHold();
  }, [enterHold, leave, noTryon, ready, state?.birth_done, toReveal]);

  const saveFit = useCallback(
    (patch: Partial<Fit>) => {
      setFit((f) => ({ ...f, ...patch }));
      patchFit(patch)
        .then(() => track('client:fit_set', {}))
        .catch(() => showToast('Не сохранилось. Проверь интернет.'));
    },
    [showToast],
  );

  // От входа на этот экран, а не от `state.started_at`: то — начало всего входа (колода, фото),
  // и кто шёл по шагам дольше полутора минут, сразу видел «Дольше обычного» и образ вещами.
  // Примерка уходит в работу на шаге фото, прямо перед этим экраном.
  const elapsed = now - startedAt;
  const items = (look?.items ?? []).map((li) => li.item);
  const composition = (tryon?.titles ?? []).join(', ');

  const plaqueTitle = ready ? 'Образ готов' : waitingVideo ? 'Снимаю видео' : 'Примеряю на тебе';
  const statusPlaque = (
    <View style={styles.plaque} accessibilityLiveRegion="polite" accessibilityLabel={plaqueTitle}>
      {/* Стопка как на холсте: первым — её фото, следом вещи образа. */}
      <View style={styles.stack}>
        {[...(modelUrl ? [{ key: 'me', uri: modelUrl }] : []), ...items.map((it) => ({ key: String(it.id), uri: it.photo }))]
          .slice(0, 4)
          .map((p, i) => (
            <Image key={p.key} source={{ uri: p.uri }} style={[styles.stackImg, i > 0 && styles.stackOverlap]} />
          ))}
      </View>
      <View style={styles.plaqueText}>
        <Text style={styles.plaqueTitle}>{plaqueTitle}</Text>
        {composition ? (
          <Text style={styles.plaqueSub} numberOfLines={1}>
            {composition}
          </Text>
        ) : null}
      </View>
      {ready ? (
        <Pressable onPress={toReveal} accessibilityRole="button" style={styles.plaqueBtn} hitSlop={6}>
          <Text style={styles.plaqueBtnText}>Смотрю образ</Text>
        </Pressable>
      ) : (
        <Pulse tint={color.accentDeep} />
      )}
    </View>
  );

  const birthLayer =
    phase === 'birth' ? (
      // Переход в ночь плавный (владелец 19.10): ночной слой проявляется поверх мерок, а на уходе
      // гаснет, открывая светлое ожидание. При «Уменьшении движения» — без анимации (Reanimated).
      <Reanimated.View style={StyleSheet.absoluteFill} entering={FadeIn.duration(700)} exiting={FadeOut.duration(450)}>
        <BirthStep
          topInset={insets.top}
          bottomInset={insets.bottom}
          status={
            noTryon ? null : ready ? (
              <Pressable onPress={toReveal} accessibilityRole="button" style={styles.nightStatus}>
                <Ionicons name="sparkles" size={14} color={NIGHT.gold} />
                <Text style={[styles.nightStatusText, { color: NIGHT.ink }]}>Образ готов · Смотрю образ</Text>
              </Pressable>
            ) : (
              <View style={styles.nightStatus}>
                <Pulse tint={NIGHT.accent} />
                <Text style={styles.nightStatusText}>{waitingVideo ? 'Снимаю видео' : 'Примеряю на тебе'}</Text>
              </View>
            )
          }
          onDone={() => (noTryon ? void leave() : ready ? toReveal() : enterHold())}
        />
      </Reanimated.View>
    ) : null;

  let holdView: ReactNode = null;
  if (phase === 'hold') {
    // Пока снимается видео — не «Пока вещами»: кадр уже есть, ждём только видео.
    const slow = waitingVideo ? videoSlow : elapsed > SLOW_MS;
    const flat = !waitingVideo && elapsed > FLAT_MS && items.length > 0;
    holdView = (
      <Reanimated.View
        entering={FadeIn.duration(450)}
        style={[styles.root, styles.holdRoot, { paddingTop: insets.top + 60, paddingBottom: insets.bottom + 24 }]}
      >
        <View style={styles.holdPics}>
          {modelUrl && !flat ? (
            <Image source={{ uri: modelUrl }} style={styles.holdPhoto} accessibilityLabel="Твоё фото" />
          ) : null}
          <View style={flat ? styles.flatGrid : styles.holdThumbs}>
            {items.slice(0, flat ? 4 : 3).map((it) => (
              <Image key={it.id} source={{ uri: it.photo }} style={flat ? styles.flatImg : styles.holdThumb} />
            ))}
          </View>
        </View>
        <Text style={styles.holdTitle}>
          {waitingVideo ? 'Снимаю видео' : flat ? 'Пока вещами' : 'Примеряю на тебе'}
        </Text>
        <Text style={styles.holdBody}>
          {waitingVideo
            ? slow
              ? 'Дольше обычного. Можно закрыть приложение, видео дождётся.'
              : 'Ещё немного, и покажу тебя в образе.'
            : flat
              ? 'Примерка ещё идёт. Как будет готово, покажу на тебе.'
              : slow
                ? 'Дольше обычного. Можно закрыть приложение, образ дождётся.'
                : composition || ' '}
        </Text>
        <View style={styles.holdBar}>
          <RunBar width={180} label={waitingVideo ? 'Видео' : 'Примерка'} />
        </View>
        {!waitingVideo && (flat || elapsed > FLAT_MS) ? (
          // Не держим на ожидании бесконечно (tester 19.10 M-4): образ дождётся на «Сегодня».
          <Button
            label="Дальше"
            variant="ghost"
            onPress={() => void useOnboarding2.getState().finish().catch(() => undefined)}
            style={styles.holdNext}
          />
        ) : null}
      </Reanimated.View>
    );
  }

  // Мерки остаются под ночным слоем, пока он проявляется: без перемонтирования и прыжка прокрутки.
  const covered = phase === 'birth';
  const fitView =
    phase === 'hold' ? null : (
      <View
        style={[styles.root, { paddingTop: insets.top + 4 }]}
        pointerEvents={covered ? 'none' : 'auto'}
        accessibilityElementsHidden={covered}
        importantForAccessibility={covered ? 'no-hide-descendants' : 'auto'}
      >
        <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
          {/* «Потом» на мерках нет (владелец 19.10): «Готово» и без ответов ведёт дальше. */}
          <OnbHeader />
          {noTryon ? null : statusPlaque}
          <Text style={[styles.title, noTryon && styles.titleAlone]} accessibilityRole="header">
            {noTryon ? 'Про фигуру и размеры' : 'Пока примеряю'}
          </Text>
          <Text style={styles.body}>Три ответа, чтобы подбирать вещи, которые сядут.</Text>
          <FigureTiles value={fit.figure} onChange={(figure) => saveFit({ figure })} />
          <HeightRuler value={fit.height_cm} onChange={(height_cm) => saveFit({ height_cm })} />
          <View style={styles.sizesHead}>
            <Text style={styles.sizesTitle}>Размеры</Text>
          </View>
          <SizeRow label="Верх" options={SIZES_TOP} value={fit.size_top} onChange={(size_top) => saveFit({ size_top })} />
          <SizeRow
            label="Низ"
            options={SIZES_BOTTOM}
            value={fit.size_bottom}
            onChange={(size_bottom) => saveFit({ size_bottom })}
          />
        </ScrollView>
        <View style={[styles.footer, { paddingBottom: insets.bottom + 16 }]}>
          <Button label="Готово" onPress={afterFit} style={styles.cta} />
        </View>
        <CitySheet ref={citySheet} onDone={() => undefined} />
      </View>
    );

  return (
    <View style={styles.root}>
      {fitView}
      {holdView}
      {birthLayer}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  scroll: { paddingHorizontal: 24, paddingBottom: 16 },
  plaque: {
    marginTop: 4,
    minHeight: 64,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 10,
    paddingLeft: 12,
    paddingRight: 14,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 16,
  },
  stack: { flexDirection: 'row' },
  stackImg: {
    width: 32,
    height: 40,
    borderRadius: 8,
    borderWidth: 2,
    borderColor: color.surface,
    backgroundColor: color.surfaceSunk,
  },
  stackOverlap: { marginLeft: -12 },
  plaqueText: { flex: 1, minWidth: 0, gap: 1 },
  plaqueTitle: { fontFamily: font.bold, fontSize: 14, lineHeight: 19, color: color.ink },
  plaqueSub: { fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted },
  plaqueBtn: {
    minHeight: 36,
    paddingHorizontal: 12,
    borderRadius: 10,
    backgroundColor: color.btnBg,
    justifyContent: 'center',
  },
  plaqueBtnText: { fontFamily: font.semibold, fontSize: 14, color: color.white },
  pulse: { width: 8, height: 8, borderRadius: 4 },
  title: {
    marginTop: 16,
    fontFamily: font.display,
    fontSize: 26,
    lineHeight: 30,
    letterSpacing: -0.5,
    color: color.ink,
  },
  titleAlone: { marginTop: 8 },
  body: { marginTop: 6, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  sizesHead: { marginTop: 18 },
  sizesTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  footer: { paddingHorizontal: 24, paddingTop: 8 },
  cta: { minHeight: 56 },
  nightStatus: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44 },
  nightStatusText: { fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: NIGHT.muted },
  holdRoot: { alignItems: 'center', paddingHorizontal: 24 },
  holdPics: { flexDirection: 'row', gap: 10 },
  holdPhoto: { width: 200, height: 300, borderRadius: 20, backgroundColor: color.surfaceSunk },
  holdThumbs: { gap: 8 },
  holdThumb: { width: 64, height: 80, borderRadius: 12, backgroundColor: color.surfaceSunk },
  flatGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, width: 290, justifyContent: 'center' },
  flatImg: { width: 140, height: 175, borderRadius: 16, backgroundColor: color.surface },
  holdTitle: {
    marginTop: 24,
    fontFamily: font.semibold,
    fontSize: 17,
    lineHeight: 22,
    color: color.ink,
    textAlign: 'center',
  },
  holdBody: {
    marginTop: 6,
    maxWidth: 300,
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.muted,
    textAlign: 'center',
  },
  holdBar: { marginTop: 18 },
  holdNext: { marginTop: 24, alignSelf: 'stretch', minHeight: 48 },
});
