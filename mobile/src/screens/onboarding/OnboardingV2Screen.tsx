import { Ionicons } from '@expo/vector-icons';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { Image } from 'expo-image';
import * as Location from 'expo-location';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import {
  ActivityIndicator,
  BackHandler,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import type { ImageSourcePropType, StyleProp, ViewStyle } from 'react-native';
import Animated, {
  Extrapolation,
  interpolate,
  interpolateColor,
  runOnJS,
  useAnimatedRef,
  useAnimatedScrollHandler,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
} from 'react-native-reanimated';
import type { SharedValue } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getCities } from '../../api/geo';
import { putFeedPosition, updateDistrict, updateLocation } from '../../api/users';
import { TryOnBadge } from '../../components/feed/TryOnBadge';
import { ONBOARDING_COPY as COPY, ctaLabel, onboardingSlides } from '../../lib/onboardingV2';
import type { OnboardingSlideKey } from '../../lib/onboardingV2';
import type { RootStackParamList } from '../../navigation/types';
import { useFeedMode } from '../../store/feedMode';
import { useOnboarding } from '../../store/onboarding';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';

type Props = NativeStackScreenProps<RootStackParamList, 'Onboarding'>;

/**
 * Онбординг v2 (D-0.29, D-0.30): единый обязательный проход за `SHOP_FEED`. Макет
 * `docs/research/shop-transition-2026-09-18/15-onboarding.html`, разбор критики
 * `16-onboarding-critique.md` §1 (что уже внесено: «+9» без минуса и стартовые 20, две записки
 * без кнопок внутри картинки, «цену примерки видно заранее», «Последний шаг», «Даром» розой,
 * Golos на числах, точки чернила 25 % / на сливе белый 50 %).
 *
 * Каркас: горизонтальный пейджер со свайпом (`pagingEnabled`), каждая страница — свой
 * вертикальный ScrollView, чтобы на маленьком экране и при увеличенном шрифте контент скроллился,
 * а не наезжал на точки. Точки и «Далее» живут в общем доке под пейджером: они стоят на месте,
 * пока страницы едут. Слайд-анонс — слива во весь экран, и цвет фона, точек и кнопки едет за
 * скроллом (interpolateColor по `scrollX`), а не переключается на границе страницы.
 *
 * Уйти нельзя: жест назад из стека выключен в навигаторе, «Пропустить» нет; аппаратная стрелка
 * Android листает на слайд назад. Единственный крестик — на слайде «Твой город», и он завершает
 * онбординг так же, как выбор города. Набор слайдов фиксируется на монтировании: перечитанный
 * профиль (после выбора города `needs_city` станет false) не должен выдёргивать слайд из-под ног.
 */
const COAT: ImageSourcePropType = require('../../assets/onboarding/ob-coat.webp');
const DRESS: ImageSourcePropType = require('../../assets/onboarding/ob-dress.webp');
const SWEATER: ImageSourcePropType = require('../../assets/onboarding/ob-sweater.webp');
const TRYON: ImageSourcePropType = require('../../assets/onboarding/ob-tryon.webp');
const JEANS: ImageSourcePropType = require('../../assets/onboarding/ob-jeans.webp');

/** Боковое поле слайда (макет: 28). */
const PAGE_PAD = 28;
/** Ширина сцены иллюстрации в макете (390 − 2 × 28). На экранах уже сцена масштабируется
 * целиком, а не перекладывается: композиция веера и записок задана в её координатах. */
const VIS_W = 334;
const VIS_H = 300;
/** Точки: чернила 25 % на бумаге, белый 50 % на сливе (impeccable B: контраст неактивных). */
const INK_25 = 'rgba(39,33,40,0.25)';
const WHITE_50 = 'rgba(255,255,255,0.5)';

interface PagerRef {
  scrollX: SharedValue<number>;
  width: number;
  plumStart: boolean;
}

