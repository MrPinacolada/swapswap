import { Ionicons } from '@expo/vector-icons';
import { Image } from 'expo-image';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useEffect, useRef, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import type { LayoutChangeEvent } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { KidsBackdrop, KidsWordmark } from '../../components/kids/KidsIdentity';
import { AnimatedNumber } from '../../components/points/AnimatedNumber';
import { Button } from '../../components/ui/Button';
import { WARDROBE_ENABLED } from '../../lib/wardrobe';
import type { RootStackParamList } from '../../navigation/types';
import { useOnboarding } from '../../store/onboarding';
import { color, dur, easeOut, font, radius, shadow, space } from '../../theme';

type Props = NativeStackScreenProps<RootStackParamList, 'Onboarding'>;

/**
 * Порядок = порядок знакомства: механика баллов → как забрать вещь → второй слой → гардероб.
 *
 * Гардероб входит в набор ТОЛЬКО когда фича собрана в бандл. Обещать в онбординге раздел,
 * которого нет в профиле, — худший вид вранья: оно встречает человека на первом же экране,
 * до того как он увидел хоть одну вещь.
 */
const BASE_SLIDES = ['points', 'take', 'kids'] as const;
type SlideKey = (typeof BASE_SLIDES)[number] | 'wardrobe';
const SLIDES: SlideKey[] = WARDROBE_ENABLED ? [...BASE_SLIDES, 'wardrobe'] : [...BASE_SLIDES];

const EASE = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);

/** Owner-supplied copy (2026-07-25). The wallet card mirrors the landing PointsSection: an
 * ILLUSTRATIVE ledger (give ⇄ take), not the viewer's real balance — the example rows make that
 * self-evident, and «20 дарим на старте» states the real signup bonus (D-01, alpha=20).
 *
 * ⚠️ Число ЗАХАРДКОЖЕНО и обязано совпадать с `signup_bonus_points` в backend/app/core/config.py.
 * Оно уже расходилось: конфиг ушёл с 30 на 20 (owner-directed, коммит e782751), а этот экран,
 * лендинг и ToS остались на старых числах — приложение обещало новичку 30, начислялось 20
 * (owner заметил 2026-07-31). Значение env-overridable (SIGNUP_BONUS_POINTS), то есть способно
 * разъехаться и без деплоя. При следующей правке бонуса пройти по всем четырём поверхностям. */
const LEDGER = [
  { label: 'Бонус за старт', amount: 20, kind: 'give' as const },
  { label: 'Отдала пальто', amount: 15, kind: 'give' as const },
  { label: 'Взяла кофту', amount: -7, kind: 'take' as const },
];
const BALANCE = LEDGER.reduce((s, r) => s + r.amount, 0); // 28

const RULES = [
  'Отдала вещь — получила баллы',
  'Взяла вещь — списались баллы',
  'Начисление и списание происходят по факту встречи и передачи',
];

/** The landing's «твой баланс» wallet — a slice of the app's balance screen that shows the
 * give ⇄ take mechanic with round example numbers. */
function WalletCard() {
  return (
    <View style={styles.wallet}>
      <View style={styles.walletHead}>
        <Text style={styles.walletBrand}>SWAP</Text>
        <View style={styles.walletChip}>
          <Text style={styles.walletChipText}>твой баланс</Text>
        </View>
      </View>
      <View style={styles.walletBalance}>
        <AnimatedNumber value={BALANCE} style={styles.walletNum} />
        <Text style={styles.walletUnit}>баллов{'\n'}активности</Text>
      </View>
      <View style={styles.ledger}>
        {LEDGER.map((l) => (
          <View key={l.label} style={styles.lrow}>
            <Text style={styles.lLabel}>{l.label}</Text>
            <View style={[styles.amt, l.kind === 'give' ? styles.amtGive : styles.amtTake]}>
              <Text
                style={[
                  styles.amtText,
                  l.kind === 'give' ? styles.amtTextGive : styles.amtTextTake,
                ]}
              >
                {l.amount > 0 ? `+${l.amount}` : l.amount}
              </Text>
            </View>
          </View>
        ))}
      </View>
      <Text style={styles.walletFoot}>
        <Text style={styles.walletFootBold}>20</Text> дарим на старте, первую вещь берёшь сразу
      </Text>
    </View>
  );
}

