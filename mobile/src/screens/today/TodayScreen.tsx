/**
 * «Сегодня» SWAP 2.0 (холст: дерево «Сегодня», `Today*.dc.html`; `08-wave1-spec.md` §5).
 *
 * Она сама в образе во весь экран, «Не очень / ♥ Нравится», полоса «Что на тебе ›». Рендер — при
 * открытии, один в сутки (`POST /today`); что показать, решает сервер полем `screen`, клиент только
 * рисует. Офлайн — последний ответ из кэша (9е). Готовность примерки — сокет, опрос — страховка.
 */
import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Animated,
  Easing,
  Pressable,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { notePushRow, openToday, reactToLook } from '../../api/today';
import { CitySheet, type CitySheetHandle } from '../../components/onboarding2/CitySheet';
import { ModelPhotoSheet, type ModelPhotoHandle } from '../../components/wardrobe/ModelPhotoSheet';
import {
  WardrobeItemSheet,
  type WardrobeItemHandle,
} from '../../components/wardrobe/WardrobeItemSheet';
import { Img } from '../../components/ui/Img';
import { haptics } from '../../lib/haptics';
import { isNewAccentOffError } from '../../lib/newAccent';
import { getPushPermission, registerForPush, requestPushPermission } from '../../lib/registerForPush';
import { reportLookImage } from '../../lib/reportImage';
import { track } from '../../lib/telemetry';
import {
  bumpOpenCount,
  pauseWallLine,
  readCachedToday,
  wallLinePaused,
  writeCachedToday,
} from '../../lib/todayCache';
import { conditionLabel } from '../../lib/weather';
import type { RootStackParamList } from '../../navigation/types';
import { useTab2 } from '../../store/tab2';
import { useToast } from '../../store/toast';
import { color, easeOut, font } from '../../theme';
import type { TodayOut } from '../../types/today';
import { onWsMessage } from '../../ws/socket';
import { ItemsGrid } from './ItemsGrid';
import { TodayLookSheet } from './TodayLookSheet';
import { TodayNotQuiteSheet, type TodayMehReason } from './TodayNotQuiteSheet';
import { STRIP_H, TodayStrip2 } from './TodayStrip2';

const EASE = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const POLL_MS = 8000;
const POLL_FOR_MS = 3 * 60_000;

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

/** «Казань · +6°, дождь»; без города — «Город не указан». */
export function placeLine(out: Pick<TodayOut, 'city' | 'weather'>): string {
  if (!out.city) return 'Город не указан';
  if (!out.weather) return out.city;
  const t = Math.round(out.weather.temp_c);
  const temp = `${t > 0 ? '+' : ''}${t}°`;
  const cond = conditionLabel(out.weather.condition);
  return `${out.city} · ${cond ? `${temp}, ${cond}` : temp}`;
}

