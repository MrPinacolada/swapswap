/**
 * Вход 3, вопросы мудборда (SPEC-3, шаг 13; холст В1–В3): доски (шесть первых из колоды анкеты),
 * «Какая ты?» с «чего точно не хочешь», цвета рулеткой (`ColorReel`, как во вкладке «Стиль»).
 * На каждом шаге «назад», «n из 3» и настоящее «Пропустить»: пропущено всё — коллаж по умолчанию
 * (сервер во входе 3 собирает профиль и без досок). Ответы уходят сразу (`sendAnswers`), закрытое
 * приложение вход не сбрасывает.
 */
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { apiUrl } from '../../api/client';
import { putOnboardingState } from '../../api/onboarding';
import { completeStyle, getStyle } from '../../api/style';
import { BoardDeck, type BoardDeckHandle } from '../../components/style/BoardDeck';
import { ColorReel } from '../../components/style/ColorReel';
import { PhotoViewer } from '../../components/ui/PhotoViewer';
import { haptics } from '../../lib/haptics';
import { sendAnswers, settleAnswers } from '../../lib/moodAnswers';
import { track } from '../../lib/telemetry';
import type { Onboarding3ParamList } from '../../navigation/types';
import { useOnboarding2 } from '../../store/onboarding2';
import { useToast } from '../../store/toast';
import type { BoardVerdict, StyleBoard, StyleState } from '../../types/style';
import { Onb3Bar, Onb3Chips, Onb3Main, Onb3Sub, Onb3Title, PAPER, resyncStep } from './parts';

type Props = NativeStackScreenProps<Onboarding3ParamList, 'Onb3Mood'>;
type Step = 'deck' | 'words' | 'colors';

const STEPS: Step[] = ['deck', 'words', 'colors'];
const DECK_SIZE = 6;
const WORDS_MAX = 3;
const COLORS_MAX = 3;