/** One step of the «как забрать» flow. Colored sign teaches the system: розовый = действие к вещи. */
function Step({ index, title }: { index: number; title: string }) {
  return (
    <View style={styles.step}>
      <View style={styles.stepNum}>
        <Text style={styles.stepNumText}>{index}</Text>
      </View>
      <Text style={styles.stepText}>{title}</Text>
    </View>
  );
}

/** Dots; the active one stretches into a pill (movement = progress, not a third state). */
function ProgressDots({ page, total }: { page: number; total: number }) {
  return (
    <View
      style={styles.dots}
      accessibilityRole="progressbar"
      accessibilityValue={{ min: 1, max: total, now: page + 1 }}
    >
      {Array.from({ length: total }, (_, i) => (
        <View key={i} style={[styles.dot, page === i && styles.dotActive]} />
      ))}
    </View>
  );
}

/**
 * Само-показывающийся макет шапки ленты: заголовок перекидывается «Лента» ⇄ вордмарк, фон
 * проявляется вместе с ним.
 *
 * Слой Kids прячется за шевроном у заголовка — вход тихий сознательно (D-58: сегмент в шапке
 * owner завернул как «слишком бросается в глаза»). Ровно поэтому о слое надо СКАЗАТЬ: тихий
 * вход не рекламирует себя, и без подсказки человек живёт во взрослой ленте, не подозревая,
 * что детская есть. Показать переключение дешевле, чем описать словами: тут и сам элемент,
 * который потом искать глазами, и результат нажатия.
 *
 * Ширина заголовка меряется по факту (onLayout) и анимируется — иначе шеврон либо прыгает,
 * либо висит в пустоте на пол-строки от короткого слова «Лента».
 */
const PEEK_FLIP_MS = 2400;

function KidsPeek() {
  const reduced = useReducedMotion();
  const [flip, setFlip] = useState(false);
  const [wPlain, setWPlain] = useState(0);
  const [wKids, setWKids] = useState(0);
  const t = useSharedValue(0);
  // Под reduce-motion петля не заводится вовсе, и макет замирает в ДЕТСКОМ состоянии: оно и есть
  // то новое, о чём слайд рассказывает. Мигать состояниями без перехода (withTiming под
  // ReduceMotion.System прыгает в конечное значение) было бы хуже, чем не двигаться совсем.
  const kids = reduced || flip;

  useEffect(() => {
    if (reduced) return;
    const id = setInterval(() => setFlip((v) => !v), PEEK_FLIP_MS);
    return () => clearInterval(id);
  }, [reduced]);

  useEffect(() => {
    t.value = withTiming(kids ? 1 : 0, {
      duration: reduced ? 0 : dur.d3,
      easing: EASE,
    });
  }, [kids, reduced, t]);

  const plainStyle = useAnimatedStyle(() => ({ opacity: 1 - t.value }));
  const kidsStyle = useAnimatedStyle(() => ({ opacity: t.value }));
  // Пока замеров нет, ширина 0 — заголовки лежат абсолютом и видны в любом случае, поедет
  // только шеврон, и ровно один раз, на первом кадре.
  const boxStyle = useAnimatedStyle(() => ({
    width: wPlain + (wKids - wPlain) * t.value,
  }));

  const onPlain = (e: LayoutChangeEvent) => setWPlain(e.nativeEvent.layout.width);
  const onKids = (e: LayoutChangeEvent) => setWKids(e.nativeEvent.layout.width);

  return (
    <View
      style={styles.peek}
      accessible
      accessibilityLabel="Заголовок ленты переключается на SWAP Kids"
    >
      <KidsBackdrop active={kids} />
      <View style={styles.peekBar}>
        {/* Распорка держит место под заголовок, шеврон едет за её шириной. Сами заголовки лежат
            абсолютом поверх ВСЕЙ строки, а не внутри распорки: внутри Yoga мерила бы их по её
            ширине, и вордмарк ужимался бы в «S…». */}
        <Animated.View style={[styles.peekSpacer, boxStyle]} />
        <Ionicons name="chevron-down" size={18} color={color.ink} />
        <Animated.Text style={[styles.peekPlain, plainStyle]} onLayout={onPlain} numberOfLines={1}>
          Лента
        </Animated.Text>
        <Animated.View style={[styles.peekAbs, kidsStyle]} onLayout={onKids}>
          <KidsWordmark size={19} />
        </Animated.View>
      </View>
      {/* Намёк на карточку ленты — чтобы полоска читалась как шапка ЭКРАНА, а не как чип.
          Роз-пилюля с баллами — единственная деталь, которую тут стоит нарисовать целиком: без
          неё серый прямоугольник читается как скелет загрузки, то есть как поломка. */}
      <View style={styles.peekCard}>
        <View style={styles.peekPhoto}>
          <View style={styles.peekPoints}>
            <Text style={styles.peekPointsText}>7</Text>
          </View>
        </View>
        <View style={styles.peekLine} />
        <View style={[styles.peekLine, styles.peekLineShort]} />
      </View>
    </View>
  );
}