export function TodayScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const insets = useSafeAreaInsets();
  const reduce = useReducedMotion();
  const showToast = useToast((s) => s.show);
  const [data, setData] = useState<TodayOut | null>(null);
  const [offline, setOffline] = useState(false);
  const [failed, setFailed] = useState(false);
  const [reaction, setReaction] = useState<'like' | 'meh' | null>(null);
  const [reasons, setReasons] = useState<TodayMehReason[]>([]);
  const [pushRowOn, setPushRowOn] = useState(false);
  const [hintClosed, setHintClosed] = useState(false);
  const [wallLineOff, setWallLineOff] = useState(true);
  // Высота нижнего блока: сетка вещей не должна уходить под текст (impeccable 19.10).
  const [sectionH, setSectionH] = useState(0);
  const [mehChips, setMehChips] = useState(true);

  const lookSheet = useRef<BottomSheetModal>(null);
  const mehSheet = useRef<BottomSheetModal>(null);
  const itemSheet = useRef<WardrobeItemHandle>(null);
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
    } catch (e) {
      if (isNewAccentOffError(e)) return;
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
    }, [load]),
  );

  const look = data?.look ?? null;
  const lookId = look?.look.id ?? null;
  const pending = look?.tryon === 'pending';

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

  const surfaceKind = look?.kind ?? 'daily';

  const onLike = useCallback(async () => {
    if (lookId == null) return;
    haptics.commit();
    setReaction('like');
    track('client:look_reaction', { kind: surfaceKind, reaction: 'like', surface: 'today' });
    try {
      await reactToLook(lookId, 'like');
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
    lookSheet.current?.dismiss();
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
  const wallHero = screen === 'wall' ? data.wall?.hero_url ?? null : null;
  // На стене с героиней кадр — её любимый образ, а не сегодняшний: жалоба и подпись — про него.
  const heroLookId = wallHero ? data.wall?.hero_look_id ?? null : lookId;
  const heroDate = wallHero && data.wall?.hero_date ? dayMonth(data.wall.hero_date) : null;
  const heroLiked = data.wall?.hero_kind !== 'onboarding';
  const canEarn = screen === 'wall' && data.wall?.can_earn === true;
  const heroUrl = wallHero ?? (onHer || offlineFrame ? look?.look.tryon_result_url ?? null : null);
  const flat = heroUrl == null && items.length > 0;

  // Заголовок и строка «почему так» по экрану.
  let title = 'Сегодня';
  let body: string | null = look?.why ?? null;
  if (offline) {
    title = 'Вчерашний образ';
    body = 'Новый соберу, как только появится сеть.';
  } else if (screen === 'first_day') {
    title = 'Твой первый образ';
    body = 'Он уже в Шкафу. Завтра утром здесь будет новый образ.';
  } else if (screen === 'first_day_meh') {
    title = 'Завтра соберу другой';
    body = 'Первый образ не зашёл, это нормально. Завтра утром здесь будет новый.';
  } else if (screen === 'no_photo') {
    // «Образ собран» — только когда образ есть (tester 19.10 N-2): без вещей обещать нечего.
    title = look ? 'Образ собран. Не хватает тебя' : 'Сегодня';
    body = look
      ? 'Сфотографируешься, и завтра он будет на тебе.'
      : 'Сфотографируйся в полный рост, и образы будут на тебе.';
  } else if (screen === 'week') {
    title = 'На выходные';
  } else if (screen === 'wall' && wallHero) {
    // ux + impeccable 19.10: прошлый кадр под «Сегодня» без пояснения читается как сбой; первая
    // фраза связывает кадр с полосой, вторая (её прячет «Не сейчас») ведёт к бесплатному утру.
    title = heroLiked ? 'Из любимых' : 'Твой первый образ';
    body = `Образ на сегодня собран вещами, он внизу.${
      canEarn && !wallLineOff ? ' Сними свою вещь, и я снова примерю образ на тебе.' : ''
    }`;
  } else if (screen === 'wall') {
    // Стена без героини — не сбой: образ вещами и есть сегодняшний ответ.
    body = `Образ вещами${look?.why ? `: ${look.why.charAt(0).toLowerCase()}${look.why.slice(1)}` : '.'}`;
  } else if (screen === 'empty') {
    title = 'Сегодня';
    body = 'Сфотографируй свою вещь, и я соберу из неё образ.';
  } else if (pending) {
    body = `${look?.composition ? `${look.composition}. ` : ''}Примеряю на тебе.`;
  } else if (flat && screen !== 'no_photo_later') {
    body = `Сегодня без примерки на тебе. Вот образ по вещам${look?.why ? `: ${look.why.charAt(0).toLowerCase()}${look.why.slice(1)}` : '.'}`;
  }
  if (!offline && reaction === 'like' && (screen === 'day' || screen === 'week')) {
    body = `Завтра подберу другой.${look?.why ? ` ${look.why}` : ''}`;
  }

  const askable =
    !offline &&
    look != null &&
    !pending &&
    (screen === 'day' || screen === 'week' || screen === 'no_photo_later' || (screen === 'wall' && heroUrl == null));

  // Подпись полосы.
  const stripTitle = wallHero
    ? 'Образ на сегодня ›'
    : flat || screen === 'no_photo' || screen === 'no_photo_later' ? 'Что в образе ›' : screen === 'first_day_meh' ? 'Другое сочетание ›' : 'Что на тебе ›';
  const stripSub = pending ? 'собираю' : offline ? 'вчерашний образ' : look?.composition ?? '';

  return (
    <View style={styles.root}>
      {/* Кадр: на ней, вещами или пусто. Долгое нажатие на кадр — жалоба на картинку. */}
      <Pressable
        style={[StyleSheet.absoluteFill, { bottom: STRIP_H - 30 }]}
        onLongPress={heroUrl && heroLookId != null ? () => void reportLookImage(heroLookId) : undefined}
        accessibilityLabel={
          heroUrl ? (heroDate ? `Твой любимый образ, ${heroDate}` : 'Ты в образе на сегодня') : undefined
        }
        accessibilityHint={heroUrl ? 'Долгое нажатие: пожаловаться на картинку' : undefined}
      >
        {heroUrl ? (
          <Animated.View style={[StyleSheet.absoluteFill, { transform: [{ scale: zoom }] }]}>
            <Img uri={heroUrl} style={StyleSheet.absoluteFill} contentFit="cover" contentPosition={{ top: '18%' }} />
          </Animated.View>
        ) : (
          <View style={[StyleSheet.absoluteFill, styles.flatBg]}>
            {flat ? (
              <ItemsGrid
                items={items}
                style={[styles.flatGrid, { top: insets.top + 66, bottom: sectionH + 24 + 12 + 30 }]}
              />
            ) : null}
          </View>
        )}
      </Pressable>
      <View pointerEvents="none" style={styles.shadeTop} />
      <View pointerEvents="none" style={[styles.shadeBottom, { bottom: STRIP_H - 30 }]} />

      {/* Шапка: дата, город и погода, профиль. */}
      <View style={[styles.head, { top: insets.top + 14 }]} pointerEvents="box-none">
        <View style={styles.headText}>
          <Text style={styles.headDate}>{dayTitle(data.date)}</Text>
          <Text style={styles.headPlace}>{offline ? data.city ?? '' : placeLine(data)}</Text>
        </View>
        <Pressable
          onPress={() => nav.navigate('Me')}
          accessibilityRole="button"
          accessibilityLabel="Профиль"
          style={styles.avatar}
        >
          <Ionicons name="person-outline" size={22} color={color.white} />
        </Pressable>
      </View>

      {offline ? (
        <View style={[styles.banner, { top: insets.top + 68 }]}>
          <Text style={styles.bannerText}>Нет связи · показываю вчерашний образ</Text>
        </View>
      ) : pushRowOn ? (
        <View style={[styles.pushRow, { top: insets.top + 68 }]}>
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
        style={[styles.section, { bottom: STRIP_H + 24 }]}
        pointerEvents="box-none"
        onLayout={(e) => setSectionH(e.nativeEvent.layout.height)}
      >
        {heroDate ? (
          <Text style={styles.kicker}>{heroLiked ? `Ты выбрала его ${heroDate}` : heroDate}</Text>
        ) : null}
        <Text style={styles.title} accessibilityRole="header">
          {title}
        </Text>
        {body ? <Text style={styles.body}>{body}</Text> : null}

        {pending ? (
          <View style={styles.status} accessibilityRole="text" accessibilityLiveRegion="polite">
            <View style={styles.statusDot} />
            <Text style={styles.statusText}>Примеряю образ на сегодня</Text>
          </View>
        ) : null}

        {offline ? (
          <Pressable onPress={() => void load()} accessibilityRole="button" style={[styles.glassBtn, styles.mt16]}>
            <Text style={styles.glassBtnText}>Повторить</Text>
          </Pressable>
        ) : null}

        {!offline && canEarn && wallHero && !wallLineOff ? (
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
            <Text style={styles.lightBtnText}>Сфотографироваться в полный рост</Text>
          </Pressable>
        ) : null}

        {!offline && screen === 'no_photo_later' ? (
          <Pressable onPress={() => photoSheet.current?.open()} accessibilityRole="button" style={styles.link}>
            <Text style={styles.linkText}>Образы на тебе появятся, когда будет фото ›</Text>
          </Pressable>
        ) : null}

        {!offline && !data.city && askable ? (
          <Pressable onPress={() => citySheet.current?.open()} accessibilityRole="button" style={[styles.glassBtn, styles.mt16]}>
            <Text style={styles.glassBtnText}>Указать город</Text>
          </Pressable>
        ) : null}

        {askable && reaction === 'like' ? (
          <View style={styles.liked}>
            <Ionicons name="heart" size={20} color={color.white} />
            <Text style={styles.likedText}>В Шкафу</Text>
            <Pressable onPress={() => void onUndo()} accessibilityRole="button" hitSlop={6} style={styles.undo}>
              <Text style={styles.undoText}>Отменить</Text>
            </Pressable>
          </View>
        ) : askable && reaction === 'meh' ? (
          <View style={styles.liked}>
            <Text style={[styles.likedText, styles.mehDone]}>Учту. Завтра соберу другой</Text>
            <Pressable onPress={() => void onUndo()} accessibilityRole="button" hitSlop={6} style={styles.undo}>
              <Text style={styles.undoText}>Отменить</Text>
            </Pressable>
          </View>
        ) : askable ? (
          <Animated.View style={{ opacity: ask }}>
            <Text style={styles.ask}>Как тебе?</Text>
            <View style={styles.answers}>
              <Pressable onPress={onMeh} accessibilityRole="button" style={({ pressed }) => [styles.meh, pressed && styles.pressed]}>
                <Text style={styles.mehText}>Не очень</Text>
              </Pressable>
              <Pressable
                onPress={() => void onLike()}
                accessibilityRole="button"
                accessibilityLabel="Нравится"
                style={({ pressed }) => [styles.like, pressed && styles.likePressed]}
              >
                <Ionicons name="heart" size={20} color={color.white} />
                <Text style={styles.likeText}>Нравится</Text>
              </Pressable>
            </View>
          </Animated.View>
        ) : null}

        {!offline && canEarn && !wallHero ? (
          <Pressable onPress={addOwn} accessibilityRole="button" style={styles.link}>
            <Text style={styles.linkText}>Сними свою вещь, и я снова примерю образ на тебе ›</Text>
          </Pressable>
        ) : null}

        {!offline && data.wall_hint && !hintClosed ? (
          <View style={styles.hint}>
            <Text style={styles.hintText}>В следующий раз образ на тебе станет подпиской</Text>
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

      <View style={styles.stripHost}>
        <TodayStrip2
          items={items}
          slot={look?.shop_slot ?? null}
          title={stripTitle}
          sub={stripSub}
          loading={pending && items.length === 0}
          ringed={!wallHero}
          onPress={() => {
            if (screen === 'first_day_meh') {
              setMehChips(false);
              mehSheet.current?.present();
            } else lookSheet.current?.present();
          }}
        />
      </View>

      <TodayLookSheet
        ref={lookSheet}
        look={look}
        city={data.city}
        onItem={(it) => {
          lookSheet.current?.dismiss();
          itemSheet.current?.open(it);
        }}
        onShopProduct={(id) => {
          lookSheet.current?.dismiss();
          nav.navigate('ShopProduct', { id, source: 'look' });
        }}
        onAddOwn={addOwn}
      />
      <TodayNotQuiteSheet
        ref={mehSheet}
        chips={mehChips}
        reasons={reasons}
        onReasons={onReasons}
      />
      <WardrobeItemSheet ref={itemSheet} onChanged={() => void load()} onDeleted={() => void load()} />
      <ModelPhotoSheet ref={photoSheet} onSaved={() => void load()} onBack={() => undefined} />
      <CitySheet ref={citySheet} onDone={(picked) => (picked ? void load() : undefined)} />
    </View>
  );
}

const SHADE = 'rgba(20,17,19,';

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#141113' },
  center: { alignItems: 'center', justifyContent: 'center', paddingHorizontal: 24 },
  failTitle: { fontFamily: font.bold, fontSize: 18, color: color.white },
  failBody: { marginTop: 6, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: 'rgba(255,255,255,0.8)', textAlign: 'center' },
  flatBg: { backgroundColor: '#2b2529' },
  flatGrid: { position: 'absolute', left: 45, right: 45, maxHeight: 330 },
  shadeTop: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 0,
    height: 190,
    experimental_backgroundImage: `linear-gradient(${SHADE}0.7) 58%, ${SHADE}0))`,
  },
  shadeBottom: {
    position: 'absolute',
    left: 0,
    right: 0,
    height: 380,
    experimental_backgroundImage: `linear-gradient(${SHADE}0), ${SHADE}0.86) 58%)`,
  },
  head: { position: 'absolute', left: 24, right: 16, flexDirection: 'row', alignItems: 'flex-start' },
  headText: { flex: 1, marginRight: 84, paddingTop: 4 },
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
  banner: {
    position: 'absolute',
    left: 24,
    right: 24,
    minHeight: 44,
    borderRadius: 14,
    paddingHorizontal: 14,
    justifyContent: 'center',
    backgroundColor: 'rgba(20,17,19,0.45)',
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.18)',
  },
  bannerText: { fontFamily: font.regular, fontSize: 14, lineHeight: 18, color: color.white },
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
  status: { marginTop: 20, flexDirection: 'row', alignItems: 'center', gap: 8 },
  statusDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: color.onDeepAccent },
  statusText: { fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: color.white },
  ask: { marginTop: 20, fontFamily: font.semibold, fontSize: 17, lineHeight: 22, color: color.white },
  answers: { marginTop: 12, flexDirection: 'row', gap: 10 },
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
  like: {
    flex: 1.6,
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
  liked: { marginTop: 16, minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 8 },
  likedText: { flex: 1, fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.white },
  mehDone: { fontFamily: font.regular, color: 'rgba(255,255,255,0.86)' },
  undo: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 4 },
  undoText: { fontFamily: font.semibold, fontSize: 14, color: color.white },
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
  glassBtn: {
    height: 48,
    paddingHorizontal: 20,
    borderRadius: 13,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(255,255,255,0.12)',
    borderWidth: 1.5,
    borderColor: 'rgba(255,255,255,0.32)',
  },
  glassBtnText: { fontFamily: font.semibold, fontSize: 15, color: color.white },
  mt16: { marginTop: 16 },
  hint: { marginTop: 8, flexDirection: 'row', alignItems: 'center', gap: 8 },
  hintText: { flex: 1, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: 'rgba(255,255,255,0.86)' },
  hintX: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', marginRight: -12 },
  wallActions: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  wallBtn: { flex: 1 },
  notNow: { marginTop: 20, minHeight: 44, justifyContent: 'center', paddingHorizontal: 4 },
  stripHost: { position: 'absolute', left: 0, right: 0, bottom: 0, height: STRIP_H },
});