export function OnboardingV2Screen({ navigation }: Props) {
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const reduced = useReducedMotion();
  const showToast = useToast((s) => s.show);
  const [slides] = useState<OnboardingSlideKey[]>(() => {
    const p = useProfile.getState();
    return onboardingSlides({ existing: p.onboardingExisting, needsCity: p.onboardingNeedsCity });
  });
  const plumStart = slides[0] === 'announce';
  const [page, setPage] = useState(0);
  // Высота пейджера меряется по факту: страницы горизонтального ScrollView без явной высоты не
  // растягиваются, а вертикальный скролл внутри них должен знать свою рамку.
  const [pagerH, setPagerH] = useState(0);
  const pageSV = useSharedValue(0);
  const scrollX = useSharedValue(0);
  const scroller = useAnimatedRef<Animated.ScrollView>();
  const finished = useRef(false);

  /** Завершение: локальная отметка + POST через `store/onboardingSync`, позиция ленты `main`,
   * приземление в ленту SWAP Shop. Идемпотентно: крестик и сохранение города не должны отправить
   * человека в табы дважды. */
  const finish = useCallback(() => {
    if (finished.current) return;
    finished.current = true;
    useOnboarding.getState().completeV2(useProfile.getState().userId);
    // `setFeedPosition` пишет на сервер только на смену; у новой установки диск и так стоит на
    // `main`, пока сервер держит `free` (D-0.3) — тогда PUT шлём сами, иначе он уже ушёл.
    const feed = useFeedMode.getState();
    const alreadyMain = feed.feedPosition === 'main';
    feed.setFeedPosition('main');
    if (alreadyMain) void putFeedPosition('main').catch(() => undefined);
    navigation.replace('Tabs', { screen: 'Feed' });
  }, [navigation]);

  const goTo = useCallback(
    (p: number) => scroller.current?.scrollTo({ x: p * width, y: 0, animated: !reduced }),
    [scroller, width, reduced],
  );
  const next = useCallback(() => {
    if (page >= slides.length - 1) finish();
    else goTo(page + 1);
  }, [page, slides.length, finish, goTo]);

  // Аппаратная стрелка Android — на слайд назад (жест назад между слайдами допустим); с первого
  // слайда событие отдаём системе: уйти из онбординга внутри приложения нельзя.
  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      if (page === 0) return false;
      goTo(page - 1);
      return true;
    });
    return () => sub.remove();
  }, [page, goTo]);

  const onScroll = useAnimatedScrollHandler((e) => {
    scrollX.value = e.contentOffset.x;
    const p = Math.max(0, Math.min(slides.length - 1, Math.round(e.contentOffset.x / width)));
    if (p !== pageSV.value) {
      pageSV.value = p;
      runOnJS(setPage)(p);
    }
  });

  const pager = useMemo<PagerRef>(
    () => ({ scrollX, width, plumStart }),
    [scrollX, width, plumStart],
  );
  const rootStyle = useAnimatedStyle(() => ({
    backgroundColor: interpolateColor(
      plumStart ? interpolate(scrollX.value, [0, width], [1, 0], Extrapolation.CLAMP) : 0,
      [0, 1],
      [color.bg, color.primaryDeep],
    ),
  }));

  const cta = ctaLabel(slides, page);
  const plumNow = plumStart && page === 0;

  return (
    <Animated.View style={[styles.root, rootStyle]}>
      {/* Слива требует светлых часов и батареи; компонент стековый, на уходе стиль вернётся. */}
      <StatusBar style={plumNow ? 'light' : 'dark'} />
      <Animated.ScrollView
        ref={scroller}
        horizontal
        pagingEnabled
        bounces={false}
        overScrollMode="never"
        directionalLockEnabled
        showsHorizontalScrollIndicator={false}
        onScroll={onScroll}
        scrollEventThrottle={16}
        style={styles.pager}
        onLayout={(e) => setPagerH(Math.round(e.nativeEvent.layout.height))}
      >
        {slides.map((key) => (
          <View key={key} style={{ width, height: pagerH > 0 ? pagerH : undefined }}>
            {key === 'announce' ? (
              <AnnounceSlide top={insets.top} />
            ) : key === 'swipe' ? (
              <TextSlide top={insets.top} title={COPY.swipe.title} body={COPY.swipe.body}>
                <FanVisual />
              </TextSlide>
            ) : key === 'tryon' ? (
              <TextSlide top={insets.top} title={COPY.tryon.title} body={COPY.tryon.body}>
                <TryOnVisual />
              </TextSlide>
            ) : key === 'free' ? (
              <TextSlide top={insets.top} title={COPY.free.title} body={COPY.free.body}>
                <FreeVisual />
              </TextSlide>
            ) : key === 'points' ? (
              <TextSlide top={insets.top} title={COPY.points.title} body={COPY.points.body}>
                <LedgerVisual />
              </TextSlide>
            ) : (
              <CitySlide top={insets.top} onDone={finish} showToast={showToast} />
            )}
          </View>
        ))}
      </Animated.ScrollView>

      {/* Док: точки и главная кнопка, safe-area снизу. На слайде «Твой город» кнопки нет —
          его завершает выбор, а главная кнопка «Определить по геолокации» стоит в потоке. */}
      <View style={[styles.dock, { paddingBottom: insets.bottom + 14 }]}>
        <View
          style={styles.dots}
          accessibilityRole="progressbar"
          accessibilityValue={{ min: 1, max: slides.length, now: page + 1 }}
        >
          {slides.map((key, i) => (
            <Dot key={key} index={i} pager={pager} />
          ))}
        </View>
        {cta != null ? <Cta label={cta} onPress={next} pager={pager} /> : null}
      </View>
    </Animated.View>
  );
}

