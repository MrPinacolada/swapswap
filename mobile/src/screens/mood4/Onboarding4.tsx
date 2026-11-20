/**
 * Вход v4 по тесту 4 (SPEC мудборда v4, шаги 4 и 7; холст «Фаза 4», Г1–Г8): старт → 28 стилей →
 * о себе → границы → три фото → три мудборда → Нить и первый образ → «Сегодня».
 *
 * Шаг ведёт сервер (`onboarding_state`, `flow=4`): переход вперёд и назад внутри анкеты — PUT шага,
 * ответы — в сторе анкеты (сохраняются по ходу). Потерянный ответ на переход, второе устройство,
 * двойной тап — 409 `onboarding_step`: встаём туда, где она по серверу.
 */
import { useCallback, useEffect, useState } from 'react';
import { BackHandler, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeIn } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { putOnboardingState } from '../../api/onboarding';
import { M4Bar, M4Link, M4Main, M4Sub, M4Title, PAPER } from './parts';
import { BoardsView } from './BoardsView';
import { EntryNit } from './EntryNit';
import { PhotoSlots, usePhotoCount } from './PhotoSlots';
import { QuizAbout } from './QuizAbout';
import { QuizLimits } from './QuizLimits';
import { QuizStart } from './QuizStart';
import { QuizStyles } from './QuizStyles';
import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import { useMood4 } from '../../store/mood4';
import { useOnboarding2 } from '../../store/onboarding2';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { OnboardingStep } from '../../types/onboarding';

type Part = 'start' | 'styles' | 'about' | 'limits' | 'photo' | 'boards' | 'nit';
type ServerStep = 'styles' | 'about' | 'limits' | 'photo' | 'boards' | 'nit';

function partOf(step: OnboardingStep, answered: boolean): Part {
  if (step === 'styles') return answered ? 'styles' : 'start';
  if (step === 'about' || step === 'limits' || step === 'photo' || step === 'boards' || step === 'nit') return step;
  return 'start';
}