/**
 * Снимок настоящего экрана «Гардероб» (owner 2026-08-06: «возьми то, что у нас сейчас в
 * гардеробе», «просто картинку»).
 *
 * До этого тут были две попытки нарисовать гардероб своими руками — пара кадров «до/после» и
 * анимированный макет сцены. Обе владелец завернул: собственная реконструкция интерфейса всегда
 * чуть-чуть не он, и это «чуть-чуть» видно. Снимок живого экрана такого зазора не имеет.
 *
 * ⚠️ Кадр стареет вместе с интерфейсом. Меняешь плитки, чипы или шапку гардероба — перезаснимай
 * `wardrobe-shot@3x.jpg` (экран: Профиль → Гардероб; кадрировать от карточки «Образы» до нижней
 * подписи первого ряда).
 */
const WARDROBE_SHOT = require('../../assets/wardrobe-shot.jpg');

/**
 * Post-auth interstitial (shown once per install, after CodeScreen + the signup bonus, before Tabs).
 * Slide 1: the points economy (give ⇄ take) with the landing's wallet ledger. Slide 2: how to take
 * a thing. Slide 3: the Kids layer exists and lives behind the feed title (D-83). Slide 4: wardrobe
 * + try-on, only when the feature is in the build. The OS back gesture is disabled at the navigator
 * (gestureEnabled: false) so it can't return to the auth flow.
 */