// ── Док ──────────────────────────────────────────────────────────────────────────────────────────

/** Сколько «сливы» на экране в этой точке скролла: 1 на слайде-анонсе, 0 со второго слайда. */
function plumAt(pager: PagerRef): number {
  'worklet';
  if (!pager.plumStart) return 0;
  return interpolate(pager.scrollX.value, [0, pager.width], [1, 0], Extrapolation.CLAMP);
}

/** Точка пагинации: активная растягивается в пилюлю 18×6 (движение = прогресс). Цвета едут за
 * скроллом: чернила 25 % / `primaryDeep` на бумаге, белый 50 % / `onDeep` на сливе. */
function Dot({ index, pager }: { index: number; pager: PagerRef }) {
  const style = useAnimatedStyle(() => {
    const active = 1 - Math.min(1, Math.abs(pager.scrollX.value / pager.width - index));
    const plum = plumAt(pager);
    const idle = interpolateColor(plum, [0, 1], [INK_25, WHITE_50]);
    const on = interpolateColor(plum, [0, 1], [color.primaryDeep, color.onDeep]);
    return { width: 6 + 12 * active, backgroundColor: interpolateColor(active, [0, 1], [idle, on]) };
  });
  return <Animated.View style={[styles.dot, style]} />;
}

/** «Далее» (D-0.29: одна подпись на всех слайдах): 56 pt, графит на бумаге; на сливе светлая с
 *  текстом сливой. */
function Cta({ label, onPress, pager }: { label: string; onPress: () => void; pager: PagerRef }) {
  const fill = useAnimatedStyle(() => ({
    backgroundColor: interpolateColor(plumAt(pager), [0, 1], [color.btnBg, color.onDeep]),
  }));
  const text = useAnimatedStyle(() => ({
    color: interpolateColor(plumAt(pager), [0, 1], [color.white, color.primaryDeep]),
  }));
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      style={({ pressed }) => (pressed ? styles.pressed : null)}
    >
      <Animated.View style={[styles.cta, fill]}>
        <Animated.Text style={[styles.ctaText, text]}>{label}</Animated.Text>
      </Animated.View>
    </Pressable>
  );
}

// ── Слайды ───────────────────────────────────────────────────────────────────────────────────────

/** Слайд 0, только существующим: слива во весь экран (фон даёт корень), три плиты фактов. */
function AnnounceSlide({ top }: { top: number }) {
  const facts = useProfile((s) => s.onboardingFacts);
  const rows = [
    [COPY.announce.facts.items, facts?.items ?? 0],
    [COPY.announce.facts.points, facts?.points ?? 0],
    [COPY.announce.facts.deals, facts?.deals ?? 0],
  ] as const;
  return (
    <ScrollView
      contentContainerStyle={[styles.page, { paddingTop: top + 46 }]}
      showsVerticalScrollIndicator={false}
    >
      <Text style={[styles.title, styles.onPlum]} accessibilityRole="header">
        {COPY.announce.title}
      </Text>
      <Text style={[styles.body, styles.onPlum]}>{COPY.announce.body}</Text>
      <View style={styles.facts}>
        {rows.map(([label, value]) => (
          <View key={label} style={styles.fact}>
            <Text style={styles.factLabel}>{label}</Text>
            <Text style={styles.factValue}>{value}</Text>
          </View>
        ))}
      </View>
    </ScrollView>
  );
}

