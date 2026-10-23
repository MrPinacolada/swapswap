/**
 * M10 «Рисую твой мудборд», M10′ «Дольше обычного», M12 «Не собрался», M12″ «Сборка на паузе»
 * (волна 5, `21-wave5-spec.md` 6.2, 6.6; холст v97 `MoodBuild`, `MoodBuildLong`, `MoodError`,
 * `MoodErrorCap`).
 *
 * Вход двумя путями: с `reqId` — экран сам ставит сборку (тот же ключ повтора — та же сборка),
 * с `buildId` — смотрит уже идущую (10в «Смотреть», занятая сборка). Итог приходит сокетом
 * (`mood:progress` / `ready` / `failed`) и опросом `GET /style/collage` раз в 3 с — что раньше.
 * Пока экран открыт, сервер знает об этом (`mood_view`), и пуша о готовом нет.
 *
 * «Потом» и «Закрыть, пришли пуш» — сборка идёт дальше; П2 (просьба о пушах) — только здесь.
 */
import { useFocusEffect, useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getCollage, startCollage } from '../../api/style';
import { getTryOnModel } from '../../api/wardrobe';
import { MOOD, PaletteFrame, PaletteMist, Recipe, recipeCards, STEP_LABEL } from '../../components/style/MoodParts';
import { haptics } from '../../lib/haptics';
import { failureCopy, isCollageOff, isLive, newReqId, nextDate } from '../../lib/moodCollage';
import { askPushPrimer } from '../../lib/pushPrimer';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { useMoodLive } from '../../store/moodLive';
import { useStyleTab } from '../../store/styleTab';
import { font } from '../../theme';
import type { CollageStep, StyleCollage, StyleCollageState } from '../../types/style';
import { sendWs } from '../../ws/socket';

type Nav = NativeStackNavigationProp<RootStackParamList>;
type Phase =
  | { kind: 'building' }
  | { kind: 'failed'; error: string | null }
  | { kind: 'limit'; nextAt: string | null };

const POLL_MS = 3000;
const LONG_MS = 30_000;
const VIEW_EVERY_MS = 30_000;