export function Onb3MoodScreen({ navigation }: Props) {
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const [state, setState] = useState<StyleState | null>(null);
  const [step, setStep] = useState<Step>('deck');
  const [boards, setBoards] = useState<Record<string, BoardVerdict>>({});
  const [words, setWords] = useState<string[]>([]);
  const [avoid, setAvoid] = useState<string[]>([]);
  const [colors, setColors] = useState<string[]>([]);
  const [zoom, setZoom] = useState<StyleBoard | null>(null);
  const [busy, setBusy] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const deckRef = useRef<BoardDeckHandle>(null);

  useEffect(() => {
    getStyle()
      .then((st) => {
        setState(st);
        setBoards(st.answers.boards ?? {});
        setWords(st.answers.words ?? []);
        setAvoid(st.answers.avoid ?? []);
        setColors(st.answers.colors ?? st.prefill_colors);
      })
      // Без связи — «Повторить», а не вечный спиннер (tester 17.11, LOW).
      .catch(() => setLoadFailed(true));
  }, [attempt]);

  useEffect(() => {
    track('client:onboarding_step', { step: STEPS.indexOf(step) + 1 });
  }, [step]);

  const deck = useMemo(() => (state?.deck ?? []).slice(0, DECK_SIZE), [state]);
  const left = deck.filter((b) => boards[String(b.n)] == null);

  const finish = useCallback(async () => {
    setBusy(true);
    try {
      await settleAnswers();
      await completeStyle();
      await putOnboardingState({ step: 'photo' });
      await useOnboarding2.getState().refresh();
      navigation.replace('Onb3Photo');
    } catch (e) {
      setBusy(false);
      if (!(await resyncStep(e, (r) => navigation.replace(r)))) showToast('Нет связи. Попробуй ещё раз.');
    }
  }, [navigation, showToast]);

  const next = useCallback(() => {
    const i = STEPS.indexOf(step);
    if (i < STEPS.length - 1) setStep(STEPS[i + 1]!);
    else void finish();
  }, [finish, step]);

  const back = useCallback(() => {
    const i = STEPS.indexOf(step);
    if (i > 0) setStep(STEPS[i - 1]!);
  }, [step]);

  const decide = (board: StyleBoard, verdict: BoardVerdict) => {
    const nextBoards = { ...boards, [String(board.n)]: verdict };
    setBoards(nextBoards);
    sendAnswers(`board:${board.n}`, { boards: { [String(board.n)]: verdict } });
    if (deck.every((b) => nextBoards[String(b.n)] != null)) setStep('words');
  };

  const toggle = (setter: typeof setWords, max: number) => (key: string) => {
    haptics.tick();
    setter((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : prev.length >= max ? prev : [...prev, key]));
  };
  const toggleAvoid = (key: string) => {
    haptics.tick();
    setAvoid((prev) => {
      if (key === 'none') return prev.includes('none') ? [] : ['none'];
      const base = prev.filter((k) => k !== 'none');
      return base.includes(key) ? base.filter((k) => k !== key) : [...base, key];
    });
  };

  const stepNo = `${STEPS.indexOf(step) + 1} из ${STEPS.length}`;

  if (!state) {
    return (
      <View style={[styles.root, styles.center, { paddingTop: insets.top }]}>
        {loadFailed ? (
          <>
            <Onb3Sub>Нет связи. Ответы сохраню, как появится сеть.</Onb3Sub>
            <View style={styles.retry}>
              <Onb3Main
                label="Повторить"
                onPress={() => {
                  setLoadFailed(false);
                  setAttempt((n) => n + 1);
                }}
              />
            </View>
          </>
        ) : (
          <ActivityIndicator />
        )}
      </View>
    );
  }

  return (
    <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
      {step === 'deck' ? (
        <>
          <Onb3Bar step={stepNo} right="Пропустить" onRight={next} />
          <Onb3Title>Что из этого твоё?</Onb3Title>
          <Onb3Sub>По ним соберу образы под тебя. Вправо нравится, влево не моё.</Onb3Sub>
          <View style={styles.deck}>
            <BoardDeck ref={deckRef} boards={left} onDecide={decide} onZoom={setZoom} />
          </View>
          <PhotoViewer
            uri={zoom ? apiUrl(zoom.img) : null}
            onClose={() => setZoom(null)}
            accessibilityLabel={zoom?.title}
            hint="Щипок приближает"
          />
        </>
      ) : null}

      {step === 'words' ? (
        <>
          <Onb3Bar step={stepNo} onBack={back} right="Пропустить" onRight={next} />
          <ScrollView style={styles.flex} showsVerticalScrollIndicator={false}>
            <Onb3Title>Какая ты?</Onb3Title>
            <Onb3Sub>Не про внешность. Про то, как хочется себя чувствовать. До трёх.</Onb3Sub>
            <Onb3Chips options={state.words} selected={words} onToggle={toggle(setWords, WORDS_MAX)} />
            <Onb3Sub>Чего точно не хочешь</Onb3Sub>
            <Onb3Chips
              options={[
                ...state.avoid.map((c) => ({ key: c.key, label: c.label })),
                { key: 'none', label: 'Ничего из этого' },
              ]}
              selected={avoid}
              onToggle={toggleAvoid}
            />
          </ScrollView>
          <Onb3Main
            label="Дальше"
            onPress={() => {
              sendAnswers('words', { words, avoid });
              next();
            }}
          />
        </>
      ) : null}

      {step === 'colors' ? (
        <>
          <Onb3Bar step={stepNo} onBack={back} right="Пропустить" onRight={next} />
          <Onb3Title>Какие цвета твои?</Onb3Title>
          <Onb3Sub>Возьми до трёх: по ним подберу вещи.</Onb3Sub>
          <ColorReel
            options={state.colors}
            selected={colors}
            max={COLORS_MAX}
            onToggle={toggle(setColors, COLORS_MAX)}
          />
          <View style={styles.flex} />
          <Onb3Main
            label="Дальше"
            busy={busy}
            onPress={() => {
              sendAnswers('colors', { colors });
              next();
            }}
          />
        </>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: 24, backgroundColor: PAPER },
  center: { alignItems: 'center', justifyContent: 'center' },
  flex: { flex: 1 },
  deck: { flex: 1, marginTop: 14 },
  retry: { alignSelf: 'stretch', marginTop: 16 },
});