/** Общий слайд: визуал сверху, заголовок Unbounded 26, абзац Golos 15 muted. */
function TextSlide({
  top,
  title,
  body,
  children,
}: {
  top: number;
  title: string;
  body: string;
  children: ReactNode;
}) {
  return (
    <ScrollView
      contentContainerStyle={[styles.page, { paddingTop: top + 34 }]}
      showsVerticalScrollIndicator={false}
    >
      <Visual>{children}</Visual>
      <Text style={styles.title} accessibilityRole="header">
        {title}
      </Text>
      <Text style={styles.body}>{body}</Text>
    </ScrollView>
  );
}

/** Сцена 334×300 в координатах макета; на узком экране масштабируется целиком. */
function Visual({ children }: { children: ReactNode }) {
  const { width } = useWindowDimensions();
  const scale = Math.min(1, (width - 2 * PAGE_PAD) / VIS_W);
  return (
    <View style={[styles.visBox, { height: VIS_H * scale }]}>
      <View style={[styles.vis, { transform: [{ scale }], transformOrigin: 'top center' }]}>
        {children}
      </View>
    </View>
  );
}

/** Полароид (D-144): фото под скруглением, подпись на белой бумаге. Ширина и наклон — снаружи. */
function Polaroid({
  source,
  label,
  title,
  sub,
  imageHeight = 190,
  imagePosition = 'center',
  style,
  overlay,
}: {
  source: ImageSourcePropType;
  label: string;
  title: string;
  sub: ReactNode;
  imageHeight?: number;
  /** Какой край кадра держать при обрезке под рамку (примерка: голову, не ноги). */
  imagePosition?: 'center' | 'top';
  style?: StyleProp<ViewStyle>;
  /** Поверх фото (пилюля «Try on»). */
  overlay?: ReactNode;
}) {
  return (
    <View style={[styles.pol, style]}>
      <View style={[styles.polImage, { height: imageHeight }]}>
        <Image
          source={source}
          style={StyleSheet.absoluteFill}
          contentFit="cover"
          contentPosition={imagePosition}
          transition={0}
          accessible
          accessibilityRole="image"
          accessibilityLabel={label}
        />
        {overlay}
      </View>
      <Text style={styles.polTitle} numberOfLines={1} maxFontSizeMultiplier={1.3}>
        {title}
      </Text>
      <View style={styles.polSubRow}>{sub}</View>
    </View>
  );
}

function Price({ price, store }: { price: string; store: string }) {
  return (
    <Text style={styles.polSub} numberOfLines={1} maxFontSizeMultiplier={1.3}>
      <Text style={styles.polPrice}>{price}</Text> · {store}
    </Text>
  );
}

/** Слайд 1: веер из трёх, верхняя карточка с сердцем, подсказка жестов под веером. */
function FanVisual() {
  const c = COPY.swipe.cards;
  return (
    <>
      <Polaroid
        style={[styles.fanSide, { left: 26, transform: [{ rotate: '-9deg' }] }]}
        source={DRESS}
        label={c.dress.title}
        title={c.dress.title}
        sub={<Price price={c.dress.price} store={c.dress.store} />}
      />
      <Polaroid
        style={[styles.fanSide, { left: 150, transform: [{ rotate: '9deg' }] }]}
        source={SWEATER}
        label={c.sweater.title}
        title={c.sweater.title}
        sub={<Price price={c.sweater.price} store={c.sweater.store} />}
      />
      <View style={styles.fanTop}>
        <Polaroid
          style={styles.polStatic}
          source={COAT}
          label={c.coat.title}
          title={c.coat.title}
          sub={<Price price={c.coat.price} store={c.coat.store} />}
        />
        <View style={styles.heart} accessible accessibilityLabel="В сохранённые">
          <Ionicons name="heart" size={22} color={color.white} />
        </View>
      </View>
      <View style={styles.fanHint}>
        <Text style={styles.fanHintText}>{COPY.swipe.hintLeft}</Text>
        <Text style={styles.fanHintText}>{COPY.swipe.hintRight}</Text>
      </View>
    </>
  );
}