export function MoodBuildScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const params = useRoute<RouteProp<RootStackParamList, 'MoodBuild'>>().params;
  const { width } = useWindowDimensions();
  const style = useStyleTab((s) => s.style);

  const [buildId, setBuildId] = useState<number | null>('buildId' in params ? params.buildId : null);
  const [step, setStep] = useState<CollageStep>('prompt');
  const [phase, setPhase] = useState<Phase>({ kind: 'building' });
  const [long, setLong] = useState(false);
  const [face, setFace] = useState<string | null>(null);
  const done = useRef(false);

  // Её фото в «рецепте» — только когда рисуем с ней (согласие и своё фото).
  useEffect(() => {
    let alive = true;
    getCollage()
      .then((st) => {
        if (st.face_consent !== true || !st.has_body_photo) return null;
        return getTryOnModel().then((m) => (m.chosen_preset_id == null ? m.chosen_url : null));
      })
      .then((uri) => {
        if (alive && uri) setFace(uri);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  const finish = useCallback(() => {
    if (done.current) return;
    done.current = true;
    haptics.moment();
    void useStyleTab.getState().refresh();
    // Пришли с M11 («Нарисовать иначе»): вернуться на тот же M11 — он перечитает коллаж на
    // фокусе, — а не класть второй сверху (tester 22.10, L-8).
    const routes = nav.getState()?.routes ?? [];
    if (routes[routes.length - 2]?.name === 'MoodResult') nav.goBack();
    else nav.replace('MoodResult');
  }, [nav]);

  const fail = useCallback((error: string | null) => {
    if (done.current) return;
    setPhase({ kind: 'failed', error });
    void useStyleTab.getState().refresh();
  }, []);

  /** Ответ сервера про НАШУ сборку: шаг, готово или сбой. Чужая готовая — наша не удалась;
   *  причину берём из `last_failed`, иначе пауза сервиса читалась бы общим «Не собрался»
   *  (tester 22.10, L-9). */
  const apply = useCallback(
    (c: StyleCollage | null, mine: number, lastFailed?: StyleCollageState['last_failed']) => {
      if (c == null) return;
      if (c.build_id !== mine) {
        if (!isLive(c)) fail(lastFailed?.build_id === mine ? lastFailed.error : null);
        return;
      }
      if (c.status === 'done') finish();
      else if (c.status === 'failed') fail(c.error);
      else if (c.step) setStep(c.step);
    },
    [finish, fail],
  );

  // Поставить сборку (вход с ключом повтора).
  const start = useCallback(
    async (reqId: string) => {
      if (!('trigger' in params)) return;
      setPhase({ kind: 'building' });
      done.current = false;
      try {
        const c = await startCollage({ req_id: reqId, trigger: params.trigger, reason: params.reason ?? null });
        track('client:mood_rebuild', params.reason ? { trigger: params.trigger, reason: params.reason } : { trigger: params.trigger });
        setBuildId(c.build_id);
        apply(c, c.build_id);
      } catch (e) {
        if (isCollageOff(e)) {
          nav.replace('MoodResult');
          return;
        }
        if (e instanceof ApiClientError) {
          if (e.code === 'mood_build_busy' && typeof e.details?.build_id === 'number') {
            setBuildId(e.details.build_id);
            return;
          }
          if (e.code === 'style_nothing_to_build') {
            nav.replace('Mood');
            return;
          }
          if (e.code === 'mood_gen_limit') {
            track('client:mood_rebuild_blocked', { why: 'limit' });
            setPhase({ kind: 'limit', nextAt: typeof e.details?.gen_next_at === 'string' ? e.details.gen_next_at : null });
            return;
          }
          if (e.code === 'mood_unavailable') {
            track('client:mood_rebuild_blocked', { why: 'service' });
            setPhase({ kind: 'failed', error: 'unavailable' });
            return;
          }
        }
        setPhase({ kind: 'failed', error: null });
      }
    },
    [params, apply, nav],
  );

  const firstReq = useRef('reqId' in params ? params.reqId : null);
  useEffect(() => {
    if (firstReq.current) void start(firstReq.current);
    track('client:mood_build_wait', {});
  }, [start]);

  // Опрос, пока идёт сборка: сокет мог промолчать.
  useEffect(() => {
    if (buildId == null || phase.kind !== 'building') return undefined;
    let alive = true;
    const tick = () =>
      getCollage()
        .then((st) => {
          if (alive) apply(st.collage, buildId, st.last_failed);
        })
        .catch(() => undefined);
    void tick();
    const timer = setInterval(() => void tick(), POLL_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [buildId, phase.kind, apply]);

  // Сокет: шаг, готово, сбой.
  useEffect(
    () =>
      useMoodLive.subscribe((s) => {
        const e = s.last;
        if (!e || buildId == null || e.buildId !== buildId) return;
        if (e.kind === 'ready') finish();
        else if (e.kind === 'failed') fail(e.error);
        else if (e.step) setStep(e.step);
      }),
    [buildId, finish, fail],
  );

  // «Дольше обычного» с 30-й секунды.
  useEffect(() => {
    if (phase.kind !== 'building') return undefined;
    const timer = setTimeout(() => {
      setLong(true);
      track('client:mood_build_long', {});
      void askPushPrimer('mood_build', 'taker');
    }, LONG_MS);
    return () => clearTimeout(timer);
  }, [phase.kind]);

  // Она на экране сборки: готовый коллаж придёт сюда, пуш не нужен.
  useFocusEffect(
    useCallback(() => {
      const ping = () => {
        if (AppState.currentState === 'active') sendWs('{"type":"mood_view"}');
      };
      ping();
      const timer = setInterval(ping, VIEW_EVERY_MS);
      const sub = AppState.addEventListener('change', (s) => {
        if (s === 'active') ping();
        else sendWs('{"type":"mood_leave"}');
      });
      return () => {
        clearInterval(timer);
        sub.remove();
        sendWs('{"type":"mood_leave"}');
      };
    }, []),
  );

  const later = () => {
    if (phase.kind === 'building') void askPushPrimer('mood_build', 'taker');
    nav.goBack();
  };

  const words = style?.profile?.words ?? [];
  const palette = (style?.profile?.palette ?? []).map((c) => c.hex);
  const cards = recipeCards(style, face);
  const frameW = Math.min(288, width - 48 - 54);

  if (phase.kind !== 'building') {
    const copy =
      phase.kind === 'limit'
        ? {
            title: 'Пересборки закончились',
            body: nextDate(phase.nextAt)
              ? `Следующая пересборка ${nextDate(phase.nextAt)}. Ответы сохранены.`
              : 'На этот период пересборок больше нет. Ответы сохранены.',
            retry: false,
          }
        : failureCopy(phase.error);
    return (
      <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
        <StatusBar style="dark" />
        <PaletteMist palette={palette} />
        <Header onLater={later} />
        <Text style={styles.title} accessibilityRole="header">
          Рисую твой мудборд
        </Text>
        <Recipe cards={cards} words={words} />
        <PaletteFrame palette={palette} step={null} width={frameW} height={Math.round(frameW * 1.25)} />
        <View style={styles.card} accessibilityLiveRegion="polite">
          <Text style={styles.cardTitle}>{copy.title}</Text>
          <Text style={styles.cardBody}>{copy.body}</Text>
        </View>
        <View style={styles.flex} />
        {copy.retry && 'trigger' in params ? (
          <Pressable
            onPress={() => void start(newReqId())}
            accessibilityRole="button"
            style={({ pressed }) => [styles.cta, pressed && styles.pressed]}
          >
            <Text style={styles.ctaText}>Повторить</Text>
          </Pressable>
        ) : (
          <Pressable
            onPress={() => nav.goBack()}
            accessibilityRole="button"
            style={({ pressed }) => [styles.ctaClose, pressed && styles.pressed]}
          >
            <Text style={styles.ctaLineText}>Закрыть</Text>
          </Pressable>
        )}
      </View>
    );
  }

  return (
    <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
      <StatusBar style="dark" />
      <PaletteMist palette={palette} />
      <Header onLater={later} />
      <Text style={styles.title} accessibilityRole="header">
        Рисую твой мудборд
      </Text>
      <Text style={styles.lead} accessibilityLiveRegion="polite">
        {long ? 'Дольше обычного. Коллаж дождётся тебя, пришлю пуш.' : 'Минута. Можно уйти, пришлю, когда будет готов.'}
      </Text>
      <Recipe cards={cards} words={words} />
      <PaletteFrame palette={palette} step={step} label={STEP_LABEL[step]} width={frameW} />
      <View style={styles.flex} />
      {long ? (
        <Pressable onPress={later} accessibilityRole="button" style={({ pressed }) => [styles.ctaLine, pressed && styles.pressed]}>
          <Text style={styles.ctaLineText}>Закрыть, пришли пуш</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

function Header({ onLater }: { onLater: () => void }) {
  return (
    <View style={styles.header}>
      <Pressable onPress={onLater} hitSlop={8} accessibilityRole="button" style={styles.headBtn}>
        <Text style={styles.headRight}>Потом</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: MOOD.paper, paddingHorizontal: 24 },
  flex: { flex: 1 },
  header: { minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'flex-end' },
  headBtn: { minHeight: 44, justifyContent: 'center' },
  headRight: { fontFamily: font.semibold, fontSize: 15, color: MOOD.muted },
  title: { fontFamily: font.display, fontSize: 26, lineHeight: 30, letterSpacing: -0.5, color: MOOD.ink },
  lead: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: MOOD.muted },
  card: {
    marginTop: 14,
    paddingHorizontal: 16,
    paddingVertical: 14,
    borderRadius: 16,
    backgroundColor: MOOD.surface,
    borderWidth: 1,
    borderColor: MOOD.line,
  },
  cardTitle: { fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: MOOD.ink },
  cardBody: { marginTop: 4, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: MOOD.muted },
  cta: { height: 56, borderRadius: 13, backgroundColor: MOOD.dark, alignItems: 'center', justifyContent: 'center' },
  ctaText: { fontFamily: font.semibold, fontSize: 16, color: '#ffffff' },
  ctaLine: {
    height: 48,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: MOOD.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ctaLineText: { fontFamily: font.semibold, fontSize: 16, color: MOOD.ink },
  // Холст `MoodErrorCap`: единственное действие экрана — полноразмерная кнопка в рамке цвета текста.
  ctaClose: {
    height: 56,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: MOOD.ink,
    backgroundColor: MOOD.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pressed: { opacity: 0.85 },
});
