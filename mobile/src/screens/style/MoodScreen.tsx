/**
 * Мудборд-анкета (волна 3, `14-wave3-spec.md` 2.3–2.8; холст `MoodDeck`, `MoodStatus`, `MoodWords`,
 * `MoodColors`, `MoodAnimal`, `MoodError`, `MoodOffline`, `MoodPlant`, `MoodPlace`, `MoodPhrase`).
 *
 * Шаги: колода 10 досок → «Что из этого ты?» (только понравившиеся) → «Какая ты?» и «Чего точно не
 * хочешь» → цвета → животное → «Собрать мудборд» → коллаж (волна 5: M10⁰, если она ещё не решала
 * про фото, затем M10). «Уточнить» с результата открывает этот же экран сразу на нужном шаге: ещё 4
 * доски, растение, место или своя фраза (M9). Растение, место и фраза нужны только коллажу и
 * кончаются «Пересобрать» — новая генерация; доски меняют профиль, коллаж предложит «Нарисовать
 * заново?» сам.
 *
 * Ответы уходят пакетом на каждом шаге через очередь повторов (`moodAnswers`); «Потом» с 4-й доски
 * — ответы сохранены, возврат на вкладку продолжит с первой нерешённой доски. Списки слов, чипов,
 * цветов и картинок — с сервера, клиент их не хардкодит.
 */
import { useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { Ionicons } from '@expo/vector-icons';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import Animated, { FadeIn, FadeOut, ReduceMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError, apiUrl } from '../../api/client';
import { completeStyle, getCollage, getStyle, putStyleAnswers } from '../../api/style';
import { BoardDeck, type BoardDeckHandle } from '../../components/style/BoardDeck';
import { ColorReel } from '../../components/style/ColorReel';
import { Img } from '../../components/ui/Img';
import { PhotoViewer } from '../../components/ui/PhotoViewer';
import { haptics } from '../../lib/haptics';
import { sendAnswers, settleAnswers } from '../../lib/moodAnswers';
import { openCollage, rebuildsLine, type CollageGo } from '../../lib/moodCollage';
import { moodProgress } from '../../lib/moodProgress';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { useStyleTab } from '../../store/styleTab';
import { useConnectivity } from '../../store/connectivity';
import { useToast } from '../../store/toast';
import { font } from '../../theme';
import type {
  BoardStatus,
  BoardVerdict,
  StyleBoard,
  StyleOption,
  StyleState,
} from '../../types/style';

type Nav = NativeStackNavigationProp<RootStackParamList>;
type Step = 'deck' | 'status' | 'words' | 'colors' | 'animal' | 'plant' | 'place' | 'phrase';
type Build = 'idle' | 'building' | 'failed' | 'offline';

const PAPER = '#F3EEE7';
const INK = '#272128';
const MUTED = '#6b5e64';
const LINE = '#e6d6dc';
const DARK = '#232323';
const STEP_NO: Record<Step, number> = { deck: 1, status: 2, words: 3, colors: 4, animal: 5, plant: 6, place: 7, phrase: 8 };
const PHRASE_MAX = 60;
const STATUS_LABEL: Record<BoardStatus, string> = { me: 'Это я', want: 'Хочу так', pretty: 'Красиво' };
const PALETTE_SLOTS = 6;
const WORDS_MAX = 3;
const COLORS_MAX = 3;

export function MoodScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const refine = useRoute<RouteProp<RootStackParamList, 'Mood'>>().params?.refine;

  const [state, setState] = useState<StyleState | null>(null);
  const [step, setStep] = useState<Step>('deck');
  const [boards, setBoards] = useState<Record<string, BoardVerdict>>({});
  const [status, setStatus] = useState<Record<string, BoardStatus>>({});
  const [words, setWords] = useState<string[]>([]);
  const [avoid, setAvoid] = useState<string[]>([]);
  const [colors, setColors] = useState<string[]>([]);
  const [animal, setAnimal] = useState<string | null>(null);
  const [plant, setPlant] = useState<string | null>(null);
  const [place, setPlace] = useState<string[]>([]);
  const [phrase, setPhrase] = useState('');
  // Остаток пересборок для «Уточнить» (волна 5): `null` — коллажа нет или ещё не знаем.
  const [gen, setGen] = useState<{ left: number | null; next: string | null } | null>(null);
  const showToast = useToast((s) => s.show);
  const [zoom, setZoom] = useState<StyleBoard | null>(null);
  const [build, setBuild] = useState<Build>('idle');
  const deckRef = useRef<BoardDeckHandle>(null);

  // Без связи — не тупик (гейт tester 21.10, H-3): свежая анкета, иначе последняя известная из
  // стора вкладки, иначе «Нет связи» с «Повторить» и «Назад». Кэш не подставляется ДО свежей:
  // поздний ответ сервера затёр бы доску, которую она уже свайпнула.
  const [loadFailed, setLoadFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const retryLoad = useCallback(() => {
    setLoadFailed(false);
    setAttempt((n) => n + 1);
  }, []);
  useEffect(() => {
    let alive = true;
    const apply = (s: StyleState) => {
        const a = s.answers;
        setState(s);
        setBoards(a.boards ?? {});
        setStatus(a.status ?? {});
        setWords(a.words ?? []);
        setAvoid(a.avoid ?? []);
        setColors(a.colors ?? s.prefill_colors);
        setAnimal(a.animal ?? null);
        setPlant(a.refine?.plant ?? null);
        setPlace(a.refine?.place ?? []);
        setPhrase(a.refine?.phrase ?? '');
        if (refine === 'plant' || refine === 'place' || refine === 'phrase') setStep(refine);
        else if (refine === 'avoid') setStep('words');
        else if (refine == null) {
          // Продолжить — с первого неотвеченного шага; всё отвечено — с животного, там «Собрать».
          const { next } = moodProgress(s);
          setStep(next ?? 'animal');
        }
    };
    getStyle()
      .then((s) => {
        if (alive) apply(s);
      })
      .catch(() => {
        if (!alive) return;
        const cached = useStyleTab.getState().style;
        if (cached) apply(cached);
        else setLoadFailed(true);
      });
    return () => {
      alive = false;
    };
  }, [refine, attempt]);

  // «Уточнить» коллажа: сколько пересборок осталось (на нуле — «Сохранить» без генерации).
  useEffect(() => {
    if (refine !== 'plant' && refine !== 'place' && refine !== 'phrase') return;
    getCollage()
      .then((c) => setGen({ left: c.collage?.status === 'done' ? c.gen_left : null, next: c.gen_next_at }))
      .catch(() => setGen({ left: null, next: null }));
  }, [refine]);

  // Связь вернулась — пробуем сами (подписка на стор, не эффект с синхронным setState).
  useEffect(() => {
    if (!loadFailed) return undefined;
    return useConnectivity.subscribe((now, prev) => {
      if (prev.offline && !now.offline) retryLoad();
    });
  }, [loadFailed, retryLoad]);

  useEffect(() => {
    track('client:mood_step', { step: STEP_NO[step] });
  }, [step]);

  const deckSource = useMemo(
    () => (refine === 'boards' ? (state?.refine_deck ?? []) : (state?.deck ?? [])),
    [refine, state],
  );
  const left = deckSource.filter((b) => boards[String(b.n)] == null);
  const decided = deckSource.length - left.length;
  const liked = useMemo(
    () =>
      [...(state?.deck ?? []), ...(state?.refine_deck ?? [])].filter(
        (b) => boards[String(b.n)] === 'like',
      ),
    [state, boards],
  );
  // Пятна фона (спека 2.3): цвета любимых досок, чаще встречается — выше, при равенстве свежее
  // первым. Строку палитры с подписью «Пока вижу …» владелец 21.10 убрал.
  const palette = useMemo(() => {
    const seen = new Map<string, { c: { hex: string; name: string }; n: number; last: number }>();
    liked.forEach((b, order) => {
      for (const c of b.palette ?? []) {
        const e = seen.get(c.hex) ?? { c, n: 0, last: -1 };
        e.n += 1;
        e.last = order;
        seen.set(c.hex, e);
      }
    });
    return [...seen.values()]
      .sort((a, b) => b.n - a.n || b.last - a.last)
      .slice(0, PALETTE_SLOTS)
      .map((e) => e.c);
  }, [liked]);

  const later = () => nav.goBack();
  const replaceTo = (next: CollageGo) =>
    next.route === 'MoodBuild' ? nav.replace('MoodBuild', next.params) : nav.replace('MoodConsent', next.params);

  const finish = async () => {
    setBuild('building');
    const sent = await settleAnswers();
    if (!sent) {
      setBuild('offline');
      return;
    }
    try {
      useStyleTab.getState().setStyle(await completeStyle());
      track('client:mood_built', {});
      // Из «Уточнить» — назад к уже открытому результату (он перечитается и, если ответы
      // поменялись, предложит «Нарисовать заново?»).
      if (refine) {
        setBuild('idle');
        nav.goBack();
        return;
      }
      // Волна 5: дальше рисует нейросеть — M10⁰ про фото, если ещё не решала, затем M10.
      const res = await openCollage(replaceTo, 'first');
      setBuild('idle');
      if (res === 'off') {
        haptics.moment();
        nav.replace('MoodResult');
      }
    } catch {
      setBuild(useConnectivity.getState().offline ? 'offline' : 'failed');
    }
  };
  const finishRef = useRef(finish);
  useEffect(() => {
    finishRef.current = finish;
  });

  // «Собрать, когда будет связь»: связь вернулась — собираем сами (подписка на стор, не эффект
  // с синхронным setState).
  useEffect(() => {
    if (build !== 'offline') return undefined;
    return useConnectivity.subscribe((now, prev) => {
      if (prev.offline && !now.offline) void finishRef.current();
    });
  }, [build]);

  const decide = (board: StyleBoard, verdict: BoardVerdict) => {
    const next = { ...boards, [String(board.n)]: verdict };
    setBoards(next);
    sendAnswers(`board:${board.n}`, { boards: { [String(board.n)]: verdict } });
    if (deckSource.some((b) => next[String(b.n)] == null)) return;
    // Колода кончилась: «Ещё 4 доски» — пересборка и назад к результату; иначе — следующий шаг.
    if (refine === 'boards') {
      void finish();
      return;
    }
    const all = [...(state?.deck ?? []), ...(state?.refine_deck ?? [])];
    setStep(all.some((b) => next[String(b.n)] === 'like') ? 'status' : 'words');
  };

  const toStatusDone = () => {
    const full: Record<string, BoardStatus> = {};
    for (const b of liked) full[String(b.n)] = status[String(b.n)] ?? 'pretty';
    sendAnswers('status', { status: full });
    setStep('words');
  };

  const toggleWord = (key: string) => {
    haptics.tick();
    setWords((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : prev.length >= WORDS_MAX ? prev : [...prev, key],
    );
  };
  const toggleAvoid = (key: string) => {
    haptics.tick();
    setAvoid((prev) => {
      if (key === 'none') return prev.includes('none') ? [] : ['none'];
      const base = prev.filter((k) => k !== 'none');
      return base.includes(key) ? base.filter((k) => k !== key) : [...base, key];
    });
  };
  const toggleColor = (key: string) => {
    haptics.tick();
    setColors((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : prev.length >= COLORS_MAX ? prev : [...prev, key],
    );
  };

  const wordsDone = async () => {
    sendAnswers('words', { words, avoid });
    // Из «Что учитываю» (гейт tester 21.10, M-12): только этот шаг — и назад. Профиль собран,
    // сервер пересчитывает лупу на сохранении сам.
    if (refine === 'avoid') {
      await settleAnswers(2000);
      nav.goBack();
      return;
    }
    setStep('colors');
  };
  const colorsDone = (skip: boolean) => {
    sendAnswers('colors', { colors: skip ? [] : colors });
    setStep('animal');
  };
  const animalDone = async (skip: boolean) => {
    // «Пропустить» не стирает уже данный ответ (гейт tester 21.10, M-12): пишем, только если
    // ответа ещё не было или его выбрали.
    const had = state != null && 'animal' in state.answers && state.answers.animal != null;
    if (!(skip && had)) {
      const value = skip ? null : animal;
      try {
        await putStyleAnswers({ animal: value });
      } catch {
        sendAnswers('animal', { animal: value });
      }
    }
    void finish();
  };
  /** Растение, место, фраза: ответ сохраняется; есть пересборки — новая генерация с причиной. */
  const refineDone = async (kind: 'plant' | 'place' | 'phrase') => {
    track('client:mood_refine', { kind });
    const body =
      kind === 'plant' ? { plant } : kind === 'place' ? { place } : { phrase: phrase.trim() || null };
    if (kind === 'phrase') {
      // Фраза проверяется на сервере (контакты, ссылки): ошибку показываем, а не теряем в очереди.
      try {
        useStyleTab.getState().setStyle(await putStyleAnswers({ refine: body }));
      } catch (e) {
        showToast(e instanceof ApiClientError && e.message ? e.message : 'Не получилось сохранить фразу.');
        return;
      }
    } else {
      sendAnswers(`refine:${kind}`, { refine: body });
      await settleAnswers(2000);
    }
    if (gen?.left != null && gen.left > 0) {
      try {
        const res = await openCollage(replaceTo, 'refine', kind);
        if (res === 'started') return;
      } catch {
        showToast('Ответ сохранён. Пересобрать получится, когда будет связь.');
      }
    }
    nav.goBack();
  };

  if (state == null) {
    // Шапка с «‹» и при загрузке: жест «назад» у экрана выключен, без кнопки — тупик (H-3).
    return (
      <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
        <StatusBar style="dark" />
        <View style={styles.header}>
          <Pressable
            onPress={() => nav.goBack()}
            hitSlop={8}
            accessibilityRole="button"
            accessibilityLabel="Назад"
            style={styles.headBtnLeft}
          >
            <Ionicons name="chevron-back" size={24} color={INK} />
          </Pressable>
        </View>
        {loadFailed ? (
          <View style={[styles.flex, styles.center]}>
            <Text style={styles.title} accessibilityRole="header">
              Нет связи
            </Text>
            <Text style={[styles.body, styles.centerText]}>
              Анкета загрузится, когда появится интернет.
            </Text>
            <Pressable onPress={retryLoad} accessibilityRole="button" style={[styles.cta, styles.ctaWide]}>
              <Text style={styles.ctaText}>Повторить</Text>
            </Pressable>
          </View>
        ) : (
          <View style={[styles.flex, styles.center]}>
            <ActivityIndicator color={MUTED} />
          </View>
        )}
      </View>
    );
  }

  if (build !== 'idle') {
    return (
      <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
        <StatusBar style="dark" />
        <View style={styles.header}>
          <Text style={styles.headLeft}>Мудборд</Text>
          <Pressable onPress={later} hitSlop={8} style={styles.headBtn} accessibilityRole="button">
            <Text style={styles.headRight}>Потом</Text>
          </Pressable>
        </View>
        {build === 'building' ? (
          <View style={styles.center}>
            <ActivityIndicator color={MUTED} />
            <Text style={[styles.body, styles.centerText]}>Собираю твой профиль…</Text>
          </View>
        ) : (
          <>
            <Text style={styles.title}>{build === 'offline' ? 'Нет связи' : 'Не собрался'}</Text>
            <Text style={styles.body}>
              {build === 'offline'
                ? 'Не закрывай приложение: ответы отправлю и соберу, когда будет связь.'
                : 'Ответы сохранены, ничего заново отвечать не нужно.'}
            </Text>
            <View style={styles.flex} />
            {build === 'failed' ? (
              <Pressable onPress={() => void finish()} accessibilityRole="button" style={styles.cta}>
                <Text style={styles.ctaText}>Повторить</Text>
              </Pressable>
            ) : (
              <View style={[styles.cta, styles.ctaQuiet]}>
                <Text style={[styles.ctaText, styles.ctaQuietText]}>Собрать, когда будет связь</Text>
              </View>
            )}
          </>
        )}
      </View>
    );
  }

  const prefillNames = state.prefill_colors
    .map((k) => state.colors.find((c) => c.key === k)?.label)
    .filter((x): x is string => Boolean(x));

  return (
    <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
      <StatusBar style="dark" />
      <PaperSpots colors={palette.map((c) => c.hex)} />

      {step === 'deck' ? (
        <>
          <View style={styles.header}>
            <Text style={styles.headLeft}>
              {Math.min(decided + 1, deckSource.length)} из {deckSource.length}
            </Text>
            {decided >= 3 || refine === 'boards' ? (
              <Pressable onPress={later} hitSlop={8} style={styles.headBtn} accessibilityRole="button">
                <Text style={styles.headRight}>Потом</Text>
              </Pressable>
            ) : (
              <View style={styles.headBtn} />
            )}
          </View>
          <Text style={styles.title} accessibilityRole="header">
            Что из этого твоё?
          </Text>
          <Text style={styles.body}>Вправо нравится, влево не моё. Тап увеличит доску.</Text>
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

      {step === 'status' ? (
        <>
          <View style={styles.header}>
            <Text style={styles.headLeft}>Понравилось {liked.length}</Text>
            <Pressable onPress={later} hitSlop={8} style={styles.headBtn} accessibilityRole="button">
              <Text style={styles.headRight}>Потом</Text>
            </Pressable>
          </View>
          <Text style={styles.title} accessibilityRole="header">
            Что из этого ты?
          </Text>
          <Text style={styles.body}>Одним тапом. «Красиво» стоит само, поправь только там, где это ты.</Text>
          <ScrollView style={styles.flex} contentContainerStyle={styles.list} showsVerticalScrollIndicator={false}>
            {liked.map((b, i) => {
              const cur = status[String(b.n)] ?? 'pretty';
              return (
                <View key={b.n} style={[styles.statusRow, i > 0 && styles.statusRowSep]}>
                  <Img uri={apiUrl(b.img)} style={styles.statusThumb} contentFit="cover" contentPosition="top" />
                  <View style={styles.flex}>
                    <Text style={styles.statusTitle} numberOfLines={1}>
                      {b.title}
                    </Text>
                    <View style={styles.segment} accessibilityRole="radiogroup">
                      {(['me', 'want', 'pretty'] as const).map((k) => (
                        <Pressable
                          key={k}
                          onPress={() => {
                            haptics.tick();
                            setStatus((prev) => ({ ...prev, [String(b.n)]: k }));
                          }}
                          accessibilityRole="radio"
                          accessibilityState={{ checked: cur === k }}
                          style={[styles.segItem, cur === k && styles.segOn]}
                        >
                          <Text style={[styles.segText, cur === k && styles.segOnText]}>{STATUS_LABEL[k]}</Text>
                        </Pressable>
                      ))}
                    </View>
                  </View>
                </View>
              );
            })}
          </ScrollView>
          <Pressable onPress={toStatusDone} accessibilityRole="button" style={styles.cta}>
            <Text style={styles.ctaText}>Дальше</Text>
          </Pressable>
        </>
      ) : null}

      {step === 'words' ? (
        <>
          <View style={styles.header}>
            <Text style={styles.headLeft}>Два вопроса</Text>
            <Pressable onPress={later} hitSlop={8} style={styles.headBtn} accessibilityRole="button">
              <Text style={styles.headRight}>Потом</Text>
            </Pressable>
          </View>
          <ScrollView style={styles.flex} showsVerticalScrollIndicator={false}>
            <Text style={styles.title} accessibilityRole="header">
              Какая ты?
            </Text>
            <Text style={styles.body}>Не про внешность. Про то, как хочется себя чувствовать.</Text>
            <View style={styles.subRow}>
              <Text style={styles.subTitle}>Выбери до трёх</Text>
              <Text style={styles.subCount}>
                {words.length} из {WORDS_MAX}
              </Text>
            </View>
            <Chips options={state.words} selected={words} onToggle={toggleWord} />
            <Text style={[styles.subTitle, styles.subGap]}>Чего точно не хочешь</Text>
            <Chips
              options={[...state.avoid.map((c) => ({ key: c.key, label: c.label })), { key: 'none', label: 'Ничего из этого' }]}
              selected={avoid}
              onToggle={toggleAvoid}
            />
          </ScrollView>
          <Pressable onPress={() => void wordsDone()} accessibilityRole="button" style={styles.cta}>
            <Text style={styles.ctaText}>{refine === 'avoid' ? 'Готово' : 'Дальше'}</Text>
          </Pressable>
        </>
      ) : null}

      {step === 'colors' ? (
        <>
          <View style={styles.header}>
            <Text style={styles.headLeft}>Цвета</Text>
            <Pressable onPress={() => colorsDone(true)} hitSlop={8} style={styles.headBtn} accessibilityRole="button">
              <Text style={styles.headRight}>Пропустить</Text>
            </Pressable>
          </View>
          <Text style={styles.title} accessibilityRole="header">
            Какие цвета твои?
          </Text>
          <Text style={styles.body}>
            Крути и бери до трёх.
            {prefillNames.length ? ` ${prefillNames.join(' и ')} уже вижу по сохранённому.` : ''}
          </Text>
          {/* Веер — неудобно, сетка — скучно (владелец 21.10): рулетка, как в композере образов. */}
          <ColorReel options={state.colors} selected={colors} max={COLORS_MAX} onToggle={toggleColor} />
          <View style={styles.flex} />
          <Pressable onPress={() => colorsDone(false)} accessibilityRole="button" style={styles.cta}>
            <Text style={styles.ctaText}>Дальше</Text>
          </Pressable>
        </>
      ) : null}

      {step === 'animal' ? (
        <>
          <View style={styles.header}>
            <Text style={styles.headLeft}>Последний вопрос</Text>
            <Pressable onPress={() => void animalDone(true)} hitSlop={8} style={styles.headBtn} accessibilityRole="button">
              <Text style={styles.headRight}>Пропустить</Text>
            </Pressable>
          </View>
          <Text style={styles.title} accessibilityRole="header">
            Какое животное про тебя?
          </Text>
          <Text style={styles.body}>Одно. Не думай долго.</Text>
          <PictureGrid options={state.animals} selected={animal ? [animal] : []} onToggle={(k) => setAnimal((p) => (p === k ? null : k))} />
          <Pressable onPress={() => void animalDone(false)} accessibilityRole="button" style={styles.cta}>
            <Text style={styles.ctaText}>Собрать мудборд</Text>
          </Pressable>
        </>
      ) : null}

      {step === 'plant' || step === 'place' ? (
        <>
          <View style={styles.header}>
            <Text style={styles.headLeft}>Уточнить</Text>
            <Pressable onPress={() => nav.goBack()} hitSlop={8} style={styles.headBtn} accessibilityRole="button">
              <Text style={styles.headRight}>Пропустить</Text>
            </Pressable>
          </View>
          <Text style={styles.title} accessibilityRole="header">
            {step === 'plant' ? 'Какое растение про тебя?' : 'Где тебе хорошо?'}
          </Text>
          <Text style={styles.body}>{step === 'plant' ? 'Одно.' : 'Одно или два.'}</Text>
          <PictureGrid
            options={step === 'plant' ? state.plants : state.places}
            selected={step === 'plant' ? (plant ? [plant] : []) : place}
            onToggle={(k) => {
              haptics.tick();
              if (step === 'plant') setPlant((p) => (p === k ? null : k));
              else setPlace((p) => (p.includes(k) ? p.filter((x) => x !== k) : [...p.slice(-1), k]));
            }}
          />
          <RebuildCta gen={gen} onPress={() => void refineDone(step)} />
        </>
      ) : null}

      {step === 'phrase' ? (
        <>
          <View style={styles.header}>
            <Text style={styles.headLeft}>Уточнить</Text>
            <Pressable onPress={() => nav.goBack()} hitSlop={8} style={styles.headBtn} accessibilityRole="button">
              <Text style={styles.headRight}>Пропустить</Text>
            </Pressable>
          </View>
          <Text style={styles.title} accessibilityRole="header">
            Если одной фразой
          </Text>
          <Text style={styles.body}>Нейросеть добавит это в коллаж.</Text>
          <TextInput
            value={phrase}
            onChangeText={(t) => setPhrase(t.slice(0, PHRASE_MAX))}
            maxLength={PHRASE_MAX}
            multiline
            autoFocus
            placeholder="Предмет, место, запах, звук…"
            placeholderTextColor={MUTED}
            style={styles.phrase}
            accessibilityLabel="Своя фраза"
          />
          <Text style={styles.counter}>
            {phrase.length} / {PHRASE_MAX}
          </Text>
          <Text style={styles.hint}>
            Одна ассоциация, которая точно твоя, до 60 знаков. Без личного: Нить и коллаж видят только слова про стиль.
          </Text>
          {/* Без распорки: клавиатура открыта, кнопка должна остаться над ней. */}
          <RebuildCta gen={gen} disabled={!phrase.trim()} onPress={() => void refineDone('phrase')} />
        </>
      ) : null}
    </View>
  );
}

/** «Пересобрать» в «Уточнить» с остатком над кнопкой; на нуле или без коллажа — «Сохранить». */
function RebuildCta({
  gen,
  onPress,
  disabled = false,
}: {
  gen: { left: number | null; next: string | null } | null;
  onPress: () => void;
  disabled?: boolean;
}) {
  const can = gen?.left != null && gen.left > 0;
  const line = gen?.left != null ? rebuildsLine(gen.left, gen.next) : null;
  return (
    <View style={styles.rebuild}>
      {line ? <Text style={styles.rebuildLine}>{line}</Text> : null}
      <Pressable
        onPress={onPress}
        disabled={disabled}
        accessibilityRole="button"
        accessibilityState={{ disabled }}
        style={[styles.cta, styles.ctaFlat, disabled && styles.ctaOff]}
      >
        <Text style={styles.ctaText}>{can ? 'Пересобрать' : 'Сохранить'}</Text>
      </Pressable>
    </View>
  );
}

/** Размытые пятна её палитры на бумаге досок (холст v77): растут с ответами. Без нативного блюра —
 *  радиальным градиентом, мягкий край без ступеней (сверка с холстом 21.10). */
function PaperSpots({ colors }: { colors: string[] }) {
  const spots = colors.slice(0, 3);
  // Холст: круг 300 с размытием 70 и прозрачностью .42 — здесь то же одним радиальным градиентом
  // на 420 (круг плюс ореол размытия), без ступеней от стопки полупрозрачных дисков.
  const places = [
    { left: -170, top: -40 },
    { right: -180, top: -140 },
    { left: -20, bottom: -220 },
  ];
  return (
    <View style={StyleSheet.absoluteFill} pointerEvents="none">
      {/* Пятно места перетекает в новый цвет, а не подменяется мгновенно. */}
      {spots.map((hex, i) => (
        <Animated.View
          key={`${i}:${hex}`}
          entering={FadeIn.duration(600).reduceMotion(ReduceMotion.System)}
          exiting={FadeOut.duration(600).reduceMotion(ReduceMotion.System)}
          style={[
            styles.spot,
            places[i],
            {
              experimental_backgroundImage: `radial-gradient(circle closest-side, ${rgba(hex, 0.42)} 0%, ${rgba(hex, 0.3)} 40%, ${rgba(hex, 0)} 100%)`,
            },
          ]}
        />
      ))}
    </View>
  );
}

/** `#RRGGBB` → `rgba(…)`: градиенту нужна прозрачность самого цвета, а не слоя. */
function rgba(hex: string, a: number) {
  const n = /^#[0-9a-f]{6}$/i.test(hex) ? parseInt(hex.slice(1), 16) : 0x9b9590;
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

function Chips({
  options,
  selected,
  onToggle,
}: {
  options: { key: string; label: string }[];
  selected: string[];
  onToggle: (key: string) => void;
}) {
  return (
    <View style={styles.chips}>
      {options.map((o) => {
        const on = selected.includes(o.key);
        return (
          <Pressable
            key={o.key}
            onPress={() => onToggle(o.key)}
            accessibilityRole="checkbox"
            accessibilityState={{ checked: on }}
            style={[styles.chip, on && styles.chipOn]}
          >
            <Text style={[styles.chipText, on && styles.chipOnText]}>{o.label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

/** Веер образцов: тап вытягивает цвет вверх (до трёх). Те же 16 образцов, что у сервера. */
function PictureGrid({
  options,
  selected,
  onToggle,
}: {
  options: StyleOption[];
  selected: string[];
  onToggle: (key: string) => void;
}) {
  return (
    <ScrollView style={styles.flex} contentContainerStyle={styles.grid} showsVerticalScrollIndicator={false}>
      {options.map((o) => {
        const on = selected.includes(o.key);
        return (
          <Pressable
            key={o.key}
            onPress={() => onToggle(o.key)}
            accessibilityRole="checkbox"
            accessibilityState={{ checked: on }}
            accessibilityLabel={o.label}
            style={styles.gridCell}
          >
            <View style={styles.gridPic}>
              {o.img ? <Img uri={apiUrl(o.img)} style={styles.gridImg} contentFit="cover" /> : null}
              {/* Рамка — слоем поверх: рамка самого блока сжимала фото, и оно дёргалось (21.10). */}
              {on ? <View style={styles.gridRing} pointerEvents="none" /> : null}
              {on ? (
                <View style={styles.gridCheck}>
                  <Ionicons name="checkmark" size={14} color="#ffffff" />
                </View>
              ) : null}
            </View>
            <Text style={[styles.gridLabel, on && styles.gridLabelOn]} numberOfLines={2}>
              {o.label}
            </Text>
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: PAPER, paddingHorizontal: 24 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  centerText: { marginTop: 12, textAlign: 'center' },
  flex: { flex: 1 },
  header: { minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  headLeft: { fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: MUTED },
  headBtn: { minHeight: 44, minWidth: 44, justifyContent: 'center', alignItems: 'flex-end' },
  headBtnLeft: { minHeight: 44, minWidth: 44, justifyContent: 'center', alignItems: 'flex-start' },
  ctaWide: { alignSelf: 'stretch', marginTop: 24 },
  headRight: { fontFamily: font.semibold, fontSize: 15, color: MUTED },
  title: { marginTop: 12, fontFamily: font.display, fontSize: 26, lineHeight: 30, letterSpacing: -0.5, color: INK },
  body: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: MUTED },
  deck: { flex: 1, marginTop: 14 },
  spot: { position: 'absolute', width: 420, height: 420 },
  list: { paddingTop: 14, paddingBottom: 8 },
  // Холст `MoodStatus`: линия только между строками.
  statusRow: { flexDirection: 'row', gap: 12, paddingVertical: 10, alignItems: 'center' },
  statusRowSep: { borderTopWidth: 1, borderTopColor: LINE },
  statusThumb: { width: 60, height: 90, borderRadius: 10 },
  statusTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: INK },
  segment: { marginTop: 8, flexDirection: 'row', gap: 2, padding: 3, borderRadius: 12, backgroundColor: '#ece0e5' },
  segItem: { flex: 1, height: 36, borderRadius: 10, alignItems: 'center', justifyContent: 'center' },
  segOn: { backgroundColor: INK },
  segText: { fontFamily: font.semibold, fontSize: 13, color: INK },
  segOnText: { color: '#fdf7f9' },
  subRow: { marginTop: 18, flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between' },
  subTitle: { fontFamily: font.bold, fontSize: 17, lineHeight: 22, color: INK },
  subCount: { fontFamily: font.semibold, fontSize: 13, color: MUTED },
  subGap: { marginTop: 20 },
  chips: { marginTop: 10, flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    minHeight: 40,
    paddingHorizontal: 14,
    borderRadius: 13,
    borderWidth: 1,
    borderColor: LINE,
    backgroundColor: '#fdf7f9',
    justifyContent: 'center',
  },
  chipOn: { backgroundColor: DARK, borderColor: DARK },
  chipText: { fontFamily: font.semibold, fontSize: 14, color: INK },
  chipOnText: { color: '#fdf7f9' },
  grid: { paddingTop: 14, flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', rowGap: 14 },
  gridCell: { width: '31%', alignItems: 'center', gap: 6 },
  gridPic: { width: '100%', aspectRatio: 1, borderRadius: 16, overflow: 'hidden', backgroundColor: '#ece0e5' },
  gridRing: { ...StyleSheet.absoluteFill, borderRadius: 16, borderWidth: 2.5, borderColor: '#9b3a57' },
  gridImg: { width: '100%', height: '100%' },
  gridCheck: {
    position: 'absolute',
    top: 6,
    right: 6,
    width: 22,
    height: 22,
    borderRadius: 11,
    backgroundColor: INK,
    alignItems: 'center',
    justifyContent: 'center',
  },
  gridLabel: { fontFamily: font.medium, fontSize: 13, lineHeight: 16, color: INK, textAlign: 'center' },
  gridLabelOn: { fontFamily: font.bold },
  cta: {
    marginTop: 12,
    height: 56,
    borderRadius: 13,
    backgroundColor: DARK,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ctaText: { fontFamily: font.semibold, fontSize: 16, color: '#ffffff' },
  ctaQuiet: { backgroundColor: '#ece0e5' },
  ctaQuietText: { color: MUTED },
  ctaFlat: { marginTop: 0 },
  ctaOff: { opacity: 0.45 },
  // «Уточнить» коллажа (волна 5, холст `MoodPhrase`): остаток над кнопкой, фраза до 60 знаков.
  rebuild: { marginTop: 12 },
  rebuildLine: { marginBottom: 8, textAlign: 'center', fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: MUTED },
  phrase: {
    marginTop: 16,
    minHeight: 120,
    paddingHorizontal: 16,
    paddingTop: 14,
    paddingBottom: 14,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: LINE,
    backgroundColor: '#fdf7f9',
    fontFamily: font.regular,
    fontSize: 16,
    lineHeight: 22,
    color: INK,
    textAlignVertical: 'top',
  },
  counter: { alignSelf: 'flex-end', marginTop: 4, fontFamily: font.regular, fontSize: 12, color: MUTED },
  hint: { marginTop: 6, marginHorizontal: 4, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: MUTED },
});