/** Слайд 2: результат примерки в полароиде с пилюлей «Try on» (та же, что на карточке). Кадр
 * обрезан так, что фигура стоит левее центра: пилюля в правом верхнем углу не закрывает лицо
 * (в макете закрывала). */
function TryOnVisual() {
  return (
    <Polaroid
      style={styles.tryPol}
      source={TRYON}
      label="Результат примерки: свитер на тебе"
      title={COPY.tryon.cardTitle}
      sub={
        <Text style={styles.polSub} numberOfLines={1} maxFontSizeMultiplier={1.3}>
          {COPY.tryon.cardSub}
        </Text>
      }
      imageHeight={214}
      imagePosition="top"
      overlay={
        <View style={styles.tryBadge}>
          <TryOnBadge />
        </View>
      }
    />
  );
}

/** Слайд 3: две записки — чужие джинсы «Даром» и своё пальто с чипом «Отдаю». Кнопок внутри
 * иллюстрации нет (ux must: зелёный диск читался как настоящая кнопка). */
function FreeVisual() {
  const t = COPY.free.theirs;
  const m = COPY.free.mine;
  return (
    <>
      <Polaroid
        style={styles.freeTheirs}
        source={JEANS}
        label={t.title}
        title={t.title}
        sub={
          <Text style={styles.polSub} numberOfLines={1} maxFontSizeMultiplier={1.3}>
            <Text style={styles.polFree}>{t.tag}</Text> · {t.who}
          </Text>
        }
      />
      <Polaroid
        style={styles.freeMine}
        source={COAT}
        label={m.title}
        title={m.title}
        sub={
          <>
            <View style={styles.giveChip}>
              <Text style={styles.giveChipText} maxFontSizeMultiplier={1.3}>
                {m.chip}
              </Text>
            </View>
            <Text style={styles.polSub} numberOfLines={1} maxFontSizeMultiplier={1.3}>
              {' '}· {m.sub}
            </Text>
          </>
        }
      />
    </>
  );
}

/** Слайд 4: крупное «+9», строка «отдашь пальто» в будущем времени и стартовые 20 (D-01).
 * Минуса нет: очередь, не деньги (D-14). */
function LedgerVisual() {
  const p = COPY.points;
  return (
    <>
      <View style={styles.big}>
        <Text style={styles.bigNum} maxFontSizeMultiplier={1.2}>
          {p.big}
        </Text>
        <Text style={styles.bigSub} maxFontSizeMultiplier={1.3}>
          {p.bigSub}
        </Text>
      </View>
      <View style={[styles.row, { top: 150 }]}>
        <Image source={COAT} style={styles.rowImage} contentFit="cover" transition={0} />
        <Text style={styles.rowText} maxFontSizeMultiplier={1.3}>
          {p.giveRow}
        </Text>
        <View style={[styles.amt, styles.amtPlus]}>
          <Text style={[styles.amtText, styles.amtPlusText]} maxFontSizeMultiplier={1.3}>
            {p.giveChip}
          </Text>
        </View>
      </View>
      <View style={[styles.row, { top: 222 }]}>
        <Image source={JEANS} style={styles.rowImage} contentFit="cover" transition={0} />
        <Text style={styles.rowText} maxFontSizeMultiplier={1.3}>
          {p.startRow}
        </Text>
        <View style={[styles.amt, styles.amtNeutral]}>
          <Text style={styles.amtText} maxFontSizeMultiplier={1.3}>
            {p.startChip}
          </Text>
        </View>
      </View>
    </>
  );
}

