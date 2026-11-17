/**
 * «Сегодня» SWAP 2.0 (холст: дерево «Сегодня», `Today*.dc.html`; `08-wave1-spec.md` §5).
 *
 * Она сама в образе во весь экран, «Не очень / ♥ Нравится», полоса «Что на тебе ›». Рендер — при
 * открытии, один в сутки (`POST /today`); что показать, решает сервер полем `screen`, клиент только
 * рисует. Офлайн — последний ответ из кэша (9е). Готовность примерки — сокет, опрос — страховка.
 */
import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useFocusEffect, useIsFocused, useNavigation } from '@react-navigation/native';
import { StatusBar } from 'expo-status-bar';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';

import { forgetEntryNit, readEntryNit, type EntryNit } from '../../lib/entryNit';
import {
  ActivityIndicator,
  Animated,
  Easing,
  Platform,
  Pressable,
  ScrollView,
  Share,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import Reanimated, { FadeIn, FadeOut, useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { notePushRow, openToday, reactToLook } from '../../api/today';
import { CitySheet, type CitySheetHandle } from '../../components/onboarding2/CitySheet';
import { PhotoViewer } from '../../components/ui/PhotoViewer';
import { ModelPhotoSheet, type ModelPhotoHandle } from '../../components/wardrobe/ModelPhotoSheet';
import { Img } from '../../components/ui/Img';
import { ItemCard2Sheet, type ItemCard2Handle } from '../wardrobe2/ItemCard2Sheet';
import { haptics } from '../../lib/haptics';
import { getPushPermission, registerForPush, requestPushPermission } from '../../lib/registerForPush';
import { shareImageFile } from '../../lib/nativeSharing';
import { reportLookImage } from '../../lib/reportImage';
import { track } from '../../lib/telemetry';
import {
  bumpOpenCount,
  hiddenEventIds,
  hideEvent,
  pauseWallLine,
  readCachedToday,
  wallLinePaused,
  writeCachedToday,
} from '../../lib/todayCache';
import { conditionLabel } from '../../lib/weather';
import type { RootStackParamList } from '../../navigation/types';
import { useConnectivity } from '../../store/connectivity';
import { useEvents } from '../../store/events';
import { useTab2 } from '../../store/tab2';
import { useToast } from '../../store/toast';
import { accessStamp, useAccess } from '../../store/access';
import { endingHiddenToday, hideEndingToday, accessLine, planName } from '../../lib/access';
import { ACCESS_COPY, paymentsAvailable } from '../../lib/payments';
import type { OfferTrigger } from '../../types/features';
import { color, dur, easeOut, font } from '../../theme';
import type { TodayOut } from '../../types/today';
import { onWsMessage } from '../../ws/socket';
import { RevealVideo } from '../../components/onboarding2/RevealVideo';
import { nativeVideo } from '../../lib/nativeVideo';
import { ItemsGrid } from './ItemsGrid';
import { NitAvatar } from '../../components/stylist/StylistParts';
import { TodayLookSection } from './TodayLookSection';
import { TodayNotQuiteSheet, type TodayMehReason } from './TodayNotQuiteSheet';
import { TodayReactions } from './TodayReactions';
import { STRIP_H, TodayStrip2 } from './TodayStrip2';
import { getOnboardingAlternatives } from '../../api/onboarding';
import type { OnboardingAlternative } from '../../types/onboarding';
import { openAccess as openAccessFor } from '../../lib/accessOpen';
import { askPushPrimer } from '../../lib/pushPrimer';
import { askItemParams } from '../../lib/stylist';

const EASE = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const POLL_MS = 8000;
const POLL_FOR_MS = 3 * 60_000;
/** Свой presign видео живёт 10 минут: адрес держим не дольше, потом берём новый из перечитки. */
const HERO_VIDEO_URL_MS = 8 * 60_000;

const WEEKDAYS = ['Воскресенье', 'Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота'];
const MONTHS = [
  'января',
  'февраля',
  'марта',
  'апреля',
  'мая',
  'июня',
  'июля',
  'августа',
  'сентября',
  'октября',
  'ноября',
  'декабря',
];

/** «Среда, 21 октября» из `YYYY-MM-DD` (местная дата города, считает сервер). */
export function dayTitle(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  if (!y || !m || !d) return '';
  const wd = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
  return `${WEEKDAYS[wd]}, ${d} ${MONTHS[m - 1]}`;
}

/** «15 октября» из `YYYY-MM-DD`. */
export function dayMonth(iso: string): string {
  const [, m, d] = iso.split('-').map(Number);
  return m && d ? `${d} ${MONTHS[m - 1]}` : '';
}

/** Сколько дней назад был образ из кэша (`YYYY-MM-DD`) по местной дате телефона; 0 и меньше — сегодня. */
export function cacheAgeDays(iso: string, now: Date = new Date()): number {
  const [y, m, d] = iso.split('-').map(Number);
  if (!y || !m || !d) return 0;
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((today - Date.UTC(y, m - 1, d)) / 86_400_000);
}

/** «+6°», «0°», «−3°». */
function tempText(c: number): string {
  const t = Math.round(c);
  return `${t > 0 ? '+' : t < 0 ? '−' : ''}${Math.abs(t)}°`;
}

/** «Казань · +6°, дождь»; без города — «Город не указан». */
export function placeLine(out: Pick<TodayOut, 'city' | 'weather'>): string {
  if (!out.city) return 'Город не указан';
  if (!out.weather) return out.city;
  const t = Math.round(out.weather.temp_c);
  const temp = `${t > 0 ? '+' : ''}${t}°`;
  const cond = conditionLabel(out.weather.condition);
  return `${out.city} · ${cond ? `${temp}, ${cond}` : temp}`;
}

/** Пауза между «Нравится» и вопросом про утренний пуш: образ успевает проявиться. */
const PRIMER_AFTER_LIKE_MS = 1800;

export function TodayScreen() {
  // «Сегодня» всегда тёмное: светлые часы, пока вкладка на экране (компонент стековый, на уходе
  // стиль вернётся; вкладки остаются смонтированными, поэтому только при фокусе).
  const focused = useIsFocused();
  const activeEvents = useEvents((s) => s.active);
  const refreshEvents = useEvents((s) => s.refresh);
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const insets = useSafeAreaInsets();
  const { height: winH } = useWindowDimensions();
  const reduce = useReducedMotion();
  const [entryNit, setEntryNit] = useState<EntryNit | null>(null);
  const showToast = useToast((s) => s.show);
  const [data, setData] = useState<TodayOut | null>(null);
  const [offline, setOffline] = useState(false);
  const [failed, setFailed] = useState(false);
  const [reaction, setReaction] = useState<'like' | 'meh' | null>(null);
  const [reasons, setReasons] = useState<TodayMehReason[]>([]);
  const [pushRowOn, setPushRowOn] = useState(false);
  const [hintClosed, setHintClosed] = useState(false);
  // Волна 6: доступ на 30 дней — кнопка на стене, плашка конца срока, «доступ закончился».
  const access = useAccess((s) => s.features);
  const [endingHidden, setEndingHidden] = useState(true);
  useEffect(() => {
    void endingHiddenToday().then(setEndingHidden);
  }, []);
  const [wallLineOff, setWallLineOff] = useState(true);
  // Высота нижнего блока: сетка вещей не должна уходить под текст (impeccable 19.10).
  const [sectionH, setSectionH] = useState(0);
  const [mehChips, setMehChips] = useState(true);
  const [sharing, setSharing] = useState(false);
  const [mehAlts, setMehAlts] = useState<OnboardingAlternative[] | null>(null);
  const [viewerUrl, setViewerUrl] = useState<string | null>(null);
  const [pageH, setPageH] = useState(0);
  const [compact, setCompact] = useState(false);

  // 8а: сочетания из отмеченного для полосы «Другое сочетание ›».
  const firstMeh = data?.screen === 'first_day_meh';
  useEffect(() => {
    if (!firstMeh || mehAlts != null) return;
    getOnboardingAlternatives()
      .then(setMehAlts)
      .catch(() => setMehAlts([]));
  }, [firstMeh, mehAlts]);

  // «Поделиться образом» на 8 (холст `TodayNew`, README v40). Без новых пакетов: на iOS кадр уходит
  // в системную шторку картинкой (base64 в `url`), на Android `Share` умеет только текст.
  const shareLook = useCallback(
    async (url: string) => {
      if (sharing) return;
      setSharing(true);
      try {
        // Новая сборка: картинкой на обеих платформах (`expo-sharing`). Старые линии — как раньше.
        if (await shareImageFile(url, 'Поделиться образом')) return;
        if (Platform.OS === 'ios') {
          const blob = await (await fetch(url)).blob();
          const dataUrl = await new Promise<string>((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result));
            reader.onerror = () => reject(new Error('read'));
            reader.readAsDataURL(blob);
          });
          await Share.share({ url: dataUrl });
        } else {
          await Share.share({ message: 'Мой первый образ в SWAP · swapswap.ru' });
        }
      } catch {
        showToast('Не получилось поделиться. Попробуй ещё раз.');
      } finally {
        setSharing(false);
      }
    },
    [sharing, showToast],
  );

  const scrollRef = useRef<ScrollView>(null);
  const mehSheet = useRef<BottomSheetModal>(null);
  const itemSheet = useRef<ItemCard2Handle>(null);
  const photoSheet = useRef<ModelPhotoHandle>(null);
  const citySheet = useRef<CitySheetHandle>(null);
  // Время монтирования ставит эффект: в рендере `Date.now()` нечист (react-hooks/purity).
  const shownAt = useRef(0);
  useEffect(() => {
    shownAt.current = Date.now();
  }, []);
  const trackedLook = useRef<number | null>(null);
  const pushRowNoted = useRef(false);
  const pollSince = useRef(0);

  const [zoom] = useState(() => new Animated.Value(1));
  const [ask] = useState(() => new Animated.Value(1));

  // Своя плашка «Нет связи · показываю…» вместо общего чипа: две плашки об одном (20.10).
  useEffect(() => {
    if (!offline || !focused) return;
    useConnectivity.setState({ chipMuted: true });
    return () => useConnectivity.setState({ chipMuted: false });
  }, [offline, focused]);

  /** `quiet` — опрос во время примерки: без события открытия и без проявления (L-3). */
  const load = useCallback(async (quiet = false) => {
    try {
      const out = await openToday();
      setData(out);
      setOffline(false);
      setFailed(false);
      setReaction(out.look?.reaction ?? null);
      setPushRowOn(out.push_row);
      if (out.screen === 'wall') setWallLineOff(await wallLinePaused());
      writeCachedToday(out);
      if (out.reveal) {
        // Первое открытие дня с готовым кадром: проявление 600 мс, кнопки через 400 мс. И на тихой
        // загрузке тоже: кадр чаще всего приезжает по сокету или опросу (tester 19.10 LOW).
        zoom.setValue(reduce ? 1 : 1.04);
        ask.setValue(0);
        Animated.parallel([
          Animated.timing(zoom, { toValue: 1, duration: 600, easing: EASE, useNativeDriver: true }),
          Animated.sequence([
            Animated.delay(400),
            Animated.timing(ask, { toValue: 1, duration: 320, easing: EASE, useNativeDriver: true }),
          ]),
        ]).start();
      }
      if (quiet) return;
      const n = await bumpOpenCount(out.date);
      track('client:today_open', { open_count: Math.min(n, 1000), cached: false, source: out.source });
      if (out.screen === 'wall') {
        track('client:wall_shown', {
          trigger: 'openings',
          open_count: Math.min(n, 1000),
          plan: 'free',
          zero_liked: out.wall?.hero_kind !== 'liked',
        });
      }
    } catch {
      const cached = await readCachedToday();
      if (cached) {
        setData(cached);
        setOffline(true);
        track('client:today_open', { open_count: 1, cached: true, source: cached.source });
      } else {
        setFailed(true);
      }
    }
  }, [ask, reduce, zoom]);

  useFocusEffect(
    useCallback(() => {
      shownAt.current = Date.now();
      void load();
      void useAccess.getState().refresh();
      // 9з: «Сегодня» — главная вкладка 2.0, ленты Даром с её `EventBanner` больше нет. Отсюда же
      // встаёт в очередь первый полноэкранный анонс (`EventAnnouncementHost`), как раньше с ленты.
      void refreshEvents(true);
      // Вход 3 (холст В8): первый ответ Нити по мудборду строкой у поля, до первого нажатия.
      void readEntryNit().then(setEntryNit);
    }, [load, refreshEvents]),
  );

  // Доступ сменился, пока экран открыт (оплата в боте на iOS: ушла в Telegram отсюда же и
  // вернулась, фокус не терялся) — перечитать: иначе стена висела до следующего захода (C16).
  const stamp = accessStamp(access);
  const lastStamp = useRef(stamp);
  useEffect(() => {
    const prev = lastStamp.current;
    lastStamp.current = stamp;
    if (prev && stamp && prev !== stamp) void load(true);
  }, [stamp, load]);

  // 9з: строка анонса в «В образе»; крестик прячет его на этом устройстве.
  const [hiddenEvents, setHiddenEvents] = useState<number[]>([]);
  useEffect(() => {
    void hiddenEventIds().then(setHiddenEvents);
  }, []);
  const event = activeEvents.find((e) => !hiddenEvents.includes(e.id)) ?? null;

  const look = data?.look ?? null;
  const lookId = look?.look.id ?? null;
  const pending = look?.tryon === 'pending';

  // Есть готовое видео у образа — играет всегда и по кругу, у любого образа (владелец 04.11; было:
  // только образ недели и один раз). Адрес держим между перечитками: presign новый на каждой, и
  // новый адрес пересоздавал бы плеер на каждом заходе на вкладку. Меняем, только когда сменился
  // образ или подпись вот-вот протухнет.
  const heroVideoLive = look?.tryon === 'ready' && nativeVideo != null ? look.video_url : null;
  const [heroVideo, setHeroVideo] = useState<{ id: number; url: string } | null>(null);
  const [heroUrlStale, setHeroUrlStale] = useState(false);
  if (
    lookId != null &&
    heroVideoLive != null &&
    (heroVideo?.id !== lookId || (heroUrlStale && heroVideo.url !== heroVideoLive))
  ) {
    setHeroVideo({ id: lookId, url: heroVideoLive });
    setHeroUrlStale(false);
  }
  useEffect(() => {
    if (heroVideo == null) return undefined;
    const t = setTimeout(() => setHeroUrlStale(true), HERO_VIDEO_URL_MS);
    return () => clearTimeout(t);
  }, [heroVideo]);

  // Показ образа — один раз на образ (знаменатель доли образов дня с вещью магазина, §5.4).
  useEffect(() => {
    if (!look || offline || trackedLook.current === look.look.id) return;
    trackedLook.current = look.look.id;
    track('client:look_shown', {
      kind: look.kind,
      has_shop_slot: look.shop_slot != null,
      shop_slot: look.shop_slot?.role ?? 'none',
    });
  }, [look, offline]);

  // П4: «показана» — один раз за заход.
  useEffect(() => {
    if (!pushRowOn || pushRowNoted.current) return;
    pushRowNoted.current = true;
    void notePushRow('shown').catch(() => undefined);
  }, [pushRowOn]);

  // Примерка идёт: сокет — сигнал, опрос — страховка (не дольше 3 минут).
  useEffect(() => {
    if (!pending || lookId == null) return;
    pollSince.current = Date.now();
    const off = onWsMessage((msg) => {
      if (typeof msg.type === 'string' && msg.type.startsWith('look:tryon_') && msg.type !== 'look:tryon_step' && Number(msg.look_id) === lookId) {
        void load(true);
      }
    });
    const t = setInterval(() => {
      if (Date.now() - pollSince.current > POLL_FOR_MS) return;
      void load(true);
    }, POLL_MS);
    return () => {
      off();
      clearInterval(t);
    };
  }, [pending, lookId, load]);

  // Видео недели приходит позже кадра: воркер шлёт `look:video_ready`.
  useEffect(() => {
    if (lookId == null || look?.kind !== 'week') return undefined;
    return onWsMessage((msg) => {
      if (msg.type === 'look:video_ready' && Number(msg.look_id) === lookId) void load(true);
    });
  }, [lookId, look?.kind, load]);

  const surfaceKind = look?.kind ?? 'daily';
  const primerTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(primerTimer.current), []);

  const onLike = useCallback(async () => {
    if (lookId == null) return;
    haptics.commit();
    setReaction('like');
    track('client:look_reaction', { kind: surfaceKind, reaction: 'like', surface: 'today' });
    try {
      await reactToLook(lookId, 'like');
      // SPEC-0-1, 4.7 (G1): первая ценность получена — спрашиваем про утренний пуш. С задержкой,
      // чтобы не перебить сам момент; после «Не очень» не спрашиваем. Шторка одна на всё время
      // (`decidePrimer`); в этот заход строка «Утренний образ пушем?» молчит — два вопроса об одном.
      clearTimeout(primerTimer.current);
      primerTimer.current = setTimeout(() => {
        void askPushPrimer('today_first_like').then((shown) => {
          if (shown) setPushRowOn(false);
        });
      }, PRIMER_AFTER_LIKE_MS);
    } catch (e) {
      setReaction(null);
      showToast(
        e instanceof ApiClientError && e.code === 'looks_full'
          ? 'Шкаф образов полный. Убери один, и сохраню этот.'
          : 'Не сохранилось. Попробуй ещё раз.',
      );
    }
  }, [lookId, showToast, surfaceKind]);

  const onUndo = useCallback(async () => {
    if (lookId == null) return;
    haptics.oops();
    const prev = reaction;
    setReaction(null);
    setReasons([]);
    try {
      await reactToLook(lookId, null);
    } catch {
      setReaction(prev);
    }
  }, [lookId, reaction]);

  const onMeh = useCallback(() => {
    if (lookId == null) return;
    haptics.tick();
    setReaction('meh');
    setMehChips(true);
    track('client:look_reaction', { kind: surfaceKind, reaction: 'meh', surface: 'today' });
    void reactToLook(lookId, 'meh').catch(() => undefined);
    mehSheet.current?.present();
  }, [lookId, surfaceKind]);

  const onReasons = useCallback(
    (next: TodayMehReason[]) => {
      setReasons(next);
      if (lookId != null) void reactToLook(lookId, 'meh', next).catch(() => undefined);
    },
    [lookId],
  );

  const addOwn = useCallback(() => {
    nav.navigate('Tabs', { screen: 'Wardrobe', params: { addSeq: Date.now() } });
  }, [nav]);

  const openWardrobe = useCallback(() => {
    useTab2.getState().clearWardrobe();
    nav.navigate('Tabs', { screen: 'Wardrobe' });
  }, [nav]);

  const enableMorning = useCallback(async () => {
    setPushRowOn(false);
    void notePushRow('enabled').catch(() => undefined);
    let granted = false;
    try {
      granted = (await getPushPermission()) === 'granted';
      if (!granted) {
        granted = (await requestPushPermission()) === 'granted';
        if (granted) void registerForPush({ force: true });
      }
    } catch {
      // Разрешение ОС — не повод ронять экран: флаг утренних пушей на сервере уже стоит.
    }
    track('client:push_permission', { granted, trigger: 'today_row' });
    showToast('Утром пришлю образ');
  }, [showToast]);

  const dismissPushRow = useCallback(() => {
    setPushRowOn(false);
    void notePushRow('dismissed').catch(() => undefined);
  }, []);

  // ── Первичная загрузка и ошибка без кэша ─────────────────────────────────────────────────
  if (data == null) {
    return (
      <View style={[styles.root, styles.center]}>
        {focused ? <StatusBar style="light" /> : null}
        {failed ? (
          <>
            <Text style={styles.failTitle}>Нет связи</Text>
            <Text style={styles.failBody}>Образ соберу, как только появится сеть.</Text>
            <Pressable onPress={() => void load()} accessibilityRole="button" style={styles.glassBtn}>
              <Text style={styles.glassBtnText}>Повторить</Text>
            </Pressable>
          </>
        ) : (
          <ActivityIndicator color={color.onDeepAccent} />
        )}
      </View>
    );
  }

  const screen = data.screen;
  const items = (look?.look.items ?? []).map((li) => li.item);
  const onHer = look?.tryon === 'ready' && look.look.tryon_result_url != null && !offline;
  const offlineFrame = offline && look?.look.tryon_result_url != null;
  // Героиня из любимых — на стене бесплатной и у платной с выбранным бюджетом недели (`liked`).
  const wallHero = screen === 'wall' || screen === 'liked' ? data.wall?.hero_url ?? null : null;
  // На стене с героиней кадр — её любимый образ, а не сегодняшний: жалоба и подпись — про него.
  const heroLookId = wallHero ? data.wall?.hero_look_id ?? null : lookId;
  const heroDate = wallHero && data.wall?.hero_date ? dayMonth(data.wall.hero_date) : null;
  const heroLiked = data.wall?.hero_kind !== 'onboarding';
  // SPEC-2, шаг 5: стены у бесплатных нет; награда за новую свою вещь — на экране «из любимых».
  const canEarn = (screen === 'wall' || screen === 'liked') && data.wall?.can_earn === true;
  // Розовый каркас 8а / 8в (холст `TodayMeh`, `TodayNoPhoto`; README: «8а, 8б, 8в — один каркас: розовая
  // заливка 0–720»): образ вещами, кремовый текст, без кадра на ней.
  const rose = !offline && (screen === 'no_photo' || screen === 'first_day_meh');
  const heroUrl = rose
    ? null
    : wallHero ?? (onHer || offlineFrame ? look?.look.tryon_result_url ?? null : null);
  const flat = heroUrl == null && items.length > 0;
  const accessOn = !offline && access?.access_on === true;
  // Сверху экрана доступа — её образ на ней (бриф 3.7): героиня стены или сегодняшний кадр.
  const openAccess = (trigger: OfferTrigger) =>
    void openAccessFor(nav, { trigger, photo: heroUrl ?? look?.look.tryon_result_url ?? null });
  const endedPlan = screen === 'wall' ? access?.ended_plan ?? null : null;
  const wallCta =
    endedPlan && paymentsAvailable ? `Продлить ${planName(endedPlan)}` : ACCESS_COPY.wallCta;
  const endingRow = accessOn && access?.access_ends_soon === true && !endingHidden;

  // Нет связи: холст `TodayOffline` — «вчерашний образ». Но в кэше бывает и сегодняшний (открыла утром,
  // сеть пропала днём) или позавчерашний: называть его «вчерашним» неправда (20.10).
  const cacheAge = offline ? cacheAgeDays(data.date) : 0;
  const staleWord = cacheAge >= 2 ? 'последний' : 'вчерашний';
  const stale = offline && cacheAge >= 1;

  // Заголовок и строка состояния по экрану. В обычный день под заголовком только дата и погода
  // (владелец 26.10): «почему так» дублировало температуру и снято, оно остаётся в «Что на тебе».
  let title: string | null = 'Сегодня';
  let body: string | null = null;
  if (stale) {
    title = cacheAge >= 2 ? 'Последний образ' : 'Вчерашний образ';
    body = 'Новый соберу, как только появится сеть.';
  } else if (offline) {
    body = 'Обновлю, как только появится сеть.';
  } else if (screen === 'first_day') {
    title = 'Твой первый образ';
    body = 'Он уже в Шкафу. Завтра утром здесь будет новый образ.';
  } else if (screen === 'first_day_meh') {
    title = 'Завтра соберу другой';
    body = 'Первый образ не зашёл, это нормально. Завтра утром здесь будет новый.';
  } else if (screen === 'no_photo') {
    // «Образ собран» — только когда образ есть (tester 19.10 N-2): без вещей обещать нечего.
    // Перенос явно: на холсте (text-wrap: balance) «Не хватает тебя» — второй строкой, а RN оставлял «Не» висеть.
    title = look ? 'Образ собран.\nНе хватает тебя' : 'Сегодня';
    body = look
      ? 'Сфотографируешься, и завтра он будет на тебе.'
      : 'Сфотографируйся в полный рост, и образы будут на тебе.';
  } else if (screen === 'week') {
    title = 'На выходные';
  } else if (screen === 'liked') {
    // Бюджет «образа на ней» на неделю выбран (07 §2.3): кадр из любимых без кассы и день, когда
    // образы на ней вернутся.
    const back = data.wall?.next_at
      ? `Новые образы на тебе снова с ${dayMonth(data.wall.next_at)}.`
      : 'Новые образы на тебе в этом сроке закончились.';
    // Бесплатной (образ на её фото раз в неделю): новая своя вещь даёт ещё один на этой неделе.
    const earn = canEarn ? ' Сними свою вещь, и я примерю образ с ней на тебе уже на этой неделе.' : '';
    if (wallHero) {
      title = heroLiked ? 'Из любимых' : 'Твой первый образ';
      body = `Образ на сегодня собран вещами, он внизу. ${back}${earn}`;
    } else {
      body = `Образ вещами. ${back}${earn}`;
    }
  } else if (screen === 'wall' && wallHero) {
    // ux + impeccable 19.10: прошлый кадр под «Сегодня» без пояснения читается как сбой; первая
    // фраза связывает кадр с полосой, вторая (её прячет «Не сейчас») ведёт к бесплатному утру.
    title = heroLiked ? 'Из любимых' : 'Твой первый образ';
    body = endedPlan
      ? // E1 (3.2): первое утро после конца срока — что закончилось и что осталось.
        `Доступ ${planName(endedPlan)} закончился. Образ на сегодня собран вещами, он внизу. Шкаф и любимые на месте.`
      : `Образ на сегодня собран вещами, он внизу.${
          canEarn && !wallLineOff ? ' Сними свою вещь, и я снова примерю образ на тебе.' : ''
        }`;
  } else if (screen === 'wall') {
    // Стена без героини — не сбой: образ вещами и есть сегодняшний ответ. Без заголовка и строки
    // (владелец 26.10, вариант A): «Сегодня» повторяло вкладку и дату в шапке, кнопки встают
    // сразу под образом.
    title = null;
    body = null;
  } else if (screen === 'empty') {
    title = 'Сегодня';
    body = 'Сфотографируй свою вещь, и я соберу из неё образ.';
  } else if (pending) {
    body = `${look?.items_line ? `${look.items_line}. ` : ''}Примеряю на тебе.`;
  } else if (flat && screen !== 'no_photo_later') {
    // `why` — целая строка «Дождь и +8: пальто сверху…» (today_service.why_line), поэтому приклеиваем
    // фразой, а не через двоеточие: иначе два двоеточия подряд.
    body = `Сегодня без примерки на тебе.${look?.why ? ` ${look.why}` : ' Вот образ по вещам.'}`;
  }
  if (!offline && reaction === 'like' && (screen === 'day' || screen === 'week')) {
    body = `Завтра подберу другой.${look?.why ? ` ${look.why}` : ''}`;
  }

  const askable =
    !offline &&
    look != null &&
    !pending &&
    (screen === 'day' ||
      screen === 'week' ||
      screen === 'no_photo_later' ||
      ((screen === 'wall' || screen === 'liked') && heroUrl == null));
  // 8г (без фото, 4-й день) — с «Как тебе?», хотя на холсте только строка про фото: владелец 19.10
  // («а кнопки нравится не нравится?») — реакция нужна и образу вещами.

  // Подпись полосы.
  // 8а (холст `TodayMeh`): полоса — «Другое сочетание ›» с первым сочетанием из отмеченного; проверка
  // раньше «образа вещами» — розовый каркас 8а тоже без кадра на ней.
  const otherCombo = screen === 'first_day_meh' && !offline ? (mehAlts?.[0] ?? null) : null;
  const stripTitle = wallHero
    ? 'Образ на сегодня ›'
    : screen === 'first_day_meh'
      ? 'Другое сочетание ›'
      : (flat && !pending) || screen === 'no_photo' || screen === 'no_photo_later'
        ? 'Что в образе ›'
        : 'Что на тебе ›';
  // 9д: «собираю» — только пока вещей нет (холст `TodayLoading`, призраки); вещи уже на экране (спека 08:
  // «экран 9д сразу показывает вещи») — обычный состав.
  const stripSub = pending && items.length === 0
    ? 'собираю'
    : stale
      ? `${staleWord} образ`
      : otherCombo
        ? otherCombo.caption.charAt(0).toLowerCase() + otherCombo.caption.slice(1)
        : look?.composition ?? '';

  // Страница листается вниз к «В образе» (холст `TodayScroll`): первый экран — кадр во всю высоту,
  // под ним продолжается светлая панель полосы. Шторки больше нет (владелец 20.10).
  const hasSection = look != null && !offline && screen !== 'first_day_meh';
  // Полоса встаёт под компактную шапку, а её скруглённая кромка уходит под шапку (иначе видны тёмные углы кадра).
  const compactH = insets.top + 62;
  const toSection = () => scrollRef.current?.scrollTo({ y: Math.max(0, pageH - STRIP_H - compactH - 14), animated: true });

  return (
    <View style={styles.root} onLayout={(e) => setPageH(e.nativeEvent.layout.height)}>
      {focused ? <StatusBar style={compact ? 'dark' : 'light'} /> : null}
      <ScrollView
        ref={scrollRef}
        scrollEnabled={hasSection}
        showsVerticalScrollIndicator={false}
        scrollEventThrottle={32}
        onScroll={(e) => {
          const next = hasSection && e.nativeEvent.contentOffset.y > pageH - STRIP_H - 24 - (insets.top + 120);
          if (next !== compact) setCompact(next);
        }}
      >
      <View style={{ height: pageH || winH }}>
      {/* Кадр: на ней, вещами или пусто. Долгое нажатие на кадр — жалоба на картинку. */}
      <Pressable
        style={[StyleSheet.absoluteFill, { bottom: STRIP_H - 30 }]}
        // Тап — кадр на весь экран (владелец 20.10); долгое нажатие — жалоба, как раньше.
        onPress={heroUrl ? () => setViewerUrl(heroUrl) : undefined}
        onLongPress={heroUrl && heroLookId != null ? () => void reportLookImage(heroLookId) : undefined}
        accessibilityLabel={
          heroUrl ? (heroDate ? `Твой любимый образ, ${heroDate}` : 'Ты в образе на сегодня') : undefined
        }
        accessibilityRole={heroUrl ? 'imagebutton' : undefined}
        accessibilityHint={heroUrl ? 'Открыть на весь экран. Долгое нажатие: пожаловаться на картинку' : undefined}
      >
        {heroUrl ? (
          <Animated.View style={[StyleSheet.absoluteFill, { transform: [{ scale: zoom }] }]}>
            <Img uri={heroUrl} style={StyleSheet.absoluteFill} contentFit="cover" contentPosition={{ top: '18%' }} />
            {heroVideo != null && heroVideoLive != null && !wallHero && heroVideo.id === lookId ? (
              <RevealVideo url={heroVideo.url} />
            ) : null}
          </Animated.View>
        ) : (
          <View style={[StyleSheet.absoluteFill, rose ? styles.roseBg : styles.flatBg]}>
            {/* Виньетка холста — под плитками, а не поверх: на светлых плитках вещей затемнение
                давало грязные полосы (владелец 19.10), а фон без неё плоский. У розового — нет. */}
            {rose ? null : (
              <>
                <View pointerEvents="none" style={styles.shadeTop} />
                <View pointerEvents="none" style={[styles.shadeBottom, { bottom: 0 }]} />
              </>
            )}
            {/* Плитки — сеткой 8г и на розовом (владелец 19.10: «на 8г она была получше»), а не
                столбиком 132×92 холста `TodayNoPhoto`. */}
            {flat ? (
              <ItemsGrid
                items={items}
                style={[
                  styles.flatGrid,
                  { top: insets.top + 72, bottom: sectionH + 48 + 12 + 30 },
                  // Без заголовка (стена без кадра, вариант A 26.10) сетка доходит до кнопок.
                  title == null && styles.flatGridTall,
                ]}
              />
            ) : null}
          </View>
        )}
      </Pressable>
      {/* Затемнения поверх фото на ней. Владелец 26.10 (по кадрам для сторов): верхнее плато 0.7 на
          190 pt прятало голову и плечи, а дата с погодой ложились на лицо. Теперь сверху только
          короткий спад под статусбар, дата и погода ушли в нижний блок над заголовком, в шапке
          остались кнопки у правого края. Под вещами затемнения лежат под плитками. */}
      {heroUrl ? (
        <>
          <View pointerEvents="none" style={[styles.shadeStatus, { height: insets.top + 40 }]} />
          <View pointerEvents="none" style={[styles.shadeBottom, { bottom: STRIP_H - 30 }]} />
        </>
      ) : null}

      {/* Шапка: дата, город и погода, профиль. */}
      <View style={[styles.head, { top: insets.top + 6 }]} pointerEvents="box-none">
        {/* Дата и погода — в нижнем блоке (владелец 26.10): сверху на фото они ложились на лицо. */}
        <View style={styles.headText} />

        {/* Д2б (SPEC-0-1, шаг 3): главный вопрос спроса — на кадре, в одну строку с профилем
            (владелец 16.11). Без связи Нить не ответит. */}
        {offline ? null : (
          <Pressable
            onPress={() => nav.navigate('Stylist', { entry: 'today_ask', pick: true })}
            accessibilityRole="button"
            accessibilityLabel="Спросить Нить, с чем носить"
            style={({ pressed }) => [styles.askPill, pressed && styles.askPillPressed]}
          >
            <NitAvatar size={36} />
            <Text style={styles.askPillText}>С чем носить?</Text>
          </Pressable>
        )}

        {screen === 'first_day' && heroUrl && !offline ? (
          <Pressable
            onPress={() => void shareLook(heroUrl)}
            disabled={sharing}
            accessibilityRole="button"
            accessibilityLabel="Поделиться образом"
            style={[styles.avatar, styles.shareBtn]}
          >
            <Ionicons name="share-outline" size={22} color={color.white} />
          </Pressable>
        ) : null}
        <Pressable
          onPress={() => nav.navigate('Me')}
          accessibilityRole="button"
          accessibilityLabel="Профиль"
          style={[styles.avatar, rose && styles.avatarRose]}
        >
          <Ionicons name="person-outline" size={22} color={color.white} />
        </Pressable>
      </View>

      {offline ? (
        <View style={[styles.banner, { top: insets.top + 56 }]}>
          <Text style={styles.bannerText}>{stale ? `Нет связи · показываю ${staleWord} образ` : 'Нет связи'}</Text>
        </View>
      ) : endingRow && access ? (
        // B1 (3.2): конец срока через ≤ 3 дня, следующий не оплачен. Та же стеклянная строка, что
        // напоминание про пуши; крестик прячет до завтра.
        <View style={[styles.pushRow, { top: insets.top + 60 }]}>
          <Text style={styles.pushRowText}>{accessLine(access)}</Text>
          <Pressable onPress={() => openAccess('ending')} accessibilityRole="button" style={styles.pushRowBtn}>
            <Text style={styles.pushRowBtnText}>{ACCESS_COPY.renew}</Text>
          </Pressable>
          <Pressable
            onPress={() => {
              setEndingHidden(true);
              void hideEndingToday();
            }}
            accessibilityRole="button"
            accessibilityLabel="Скрыть до завтра"
            hitSlop={4}
            style={styles.pushRowX}
          >
            <Ionicons name="close" size={20} color="rgba(255,255,255,0.8)" />
          </Pressable>
        </View>
      ) : pushRowOn ? (
        <View style={[styles.pushRow, { top: insets.top + 60 }]}>
          <Text style={styles.pushRowText}>Утренний образ пушем?</Text>
          <Pressable onPress={() => void enableMorning()} accessibilityRole="button" style={styles.pushRowBtn}>
            <Text style={styles.pushRowBtnText}>Включить</Text>
          </Pressable>
          <Pressable
            onPress={dismissPushRow}
            accessibilityRole="button"
            accessibilityLabel="Больше не предлагать"
            hitSlop={4}
            style={styles.pushRowX}
          >
            <Ionicons name="close" size={20} color="rgba(255,255,255,0.8)" />
          </Pressable>
        </View>
      ) : null}

      {/* Нижний блок над полосой. */}
      <View
        style={[styles.section, { bottom: STRIP_H + 24 + 24 }]}
        pointerEvents="box-none"
        onLayout={(e) => setSectionH(e.nativeEvent.layout.height)}
      >
        {heroDate ? (
          <Text style={styles.kicker}>{heroLiked ? `Ты выбрала его ${heroDate}` : heroDate}</Text>
        ) : null}
        {title ? (
          <Text style={[styles.title, rose && styles.roseText]} accessibilityRole="header">
            {title}
          </Text>
        ) : null}
        {/* Дата и погода — под заголовком (владелец 26.10): сверху на фото они ложились на лицо. */}
        <Text style={[styles.body, rose && styles.roseText]}>
          {dayTitle(data.date)} · {offline ? data.city ?? '' : placeLine(data)}
        </Text>
        {body ? <Text style={[styles.body, styles.bodyNext, rose && styles.roseText]}>{body}</Text> : null}

        {pending ? (
          <View style={styles.status} accessibilityRole="text" accessibilityLiveRegion="polite">
            <View style={styles.statusDot} />
            <Text style={styles.statusText}>Примеряю образ на сегодня</Text>
          </View>
        ) : null}

        {offline ? (
          <Pressable onPress={() => void load()} accessibilityRole="button" style={[styles.glassBtn, styles.mt20]}>
            <Text style={styles.glassBtnText}>Повторить</Text>
          </Pressable>
        ) : null}

        {accessOn && screen === 'wall' && wallHero && !wallLineOff ? (
          // W1 (3.2, бриф 3.7): доступ — главная кнопка, светлая во всю ширину; «Снять свою вещь» —
          // стекло с камерой; «Не сейчас» прячет всё на 3 дня. Разный смысл — разный вид.
          <>
            <Pressable onPress={() => openAccess('wall')} accessibilityRole="button" style={styles.lightBtn}>
              <Text style={styles.lightBtnText}>{wallCta}</Text>
            </Pressable>
            <View style={[styles.wallActions, styles.mt10]}>
              {canEarn ? (
                <Pressable
                  onPress={addOwn}
                  accessibilityRole="button"
                  style={[styles.glassBtn, styles.glassRow, styles.wallBtn]}
                >
                  <Ionicons name="camera-outline" size={20} color={color.white} />
                  <Text style={styles.glassBtnText}>Снять свою вещь</Text>
                </Pressable>
              ) : (
                <View style={styles.wallBtn} />
              )}
              <Pressable
                onPress={() => {
                  pauseWallLine();
                  setWallLineOff(true);
                }}
                accessibilityRole="button"
                accessibilityHint="Спрячу на три дня"
                style={styles.notNowInline}
              >
                <Text style={styles.linkText}>Не сейчас</Text>
              </Pressable>
            </View>
          </>
        ) : !offline && canEarn && wallHero && !wallLineOff ? (
          <View style={styles.wallActions}>
            <Pressable onPress={addOwn} accessibilityRole="button" style={[styles.lightBtn, styles.wallBtn]}>
              <Ionicons name="camera-outline" size={20} color={color.ink} />
              <Text style={styles.lightBtnText}>Снять свою вещь</Text>
            </Pressable>
            <Pressable
              onPress={() => {
                pauseWallLine();
                setWallLineOff(true);
              }}
              accessibilityRole="button"
              accessibilityHint="Спрячу на три дня"
              style={styles.notNow}
            >
              <Text style={styles.linkText}>Не сейчас</Text>
            </Pressable>
          </View>
        ) : null}

        {!offline && (screen === 'first_day' || screen === 'first_day_meh' || screen === 'empty') ? (
          <>
            <Pressable onPress={addOwn} accessibilityRole="button" style={styles.lightBtn}>
              <Ionicons name="camera-outline" size={20} color={color.ink} />
              <Text style={styles.lightBtnText}>Снять свою вещь</Text>
            </Pressable>
            {screen === 'first_day' ? (
              <Pressable onPress={openWardrobe} accessibilityRole="button" style={styles.link}>
                <Text style={styles.linkText}>Открыть Шкаф ›</Text>
              </Pressable>
            ) : null}
          </>
        ) : null}

        {!offline && screen === 'no_photo' ? (
          <Pressable onPress={() => photoSheet.current?.open()} accessibilityRole="button" style={styles.lightBtn}>
            <Ionicons name="camera-outline" size={20} color={color.ink} />
            {/* Коротко, как на экране фото входа: «в полный рост» объясняет сам экран фото (владелец 19.10). */}
            <Text style={styles.lightBtnText}>Сфотографироваться</Text>
          </Pressable>
        ) : null}

        {!offline && screen === 'no_photo_later' ? (
          <Pressable onPress={() => photoSheet.current?.open()} accessibilityRole="button" style={[styles.link, styles.mt12]}>
            <Text style={styles.linkText}>Образы на тебе появятся, когда будет фото ›</Text>
          </Pressable>
        ) : null}

        {!offline && !data.city && askable ? (
          // Холст `TodayNoCity`: пилюля по ширине текста, а не кнопка во всю строку — главное действие тут «Как тебе?».
          <Pressable onPress={() => citySheet.current?.open()} accessibilityRole="button" style={[styles.glassBtn, styles.cityPill]}>
            <Text style={[styles.glassBtnText, styles.cityPillText]}>Указать город</Text>
          </Pressable>
        ) : null}

        {askable ? (
          <Animated.View style={{ opacity: ask }}>
            <TodayReactions
              reaction={reaction}
              reduce={reduce}
              onLike={() => void onLike()}
              onMeh={onMeh}
              onUndo={() => void onUndo()}
            />
          </Animated.View>
        ) : null}

        {/* Стена без кадра: одна строка под реакциями (владелец 23.10). Доступ продаётся — она
            про доступ; бесплатный путь «Сними свою вещь» остаётся на стене с кадром и в Шкафу. */}
        {!offline && canEarn && !wallHero && !accessOn ? (
          <Pressable onPress={addOwn} accessibilityRole="button" style={styles.link}>
            <Text style={styles.linkText}>Сними свою вещь, и я снова примерю образ на тебе ›</Text>
          </Pressable>
        ) : null}

        {accessOn && screen === 'wall' && !wallHero ? (
          <Pressable onPress={() => openAccess('wall')} accessibilityRole="button" style={styles.link}>
            <Text style={styles.linkText}>{wallCta} ›</Text>
          </Pressable>
        ) : null}

        {!offline && data.wall_hint && !hintClosed ? (
          <View style={styles.hint}>
            {/* W0 (3.2): слово «подписка» не используем; на Android — хвост к экрану оплаты. */}
            <Text
              style={styles.hintText}
              onPress={accessOn && ACCESS_COPY.hintTail ? () => openAccess('wall') : undefined}
            >
              {`Завтра образ соберу вещами.${accessOn ? ACCESS_COPY.hintTail : ''}`}
            </Text>
            <Pressable
              onPress={() => setHintClosed(true)}
              accessibilityRole="button"
              accessibilityLabel="Не сейчас"
              style={styles.hintX}
            >
              <Ionicons name="close" size={16} color="rgba(255,255,255,0.8)" />
            </Pressable>
          </View>
        ) : null}
      </View>

      {/* Кадр уехал вверх — под скруглением полосы светло, иначе по углам видны тёмные клинья кадра. */}
      {compact ? <View pointerEvents="none" style={[styles.cornerFill, { bottom: STRIP_H }]} /> : null}
      <View style={styles.stripHost}>
        <TodayStrip2
          items={items}
          photos={otherCombo ? otherCombo.items.map((i) => i.photo) : undefined}
          slot={look?.shop_slot ?? null}
          title={stripTitle}
          sub={stripSub}
          loading={pending && items.length === 0}
          ringed={!wallHero}
          onPress={() => {
            if (screen === 'first_day_meh') {
              setMehChips(false);
              mehSheet.current?.present();
            } else if (hasSection) toSection();
          }}
        />
      </View>
      </View>
      {hasSection ? (
        <TodayLookSection
          look={look}
          event={event}
          onEvent={(id) => nav.navigate('EventDetail', { eventId: id })}
          onHideEvent={(id) => {
            hideEvent(id, hiddenEvents);
            setHiddenEvents((h) => [...h, id]);
          }}
          // Волна 2: вещь из магазина — экран товара, своя — карточка вещи 11д (как в Шкафу).
          onItem={(it) =>
            it.shop_product_id != null
              ? nav.navigate('ShopProduct', { id: it.shop_product_id, from: 'wardrobe', source: 'look' })
              : itemSheet.current?.open(it)
          }
          onShopProduct={(id) => nav.navigate('ShopProduct', { id, source: 'look', outEntry: 'today_slot' })}
          onAddOwn={addOwn}
          onAskNit={
            lookId != null
              ? () => nav.navigate('Stylist', { entry: 'today', context: { kind: 'look', id: lookId, label: 'Про образ на сегодня' } })
              : undefined
          }
          onAsk={(how) =>
            nav.navigate(
              'Stylist',
              how === 'pick'
                ? { entry: 'today_ask', pick: true }
                : how === 'tomorrow'
                  ? { entry: 'today_ask', ask: { chip: { id: 'ask_tomorrow', label: 'Что надеть завтра' } } }
                  : { entry: 'today_ask', focus: true },
            )
          }
          entryNit={
            entryNit
              ? {
                  worn: entryNit.worn,
                  onOpen: () => {
                    void forgetEntryNit();
                    setEntryNit(null);
                    nav.navigate('Stylist', { entry: 'today_ask' });
                  },
                }
              : null
          }
          bottomInset={0}
        />
      ) : null}
      </ScrollView>

      {/* Компактная шапка, когда кадр уехал вверх (холст `TodayScroll`). */}
      {compact ? (
        <Reanimated.View
          entering={FadeIn.duration(dur.d1)}
          exiting={FadeOut.duration(dur.d1)}
          style={[styles.compact, { paddingTop: insets.top + 8 }]}
        >
          {heroUrl ?? items[0]?.photo ? (
            <Img uri={(heroUrl ?? items[0]?.photo) as string} style={styles.compactThumb} contentFit="cover" />
          ) : null}
          <View style={styles.compactText}>
            <Text style={styles.compactTitle}>{(title ?? 'Сегодня').split('\n')[0]}</Text>
            <Text style={styles.compactSub} numberOfLines={1}>
              {/* Холст `TodayScroll`: «Среда, 21 октября · Казань, +6°» — без слова погоды, в строку. */}
              {[dayTitle(data.date), [data.city, data.weather ? tempText(data.weather.temp_c) : null].filter(Boolean).join(', ')]
                .filter(Boolean)
                .join(' · ')}
            </Text>
          </View>
          <Pressable
            onPress={() => nav.navigate('Me')}
            accessibilityRole="button"
            accessibilityLabel="Профиль"
            style={styles.compactAvatar}
          >
            <Ionicons name="person-outline" size={22} color={color.ink} />
          </Pressable>
        </Reanimated.View>
      ) : null}

      <TodayNotQuiteSheet
        ref={mehSheet}
        chips={mehChips}
        onboarding={screen === 'first_day_meh'}
        reasons={reasons}
        onReasons={onReasons}
      />
      <ItemCard2Sheet
        ref={itemSheet}
        onChanged={() => void load()}
        onDeleted={() => void load()}
        onAskNit={(it, how) => nav.navigate('Stylist', askItemParams(it, how))}
      />
      <ModelPhotoSheet ref={photoSheet} forTryon onSaved={() => void load()} onBack={() => undefined} />
      <CitySheet ref={citySheet} onDone={(picked) => (picked ? void load() : undefined)} />
      <PhotoViewer
        uri={viewerUrl}
        onClose={() => setViewerUrl(null)}
        onReport={
          heroLookId != null
            ? () => {
                setViewerUrl(null);
                void reportLookImage(heroLookId);
              }
            : undefined
        }
        accessibilityLabel="Образ на сегодня"
      />
    </View>
  );
}

