/**
 * Анкета v4 во вкладке «Стиль» (SPEC мудборда v4, шаг 7): те же экраны, что во входе, с другой
 * шапкой — «Готово» сохраняет и возвращает. Порядок: стили → о себе → границы → фото →
 * «Нарисовать новые мудборды» (тройка по новым ответам, в лимите) или «Сохранить без мудбордов».
 * Ответы сохраняются по ходу; профиль стиля сервер пересчитывает сам.
 */
import { useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useState } from 'react';
import { BackHandler, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeIn } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { RootStackParamList } from '../../navigation/types';
import { useMood4 } from '../../store/mood4';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import { startTriple } from './BoardsView';
import { M4Bar, M4Link, M4Main, M4Sub, M4Title, PAPER } from './parts';
import { PhotoSlots } from './PhotoSlots';
import { QuizAbout } from './QuizAbout';
import { QuizLimits } from './QuizLimits';
import { QuizStart } from './QuizStart';
import { QuizStyles } from './QuizStyles';

type Nav = NativeStackNavigationProp<RootStackParamList>;
type Part = 'start' | 'styles' | 'about' | 'limits' | 'photo';

export function Mood4Screen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const route = useRoute<RouteProp<RootStackParamList, 'Mood'>>();
  const showToast = useToast((s) => s.show);
  const state = useMood4((s) => s.state);
  const failed = useMood4((s) => s.failed);
  const load = useMood4((s) => s.load);
  const flush = useMood4((s) => s.flush);
  const [chosen, setPart] = useState<Part | null>(null);
  const [busy, setBusy] = useState(false);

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

  // Первый шаг: из параметра, иначе «Изменить ответы» с первого стиля или продолжить анкету.
  const first: Part | null = !state
    ? null
    : (route.params?.part ?? (state.styles_done || Object.keys(state.answers.r).length ? 'styles' : 'start'));
  const part = chosen ?? first;
  // Анкета пройдена — стили с первого, отвеченное видно сразу; иначе с первого неотвеченного.
  const startAt = state?.styles_done ? 0 : undefined;

  const save = useCallback(async () => {
    const ok = await flush();
    if (!ok) showToast('Ответы сохранятся, как появится сеть.');
    nav.goBack();
  }, [flush, nav, showToast]);

  const draw = useCallback(async () => {
    setBusy(true);
    await flush();
    const ok = await startTriple(nav, 'rebuild', showToast);
    setBusy(false);
    if (ok) nav.replace('MoodResult');
  }, [flush, nav, showToast]);

  const back = useCallback((): boolean => {
    if (part === 'about') setPart('styles');
    else if (part === 'limits') setPart('about');
    else if (part === 'photo') setPart('limits');
    else return false;
    return true;
  }, [part]);

  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', back);
    return () => sub.remove();
  }, [back]);

  if (part == null) {
    return (
      <View style={[styles.root, styles.center]}>
        {failed ? (
          <>
            <Text style={styles.failTitle}>Нет связи</Text>
            <View style={styles.retry}>
              <M4Main label="Повторить" onPress={() => void load()} />
            </View>
          </>
        ) : null}
      </View>
    );
  }

  let body: React.ReactNode;
  if (part === 'start') body = <QuizStart onStart={() => setPart('styles')} />;
  else if (part === 'styles') {
    body = (
      <QuizStyles
        startAt={startAt}
        onDone={() => setPart('about')}
        onExit={() => nav.goBack()}
        onSave={state?.styles_done ? () => void save() : undefined}
      />
    );
  } else if (part === 'about') {
    body = <QuizAbout onNext={() => setPart('limits')} onBack={() => setPart('styles')} onSave={() => void save()} />;
  } else if (part === 'limits') {
    body = <QuizLimits onNext={() => setPart('photo')} onBack={() => setPart('about')} onSave={() => void save()} />;
  } else {
    body = (
      <View style={[styles.root, { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 10 }]}>
        <M4Bar step="Твои фото" onBack={() => setPart('limits')} />
        <M4Title top={6}>Нарисую тебя на мудбордах</M4Title>
        <M4Sub>Три фото, и на каждом мудборде будешь ты. Можно без них: тогда мудборды будут без тебя.</M4Sub>
        <PhotoSlots />
        <Text style={styles.tips}>Дневной свет, без очков и фильтров. На фото только ты.</Text>
        <View style={styles.flex} />
        <M4Main label="Нарисовать новые мудборды" busy={busy} onPress={() => void draw()} />
        <M4Link label="Сохранить без мудбордов" onPress={() => void save()} />
      </View>
    );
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
  retry: { marginTop: 20, alignSelf: 'stretch' },
});