export function Onboarding4({ step }: { step: OnboardingStep }) {
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const mood = useMood4((s) => s.state);
  const moodFailed = useMood4((s) => s.failed);
  const load = useMood4((s) => s.load);
  const flush = useMood4((s) => s.flush);
  const city = useOnboarding2((s) => s.state?.city ?? null);
  const [chosen, setPart] = useState<Part | null>(null);
  const [busy, setBusy] = useState(false);
  const photos = usePhotoCount();

  useEffect(() => {
    void load();
  }, [load]);

  // Сервер не принял значение (телефон или ссылка в свободном ответе, рост вне пределов) — словами.
  const rejected = useMood4((s) => s.rejected);
  useEffect(() => {
    if (!rejected) return;
    showToast(rejected);
    useMood4.getState().clearRejected();
  }, [rejected, showToast]);

  // Первый показ — по шагу сервера, когда ответы пришли (старт или продолжение стилей).
  const part: Part | null = chosen ?? (mood ? partOf(step, Object.keys(mood.answers.r).length > 0) : null);

  const resync = useCallback(async () => {
    const st = await useOnboarding2.getState().refresh();
    if (!st) return false;
    if (st.step === 'done') {
      await useOnboarding2.getState().finish();
      return true;
    }
    setPart(partOf(st.step, true));
    return true;
  }, []);

  const go = useCallback(
    async (to: ServerStep, extra: { with_photos?: boolean } = {}) => {
      if (busy) return;
      setBusy(true);
      try {
        // Ответы не дошли — шаг не двигаем: иначе сервер не увидит стилей, а «о себе» и границы
        // жили бы только в памяти (гейт tester 20.11, LOW-3).
        if (!(await flush())) {
          // Отказ сервера по значению показывает свой тост (эффект `rejected` выше), «Нет связи»
          // — только когда правда не дошло.
          if (!useMood4.getState().rejected) showToast('Нет связи. Ответы на телефоне, попробуй ещё раз.');
          return;
        }
        await putOnboardingState({ step: to, ...extra });
        if (to === 'boards' || to === 'nit') await useOnboarding2.getState().refresh();
        setPart(to);
      } catch (e) {
        if (e instanceof ApiClientError && e.code === 'onboarding_step' && (await resync())) return;
        if (e instanceof ApiClientError && e.code === 'styles_incomplete') {
          setPart('styles');
          showToast('Остались стили без ответа.');
          return;
        }
        showToast('Нет связи. Ответы сохранены, попробуй ещё раз.');
      } finally {
        setBusy(false);
      }
    },
    [busy, flush, resync, showToast],
  );

  const back = useCallback((): boolean => {
    if (part === 'about') void go('styles');
    else if (part === 'limits') void go('about');
    else if (part === 'photo') void go('limits');
    else if (part === 'styles') setPart('start');
    else return false;
    return true;
  }, [go, part]);

  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => back() || part != null);
    return () => sub.remove();
  }, [back, part]);

  // Шаг 8 (БАГ-2): вход — один маршрут, поэтому просмотр шага шлём сами, по смене шага.
  useEffect(() => {
    if (part) track('client:screen_view', { screen: `Onb4${part.charAt(0).toUpperCase()}${part.slice(1)}` });
  }, [part]);

    if (part == null) {
    return (
      <View style={[styles.root, styles.center]}>
        {moodFailed ? (
          <>
            <Text style={styles.failTitle}>Нет связи</Text>
            <Text style={styles.failBody}>Проверь интернет и попробуй ещё раз.</Text>
            <View style={styles.retry}>
              <M4Main label="Повторить" onPress={() => void load()} />
            </View>
          </>
        ) : null}
      </View>
    );
  }

  let body: React.ReactNode;
  if (part === 'start') {
    body = (
      <QuizStart
        label={mood && Object.keys(mood.answers.r).length ? 'Продолжить' : 'Начать'}
        onStart={() => {
          haptics.tick();
          setPart('styles');
        }}
      />
    );
  } else if (part === 'styles') {
    body = <QuizStyles onDone={() => void go('about')} onExit={() => setPart('start')} />;
  } else if (part === 'about') {
    body = <QuizAbout onNext={() => void go('limits')} onBack={() => void go('styles')} busy={busy} />;
  } else if (part === 'limits') {
    body = <QuizLimits onNext={() => void go('photo')} onBack={() => void go('about')} busy={busy} />;
  } else if (part === 'photo') {
    body = (
      <View style={[styles.root, { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 10 }]}>
        <M4Bar step="Твои фото" onBack={() => void go('limits')} />
        <M4Title top={6}>Нарисую тебя на мудбордах</M4Title>
        <M4Sub>Три фото, и на каждом мудборде будешь ты. Можно без них: тогда мудборды будут без тебя.</M4Sub>
        <PhotoSlots />
        <Text style={styles.tips}>Дневной свет, без очков и фильтров. На фото только ты.</Text>
        <View style={styles.flex} />
        <M4Main
          label="Нарисовать с моими фото"
          disabled={photos === 0}
          busy={busy}
          onPress={() => void go('boards', { with_photos: true })}
        />
        <M4Link label="Нарисовать без фото" onPress={() => void go('boards', { with_photos: false })} />
      </View>
    );
  } else if (part === 'boards') {
    body = (
      <BoardsView
        mode="entry"
        city={city}
        onCity={() => void useOnboarding2.getState().refresh()}
        onLooks={() => void go('nit')}
      />
    );
  } else {
    body = <EntryNit />;
  }

  return (
    <Animated.View key={part} entering={FadeIn.duration(180)} style={styles.flex}>
      {body}
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: 24, backgroundColor: PAPER },
  flex: { flex: 1, backgroundColor: PAPER },
  center: { alignItems: 'center', justifyContent: 'center' },
  tips: { marginTop: 10, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  failTitle: { fontFamily: font.bold, fontSize: 18, color: color.ink },
  failBody: {
    marginTop: 6,
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.muted,
    textAlign: 'center',
  },
  retry: { marginTop: 20, alignSelf: 'stretch' },
});