const SHADE = 'rgba(20,17,19,';

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#141113' },
  center: { alignItems: 'center', justifyContent: 'center', paddingHorizontal: 24 },
  failTitle: { fontFamily: font.bold, fontSize: 18, color: color.white },
  failBody: { marginTop: 6, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: 'rgba(255,255,255,0.8)', textAlign: 'center' },
  roseBg: { backgroundColor: color.primaryDeep },
  // На розовом — кремовый текст без тени (холст: #f4efe4).
  roseText: { color: '#f4efe4', textShadowRadius: 0 },
  avatarRose: { backgroundColor: 'rgba(20,17,19,0.2)' },
  flatBg: { backgroundColor: '#2b2529' },
  // Холст `TodayFlat`: 300×330 по центру (поля 45 на 390).
  flatGrid: { position: 'absolute', left: 45, right: 45, maxHeight: 330 },
  flatGridTall: { maxHeight: '100%' },
  shadeTop: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 0,
    height: 190,
    experimental_backgroundImage: `linear-gradient(${SHADE}0.7) 58%, ${SHADE}0))`,
  },
  // Только под статусбар и кнопки шапки: спад короткий, до лба фигуры почти не доходит.
  shadeStatus: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 0,
    experimental_backgroundImage: `linear-gradient(${SHADE}0.45), ${SHADE}0))`,
  },
  shadeBottom: {
    position: 'absolute',
    left: 0,
    right: 0,
    height: 380,
    experimental_backgroundImage: `linear-gradient(${SHADE}0), ${SHADE}0.86) 58%)`,
  },
  head: { position: 'absolute', left: 24, right: 16, flexDirection: 'row', alignItems: 'flex-start' },
  headText: { flex: 1, marginRight: 32, paddingTop: 4 },
  // Холст `TodayNew`: «Поделиться» на 8 левее профиля, зазор 8.
  shareBtn: { marginRight: 8 },
  headDate: { fontFamily: font.semibold, fontSize: 14, lineHeight: 20, color: color.white, textShadowColor: 'rgba(0,0,0,0.35)', textShadowRadius: 8 },
  headPlace: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.white, textShadowColor: 'rgba(0,0,0,0.35)', textShadowRadius: 8 },
  avatar: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: 'rgba(20,17,19,0.35)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Д2б: «С чем носить?» слева от профиля, зазор 8, как у «Поделиться».
  askPill: {
    marginRight: 8,
    height: 44,
    paddingLeft: 4,
    paddingRight: 14,
    borderRadius: 22,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: 'rgba(20,17,19,0.5)',
  },
  askPillPressed: { opacity: 0.8 },
  askPillText: { fontFamily: font.semibold, fontSize: 14, lineHeight: 18, color: color.white },
  // Холст `TodayOffline`: тёмная пилюля по ширине текста под шапкой, а не полоса во всю ширину.
  banner: {
    position: 'absolute',
    left: 24,
    paddingTop: 4,
    paddingBottom: 5,
    paddingHorizontal: 12,
    borderRadius: 999,
    backgroundColor: 'rgba(20,17,19,0.65)',
  },
  bannerText: { fontFamily: font.semibold, fontSize: 12, lineHeight: 16, color: color.white },
  pushRow: {
    position: 'absolute',
    left: 24,
    right: 24,
    zIndex: 3,
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingLeft: 14,
    paddingRight: 6,
    borderRadius: 14,
    backgroundColor: 'rgba(20,17,19,0.45)',
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.18)',
  },
  pushRowText: { flex: 1, fontFamily: font.regular, fontSize: 14, lineHeight: 18, color: color.white },
  pushRowBtn: { height: 36, paddingHorizontal: 12, borderRadius: 10, backgroundColor: 'rgba(255,255,255,0.92)', justifyContent: 'center' },
  pushRowBtnText: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  pushRowX: { width: 36, height: 36, alignItems: 'center', justifyContent: 'center' },
  section: { position: 'absolute', left: 24, right: 24 },
  // Белым с тенью, как дата в шапке: персиковый 13 pt на светлом кадре давал контраст 1,7:1.
  kicker: {
    marginBottom: 6,
    fontFamily: font.semibold,
    fontSize: 13,
    lineHeight: 18,
    color: color.white,
    textShadowColor: 'rgba(0,0,0,0.45)',
    textShadowRadius: 8,
  },
  title: {
    fontFamily: font.display,
    fontSize: 30,
    lineHeight: 34,
    letterSpacing: -0.6,
    color: color.white,
    textShadowColor: 'rgba(0,0,0,0.35)',
    textShadowRadius: 8,
  },
  body: { marginTop: 6, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: 'rgba(255,255,255,0.86)' },
  // Вторая строка под заголовком (текст состояния после даты) — без своего отступа сверху.
  bodyNext: { marginTop: 2 },
  status: { marginTop: 20, flexDirection: 'row', alignItems: 'center', gap: 8 },
  statusDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: color.onDeepAccent },
  statusText: { fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: color.white },
  lightBtn: {
    marginTop: 20,
    height: 56,
    borderRadius: 13,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: color.surface,
  },
  lightBtnText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  link: { marginTop: 4, minHeight: 44, alignSelf: 'flex-start', justifyContent: 'center' },
  linkText: { fontFamily: font.semibold, fontSize: 14, color: color.white },
  // Холст `TodayOffline`: «Повторить» — 56 pt, как основные кнопки.
  glassBtn: {
    height: 56,
    paddingHorizontal: 20,
    borderRadius: 13,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(255,255,255,0.12)',
    borderWidth: 1.5,
    borderColor: 'rgba(255,255,255,0.32)',
  },
  glassBtnText: { fontFamily: font.semibold, fontSize: 15, color: color.white },
  mt12: { marginTop: 12 },
  mt16: { marginTop: 16 },
  mt20: { marginTop: 20 },
  cityPill: { marginTop: 12, height: 44, paddingHorizontal: 16, borderRadius: 22, alignSelf: 'flex-start' },
  cityPillText: { fontSize: 14 },
  hint: { marginTop: 8, flexDirection: 'row', alignItems: 'center', gap: 8 },
  hintText: { flex: 1, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: 'rgba(255,255,255,0.86)' },
  hintX: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', marginRight: -12 },
  wallActions: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  glassRow: { flexDirection: 'row', gap: 8 },
  mt10: { marginTop: 10 },
  notNowInline: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 4 },
  wallBtn: { flex: 1 },
  notNow: { marginTop: 20, minHeight: 44, justifyContent: 'center', paddingHorizontal: 4 },
  stripHost: { position: 'absolute', left: 0, right: 0, bottom: 0, height: STRIP_H },
  cornerFill: { position: 'absolute', left: 0, right: 0, height: 24, backgroundColor: color.bg },
  compact: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 0,
    paddingHorizontal: 24,
    paddingBottom: 10,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.bg,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  compactThumb: { width: 32, height: 40, borderRadius: 8, backgroundColor: color.surface },
  compactText: { flex: 1, minWidth: 0 },
  compactTitle: { fontFamily: font.bold, fontSize: 17, lineHeight: 22, color: color.ink },
  compactSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  compactAvatar: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: color.surfaceSunk,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