/**
 * Слайд 5, только при `needs_city` (D-0.30): гео телефона главной кнопкой или список городов
 * как в живой шторке `GeoPicker`. Выбор завершает онбординг; отказ в системном диалоге и любая
 * ошибка оставляют на слайде со списком. Единственный слайд с крестиком — он тоже завершает.
 */
function CitySlide({
  top,
  onDone,
  showToast,
}: {
  top: number;
  onDone: () => void;
  showToast: (text: string) => void;
}) {
  const c = COPY.city;
  const [cities, setCities] = useState<string[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [geoBusy, setGeoBusy] = useState(false);

  // Список грузится один раз на монтирование; отдельная ветка отказа обязательна (как в
  // `GeoPicker`): пустой список без объяснения неотличим от «в приложении нет городов».
  const loadCities = useCallback(() => {
    getCities()
      .then(setCities)
      .catch(() => {
        setCities(null);
        setFailed(true);
      });
  }, []);
  useEffect(loadCities, [loadCities]);
  const retryCities = () => {
    setFailed(false);
    loadCities();
  };

  // Тот же поток, что `FeedScreen.onAllowGeo` (B-46): разрешение ОС → точка → бэк сам находит
  // город запуска. Точка вне нашей географии, отказ, 422 без гео-согласия, сеть — остаёмся
  // здесь: список под кнопкой и есть запасной путь (D-17).
  const onGeo = async () => {
    if (geoBusy || busy != null) return;
    setGeoBusy(true);
    try {
      const { status } = await Location.requestForegroundPermissionsAsync();
      if (status !== 'granted') return;
      const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
      const user = await updateLocation(pos.coords.latitude, pos.coords.longitude);
      if (user.district) {
        useProfile.getState().applyUser(user);
        onDone();
      } else {
        showToast(c.geoNoCity);
      }
    } catch {
      showToast(c.geoFailed);
    } finally {
      setGeoBusy(false);
    }
  };

  const pick = async (city: string) => {
    if (busy != null || geoBusy) return;
    setBusy(city);
    try {
      const user = await updateDistrict(city);
      useProfile.getState().applyUser(user);
      onDone();
    } catch (e) {
      const offline = e instanceof ApiClientError && e.status === 0;
      showToast(offline ? c.saveOffline : c.saveFailed);
    } finally {
      setBusy(null);
    }
  };

  return (
    <View style={styles.cityRoot}>
      <ScrollView
        contentContainerStyle={[styles.cityPage, { paddingTop: top + 34 }]}
        showsVerticalScrollIndicator={false}
      >
        <Text style={[styles.title, styles.cityText]} accessibilityRole="header">
          {c.title}
        </Text>
        <Text style={[styles.body, styles.cityText]}>{c.body}</Text>
        <Pressable
          onPress={onGeo}
          disabled={geoBusy}
          accessibilityRole="button"
          accessibilityLabel={c.geo}
          style={({ pressed }) => [styles.geo, pressed ? styles.pressed : null]}
        >
          {geoBusy ? (
            <ActivityIndicator color={color.white} />
          ) : (
            <>
              <Ionicons name="location-outline" size={20} color={color.white} />
              <Text style={styles.geoText} maxFontSizeMultiplier={1.3}>
                {c.geo}
              </Text>
            </>
          )}
        </Pressable>
        <Text style={styles.or}>{c.or}</Text>
        {failed ? (
          <View style={styles.state}>
            <Text style={styles.stateTitle}>{c.loadFailed}</Text>
            <Text style={styles.body}>{c.loadFailedBody}</Text>
            <Pressable onPress={retryCities} accessibilityRole="button" style={styles.retry}>
              <Text style={styles.retryText}>{c.retry}</Text>
            </Pressable>
          </View>
        ) : cities == null ? (
          <View style={styles.state}>
            <ActivityIndicator color={color.primary} />
          </View>
        ) : (
          cities.map((city, i) => (
            <Pressable
              key={city}
              onPress={() => pick(city)}
              disabled={busy != null}
              accessibilityRole="button"
              style={({ pressed }) => [
                styles.cityRow,
                i === 0 ? styles.cityRowFirst : null,
                pressed ? styles.pressed : null,
              ]}
            >
              <Text style={styles.cityRowText}>{city}</Text>
              {busy === city ? (
                <ActivityIndicator color={color.primary} />
              ) : (
                <Text style={styles.chevron}>›</Text>
              )}
            </Pressable>
          ))
        )}
      </ScrollView>
      <Pressable
        onPress={onDone}
        hitSlop={8}
        accessibilityRole="button"
        accessibilityLabel={c.close}
        style={({ pressed }) => [styles.close, { top: top + 6 }, pressed ? styles.pressed : null]}
      >
        <Text style={styles.closeText}>×</Text>
      </Pressable>
    </View>
  );
}

const POL_W = 168;

const styles = StyleSheet.create({
  root: { flex: 1 },
  pager: { flex: 1 },
  page: { paddingHorizontal: PAGE_PAD, paddingBottom: space.md, alignItems: 'center' },
  title: {
    fontFamily: font.display,
    fontSize: 26,
    lineHeight: 30,
    letterSpacing: -0.6,
    color: color.ink,
    textAlign: 'center',
    marginBottom: 10,
  },
  body: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.muted,
    textAlign: 'center',
  },
  onPlum: { color: color.onDeep },
  pressed: { opacity: 0.85 },

  // ── Док ──
  dock: { paddingHorizontal: PAGE_PAD, paddingTop: 8 },
  dots: {
    flexDirection: 'row',
    justifyContent: 'center',
    alignItems: 'center',
    gap: 6,
    height: 6,
    marginBottom: 14,
  },
  dot: { height: 6, borderRadius: 3 },
  cta: { height: 56, borderRadius: radius.btn, alignItems: 'center', justifyContent: 'center' },
  ctaText: { fontFamily: font.semibold, fontSize: 16 },

  // ── Слайд 0: факты ──
  facts: { alignSelf: 'stretch', marginTop: 22, gap: 10 },
  fact: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 12,
    paddingHorizontal: 14,
    borderRadius: radius.sm,
    backgroundColor: color.surface,
  },
  factLabel: { fontFamily: font.medium, fontSize: 15, lineHeight: 18, color: color.ink, flex: 1 },
  factValue: { fontFamily: font.bold, fontSize: 15, lineHeight: 18, color: color.ink },

  // ── Сцена ──
  visBox: { width: '100%', alignItems: 'center', marginBottom: 18 },
  vis: { width: VIS_W, height: VIS_H },
  pol: {
    position: 'absolute',
    width: POL_W,
    backgroundColor: color.white,
    borderRadius: radius.sm,
    paddingTop: 8,
    paddingHorizontal: 8,
    paddingBottom: 10,
    shadowColor: '#7c3350',
    shadowOpacity: 0.22,
    shadowRadius: 14,
    shadowOffset: { width: 0, height: 10 },
    elevation: 4,
  },
  /** Верхняя карточка веера лежит в своей обёртке (ради сердца в углу), а не абсолютом сцены. */
  polStatic: { position: 'relative' },
  polImage: { borderRadius: 8, overflow: 'hidden', backgroundColor: color.surfaceSunk },
  polTitle: {
    fontFamily: font.semibold,
    fontSize: 13,
    lineHeight: 16,
    color: color.ink,
    marginTop: 8,
    paddingHorizontal: 4,
  },
  polSubRow: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 4 },
  polSub: { fontFamily: font.medium, fontSize: 12, lineHeight: 16, color: color.muted },
  polPrice: { fontFamily: font.bold, color: color.ink },
  /** «Даром» розой бренда (impeccable P1: зелёный — только чипу «Отдаю»). */
  polFree: { fontFamily: font.bold, color: color.accentDeep },
  giveChip: {
    backgroundColor: color.giveTint,
    borderRadius: radius.pill,
    paddingVertical: 2,
    paddingHorizontal: 8,
  },
  giveChipText: { fontFamily: font.bold, fontSize: 11, lineHeight: 14, color: color.giveDeep },

  // ── Слайд 1: веер ──
  fanSide: { top: 22, opacity: 0.85 },
  fanTop: {
    position: 'absolute',
    left: 88,
    top: 0,
    width: POL_W,
    zIndex: 2,
    transform: [{ rotate: '-2deg' }],
  },
  heart: {
    position: 'absolute',
    right: -12,
    top: -12,
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: color.accent,
    alignItems: 'center',
    justifyContent: 'center',
    shadowColor: '#7c3350',
    shadowOpacity: 0.3,
    shadowRadius: 10,
    shadowOffset: { width: 0, height: 8 },
    elevation: 5,
  },
  fanHint: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: -4,
    flexDirection: 'row',
    justifyContent: 'center',
    gap: 24,
  },
  fanHintText: { fontFamily: font.semibold, fontSize: 12, lineHeight: 16, color: color.muted },

  // ── Слайд 2: примерка ──
  tryPol: { left: 82, top: 6, width: 170, transform: [{ rotate: '1.5deg' }] },
  tryBadge: { position: 'absolute', right: 8, top: 8 },

  // ── Слайд 3: записки ──
  freeTheirs: { left: 34, top: 14, transform: [{ rotate: '-6deg' }] },
  freeMine: { left: 140, top: 0, zIndex: 2, transform: [{ rotate: '5deg' }] },

  // ── Слайд 4: баллы ──
  big: { position: 'absolute', left: 0, right: 0, top: 20, alignItems: 'center' },
  bigNum: {
    fontFamily: font.display,
    fontSize: 72,
    lineHeight: 76,
    letterSpacing: -3,
    color: color.primaryDeep,
  },
  bigSub: {
    fontFamily: font.semibold,
    fontSize: 14,
    lineHeight: 18,
    color: color.muted,
    marginTop: 4,
  },
  row: {
    position: 'absolute',
    left: 18,
    right: 18,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 10,
    paddingHorizontal: 12,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    shadowColor: '#7c3350',
    shadowOpacity: 0.18,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: 8 },
    elevation: 3,
  },
  rowImage: { width: 38, height: 46, borderRadius: 8, backgroundColor: color.surfaceSunk },
  rowText: { flex: 1, fontFamily: font.medium, fontSize: 13, lineHeight: 17, color: color.ink },
  amt: { borderRadius: radius.pill, paddingVertical: 4, paddingHorizontal: 10 },
  amtPlus: { backgroundColor: color.giveTint },
  amtNeutral: { backgroundColor: color.surfaceSunk },
  amtText: { fontFamily: font.bold, fontSize: 14, lineHeight: 18, color: color.ink },
  amtPlusText: { color: color.giveDeep },

  // ── Слайд 5: город ──
  cityRoot: { flex: 1 },
  cityPage: { paddingHorizontal: 20, paddingBottom: space.md },
  cityText: { paddingHorizontal: 8 },
  geo: {
    marginTop: 24,
    height: 56,
    borderRadius: radius.btn,
    backgroundColor: color.btnBg,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
  geoText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  or: {
    fontFamily: font.medium,
    fontSize: 13,
    lineHeight: 16,
    color: color.muted,
    textAlign: 'center',
    marginTop: 14,
    marginBottom: 4,
  },
  cityRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 15,
    paddingHorizontal: 4,
    borderTopWidth: 1,
    borderTopColor: color.line,
  },
  cityRowFirst: { borderTopWidth: 0 },
  cityRowText: { fontFamily: font.semibold, fontSize: 17, lineHeight: 20, color: color.ink },
  chevron: { fontFamily: font.regular, fontSize: 22, lineHeight: 24, color: color.muted },
  state: { paddingVertical: space.xl, alignItems: 'center', gap: 6 },
  stateTitle: { fontFamily: font.semibold, fontSize: 17, color: color.ink },
  retry: { marginTop: space.sm, minHeight: 44, justifyContent: 'center', paddingHorizontal: 16 },
  retryText: { fontFamily: font.semibold, fontSize: 15, color: color.primaryDeep },
  close: {
    position: 'absolute',
    right: 16,
    width: 36,
    height: 36,
    borderRadius: 18,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
    shadowColor: '#2c2a26',
    shadowOpacity: 0.08,
    shadowRadius: 2,
    shadowOffset: { width: 0, height: 1 },
    elevation: 2,
  },
  closeText: { fontFamily: font.regular, fontSize: 22, lineHeight: 26, color: color.muted },
});