export function OnboardingScreen({ navigation }: Props) {
  const insets = useSafeAreaInsets();
  const [page, setPage] = useState(0);
  const scroller = useRef<ScrollView>(null);
  const markSeen = useOnboarding((s) => s.markSeen);
  const slide = SLIDES[page];
  const last = page === SLIDES.length - 1;

  const finish = () => {
    markSeen(); // RootNavigator drops the Onboarding screen and lands on the Tabs
    // B-12: Tabs now carries nested params, so name the landing tab explicitly (Feed = the home).
    navigation.replace('Tabs', { screen: 'Feed' });
  };

  const next = () => {
    setPage((p) => p + 1);
    // Слайды разной высоты, а ScrollView держит прежний офсет: со «Слайда баллов», пролистанного
    // вниз, следующий открывался бы с середины (а короткий — пустотой).
    scroller.current?.scrollTo({ y: 0, animated: false });
  };

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.topBar}>
        <ProgressDots page={page} total={SLIDES.length} />
        <Pressable onPress={finish} hitSlop={10} accessibilityRole="button" style={styles.skip}>
          <Text style={styles.skipText}>Пропустить</Text>
        </Pressable>
      </View>

      <ScrollView
        ref={scroller}
        contentContainerStyle={styles.body}
        showsVerticalScrollIndicator={false}
      >
        {slide === 'points' ? (
          <>
            <Text style={styles.heading}>Отдай, что не носишь{'\n'}Забери, что понравится</Text>
            <Text style={styles.lead}>Обмен одеждой за баллы, а не за деньги.</Text>

            <WalletCard />

            <View style={styles.rules}>
              {RULES.map((r) => (
                <Text key={r} style={styles.ruleLine}>
                  {r}
                </Text>
              ))}
            </View>

            {/* D-14: mandatory non-monetary framing (ст. 572 ГК / ToS) — owner's wording. */}
            <Text style={styles.footer}>
              Баллы нельзя купить, продать или перевести — это счёт активности, не валюта и не
              кошелёк.
            </Text>
          </>
        ) : slide === 'take' ? (
          <>
            <Text style={styles.heading}>Как забрать вещь</Text>
            <Text style={styles.lead}>
              Когда понравилась одежда из ленты: свайпни её вправо, добавь в избранное и нажми «Хочу
              забрать». Хозяйка подтвердит, что отдаёт вещь тебе, и вы договоритесь о встрече.
            </Text>

            <View style={styles.steps}>
              <Step index={1} title="Добавь в избранное" />
              <Step index={2} title="Нажми «Хочу забрать»" />
              <Step index={3} title="Договорись о встрече" />
            </View>
          </>
        ) : slide === 'kids' ? (
          <>
            <Text style={styles.heading}>Детские вещи —{'\n'}отдельная лента</Text>
            <Text style={styles.lead}>
              Одежда, обувь, игрушки и книги для детей живут в SWAP Kids. Нажми на заголовок ленты и
              выбери, какую показывать.
            </Text>

            <KidsPeek />

            {/* Главный страх мамы на этом месте — «а мне теперь два аккаунта вести?». D-83 §5.4:
                слой меняет только ленту, всё остальное общее. Сказать это прямо и сразу. */}
            <View style={styles.rules}>
              <Text style={styles.ruleLine}>Баллы, сделки и профиль — общие для обеих лент</Text>
              <Text style={styles.ruleLine}>Отдавать детское можно там же, где взрослое</Text>
            </View>
          </>
        ) : (
          <>
            <Text style={styles.heading}>Собери гардероб{'\n'}и примерь на себе</Text>
            {/* «Добавь», а не «сфотографируй»: камеры в гардеробе нет, единственный источник —
                галерея (тот же дефект копирайта, что был на кнопке пустого экрана). */}
            <Text style={styles.lead}>
              Добавь свою одежду, составь образ и увидишь его на своём фото.
            </Text>

            <View style={styles.shotFrame}>
              <Image
                source={WARDROBE_SHOT}
                style={styles.shot}
                contentFit="cover"
                accessible
                accessibilityRole="image"
                accessibilityLabel="Экран «Гардероб»: вещи с убранным фоном и собранные образы"
              />
            </View>

            {/* ⚠️ «Первая примерка бесплатно» — это `wardrobe_tryon_free_looks` из
                backend/app/core/config.py (сейчас 1, owner-подтверждено 2026-07-30). Число
                env-overridable: меняя квоту, пройти и по этой строке. Ровно так уже разъезжался
                стартовый бонус — см. предупреждение над LEDGER. */}
            <View style={styles.steps}>
              <Step index={1} title="Добавь вещи из галереи — гардероб в нижней панели" />
              <Step index={2} title="Собери образ: верх и низ или платье" />
              <Step index={3} title="Примерь его на себе — первая примерка бесплатно" />
            </View>

            <Text style={styles.footer}>
              Вещь из ленты тоже кладётся в гардероб — примерить её можно до встречи.
            </Text>
          </>
        )}
      </ScrollView>

      {/* Sticky CTA, safe-area padded — primary action in the thumb zone. */}
      <View style={[styles.cta, { paddingBottom: insets.bottom + space.md }]}>
        <Button label={last ? 'Начать' : 'Дальше'} onPress={last ? finish : next} />
      </View>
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
    paddingTop: space.md,
  },
  dots: { flexDirection: 'row', gap: 6, alignItems: 'center' },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: color.line },
  dotActive: { width: 22, backgroundColor: color.primaryDeep },
  skip: { minHeight: 44, justifyContent: 'center', paddingLeft: 12 },
  skipText: { fontFamily: font.medium, fontSize: 15, color: color.muted },

  body: {
    paddingHorizontal: space.gutter,
    paddingTop: space.lg,
    paddingBottom: space.xl,
    gap: 16,
  },
  heading: {
    fontFamily: font.display,
    fontSize: 28,
    lineHeight: 33,
    letterSpacing: -0.8,
    color: color.ink,
  },
  lead: {
    fontFamily: font.regular,
    fontSize: 16,
    lineHeight: 24,
    color: color.muted,
    maxWidth: 360,
  },

  // ── Wallet card (mirrors landing PointsSection) ──
  wallet: {
    backgroundColor: color.surface,
    borderRadius: radius.block,
    borderWidth: 1,
    borderColor: color.line,
    padding: 22,
    marginTop: 2,
  },
  walletHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  walletBrand: {
    fontFamily: font.display,
    fontSize: 18,
    letterSpacing: -0.5,
    color: color.primaryDeep,
  },
  walletChip: {
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingVertical: 5,
    paddingHorizontal: 12,
  },
  walletChipText: {
    fontFamily: font.semibold,
    fontSize: 12,
    color: color.muted,
  },
  walletBalance: {
    flexDirection: 'row',
    alignItems: 'baseline',
    gap: 10,
    marginTop: 14,
  },
  walletNum: {
    fontFamily: font.display,
    fontSize: 60,
    lineHeight: 60,
    letterSpacing: -2,
    color: color.primaryDeep,
  },
  walletUnit: {
    fontFamily: font.semibold,
    fontSize: 13,
    lineHeight: 16,
    color: color.muted,
  },
  ledger: { marginTop: 16, gap: 0 },
  lrow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
    paddingVertical: 11,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: color.line,
  },
  lLabel: { fontFamily: font.medium, fontSize: 15, color: color.ink },
  amt: { borderRadius: radius.pill, paddingVertical: 4, paddingHorizontal: 11 },
  amtGive: { backgroundColor: color.giveTint },
  amtTake: { backgroundColor: color.accentTint },
  amtText: { fontFamily: font.bold, fontSize: 14 },
  amtTextGive: { color: color.giveDeep },
  amtTextTake: { color: color.accentDeep },
  walletFoot: {
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 19,
    color: color.muted,
    marginTop: 16,
  },
  walletFootBold: { fontFamily: font.bold, color: color.accentDeep },

  // ── Rule lines (compact recap under the wallet) ──
  rules: { marginTop: 2 },
  ruleLine: {
    fontFamily: font.medium,
    fontSize: 14,
    lineHeight: 20,
    color: color.ink,
    paddingVertical: 8,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: color.line,
  },

  footer: {
    fontFamily: font.medium,
    fontSize: 13,
    lineHeight: 19,
    color: color.muted,
    marginTop: 8,
    paddingTop: 14,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: color.line,
  },

  // ── Slide «kids»: макет шапки ленты ──
  peek: {
    marginTop: 2,
    borderRadius: radius.xl,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.bg, // фон-паттерн проявляется поверх него — как на настоящем экране
    padding: 16,
    overflow: 'hidden', // без клипа паттерн вылезает за скруглённые углы
  },
  peekBar: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  // Ширина анимируется под замеры заголовков (см. KidsPeek) — шеврон едет вместе с текстом.
  peekSpacer: { height: 24 },
  peekPlain: {
    position: 'absolute',
    left: 0,
    top: 0,
    fontFamily: font.display,
    fontSize: 19,
    lineHeight: 24,
    letterSpacing: -0.55,
    color: color.ink,
  },
  peekAbs: { position: 'absolute', left: 0, top: 0 },
  peekCard: {
    marginTop: 14,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    padding: 10,
    gap: 8,
  },
  peekPhoto: {
    height: 72,
    borderRadius: radius.sm,
    backgroundColor: color.surfaceSunk,
    padding: 8,
  },
  // Уменьшенная копия пилюли со SwipeCard: та же заливка primaryDeep, тот же белый жирный текст.
  peekPoints: {
    alignSelf: 'flex-start',
    backgroundColor: color.primaryDeep,
    borderRadius: radius.pill,
    paddingVertical: 3,
    paddingHorizontal: 9,
  },
  peekPointsText: { color: color.white, fontFamily: font.bold, fontSize: 11 },
  peekLine: {
    height: 8,
    width: '62%',
    borderRadius: 4,
    backgroundColor: color.line,
  },
  peekLineShort: { width: '38%' },

  // ── Slide «wardrobe»: снимок настоящего экрана ──
  // Рамка нужна: фон снимка — тот же `color.bg`, и без границы кадр растворился бы в слайде,
  // читаясь как продолжение онбординга, а не как другой экран.
  shotFrame: {
    marginTop: 2,
    borderRadius: radius.xl,
    borderWidth: 1,
    borderColor: color.line,
    overflow: 'hidden',
    ...shadow.card,
  },
  // Пропорция кадра (1086×810) — высота считается из ширины экрана, поэтому не задаётся.
  shot: { width: '100%', aspectRatio: 1086 / 810 },

  // ── Slide 2 steps ──
  steps: { gap: 14, marginTop: 4 },
  step: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  stepNum: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepNumText: { fontFamily: font.bold, fontSize: 18, color: color.accentDeep },
  stepText: {
    flex: 1,
    fontFamily: font.semibold,
    fontSize: 16,
    color: color.ink,
  },

  cta: {
    paddingHorizontal: space.gutter,
    paddingTop: space.sm,
    backgroundColor: color.bg,
  },
});
