/**
 * Классический бар: подписи под иконками, зелёный диск «Отдать» в центре пяти слотов, парит над
 * кромкой на ленте и в гардеробе, заплывает внутрь на остальных табах. Снят в D-145 и возвращён
 * владельцем 2026-09-15 («флипаем карточку и меняем навбар, текущий сохраним под флип»); выбор
 * между ним и плавающей пилюлей (`TabNavigatorFloating`) делает `lib/tabBar.ts`. Файл восстановлен
 * из истории (e35a7d3) без правок по существу: полная копия, чтобы не поломать рабочую.
 *
 * С флагом `SHOP_FEED` (D-0.18, вариант Б, `lib/shopFeed.ts`): на магазинных лентах Shop и Kids
 * четыре слота без выемки и диска, при входе в Даром слот «Отдать» раскрывается, соседи
 * разъезжаются под появляющийся диск (320 мс). Без флага бар не меняется ни на пиксель.
 */
import { Ionicons, MaterialCommunityIcons } from '@expo/vector-icons';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import type { BottomTabBarButtonProps } from '@react-navigation/bottom-tabs';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useEffect, useRef, useState } from 'react';
import {
  Animated,
  Easing,
  Keyboard,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import Reanimated, {
  Easing as ReEasing,
  ReduceMotion,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';
import type { SharedValue } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../lib/haptics';
import { tabLabelsVisible } from '../lib/narrowLayout';
import { barLayout, SHOP_FEED } from '../lib/shopFeed';
import { useShopLive } from '../store/shopAvailability';
import { uploadStartOnPress } from '../lib/tabBar';
import { track } from '../lib/telemetry';
import { WARDROBE_ENABLED } from '../lib/wardrobe';
import { UnseenBadge } from '../components/shop/UnseenBadge';
import { FavoritesScreen } from '../screens/favorites/FavoritesScreen';
import { FeedScreen } from '../screens/feed/FeedScreen';
import { ProfileScreen } from '../screens/profile/ProfileScreen';
import { UploadItemScreen } from '../screens/upload/UploadItemScreen';
import { WardrobeScreen } from '../screens/wardrobe/WardrobeScreen';
import { useDeals } from '../store/deals';
import { useFavoritesSignal } from '../store/favorites';
import { useFeedMode } from '../store/feedMode';
import { useProfile } from '../store/profile';
import { color, dur, easeOut, font } from '../theme';
import { useRealtime } from '../ws/useRealtime';
import type { RootStackParamList, TabParamList } from './types';

const Tab = createBottomTabNavigator<TabParamList>();

/** D-89 (owner 2026-08-12): сердце на табе бьётся, пока юзер после баннера «сердечко ≠ заявка»
 * не зашёл в «Избранное» — дисмисс баннера пульс не гасит, это второй слой сигнала. Ритм
 * сердцебиения (быстрое сжатие → мягкий спад → пауза), роза «беру» вместо muted, чтобы глаз
 * зацепился. Гаснет фокусом таба (FavoritesScreen стопает флаг). Reduce-motion → без анимации,
 * вместо неё статичная accent-точка (сигнал не теряется). */
function FavoritesTabIcon({ color: c, focused }: { color: string; focused: boolean }) {
  const pulse = useFavoritesSignal((s) => s.hintPulse);
  // D-110: ТОЧКА, а не число. Число здесь было бы вторым счётчиком рядом с пилюлей «Сделки N»
  // (та про входящие заявки, это про сообщения) — два разных смысла цифрами в одном месте
  // нечитаемы. Точка отвечает на «загляни», а сколько именно и куда — говорит строка сделки.
  const hasUnread = useDeals((s) => Object.keys(s.unread).length > 0);
  const reduceMotion = useReducedMotion();
  const [scale] = useState(() => new Animated.Value(1));
  const beating = pulse && !focused;

  useEffect(() => {
    if (!beating || reduceMotion) {
      scale.setValue(1);
      return;
    }
    // Кардио-ритм «тук-тук»: два быстрых удара (второй сильнее) + диастола. Цикл ~1с ≈ 60 bpm —
    // читается именно как сердцебиение, а не как generic-пульс (owner 2026-08-12).
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(scale, { toValue: 1.14, duration: 100, useNativeDriver: true }), // тук
        Animated.timing(scale, { toValue: 1, duration: 90, useNativeDriver: true }),
        Animated.timing(scale, { toValue: 1.26, duration: 110, useNativeDriver: true }), // ТУК
        Animated.timing(scale, {
          toValue: 1,
          duration: 180,
          easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
          useNativeDriver: true,
        }),
        Animated.delay(520),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [beating, reduceMotion, scale]);

  return (
    <Animated.View style={{ transform: [{ scale }] }}>
      {/* Пока бьётся — ЗАЛИТОЕ сердце цветом активного таба (tabBarActiveTintColor), как будто
          раздел уже «зовёт»: свой accent тут давал радугу в таб-баре (owner). */}
      <Ionicons
        name={beating || focused ? 'heart' : 'heart-outline'}
        size={24}
        color={beating ? color.primaryDeep : c}
      />
      {beating && reduceMotion ? <View style={styles.pulseDot} /> : null}
      {/* Непрочитанное. Не гасится фокусом таба (в отличие от D-89-пульса): сообщение остаётся
          непрочитанным, пока человек не откроет сам чат, а не список. Геометрия — та же, что у
          pulseDot; цвет accent, чтобы отличаться от «зовущего» primaryDeep онбординг-сигнала. */}
      {hasUnread && !beating ? <View style={styles.unreadDot} /> : null}
      {/* D-0.21 (SWAP Shop, за `SHOP_FEED`): число непросмотренных сохранённых товаров. Сам
          компонент возвращает null без флага и при нуле. */}
      <UnseenBadge />
    </Animated.View>
  );
}

// ── Диск «Отдать» (Venmo-раскладка, owner 2026-08-14) ──────────────────────────────────────────
// Референс владельца: диск сидит на верхней кромке бара, наполовину снаружи, ПОДПИСЬ остаётся в
// баре на своём месте, вокруг диска кольцо цвета полотна — выемка, как будто бар обнимает кнопку.
/** Диаметр видимого зелёного диска (46 → −20% → обратно +20%, owner 2026-08-14). */
const GIVE_D = 44;
/** Кольцо вокруг диска цветом полотна бара. */
const GIVE_RING = 3;
/** Внешний диаметр диска с кольцом. */
const GIVE_OUTER = GIVE_D + GIVE_RING * 2;
/** Просвет между кнопкой и краем впадины — то самое «парит», видимое как зазор. */
const GIVE_NOTCH_GAP = 4;
/** Диаметр впадины в кромке бара. */
const GIVE_NOTCH = GIVE_OUTER + GIVE_NOTCH_GAP * 2;
/** Подъём центра диска над кромкой бара: чуть выше геометрического центра, как в референсе. */
const GIVE_LIFT = 2;
/** Слот «Отдать» в баре, 0-based: Лента · Избранное · [Отдать] · … */
const GIVE_SLOT_INDEX = 2;

/**
 * Диск живёт НЕ в баре, а абсолютом в обёртке вокруг всего навигатора. Причина техническая, и она
 * уже дважды проверена в этом файле: ни RN, ни Android не доставляют касание в часть вью за
 * границами родителя, поэтому у диска, торчащего из коробки таб-бара, торчащая половина была бы
 * мёртвой зоной ровно там, куда целится палец. В полноэкранной обёртке касание работает везде.
 *
 * Слот таба под диском остаётся живым и НЕСЁТ ПОДПИСЬ «Отдать» — тап и по диску, и по подписи
 * ведёт в один экран. Плюс нарисован руками (полировочный гейт: у глифа add-circle диск занимает
 * лишь 0.812em, свой View даёт полный диаметр и контроль пропорции плюса; цвет плюса — `surface`,
 * чисто-белый на этой бумаге даёт холодную дырку).
 */
function GiveDisc({
  focused,
  flip,
  mode,
  onPress,
}: {
  focused: boolean;
  /** Оборот диска: 0 = лицо «Отдать» (зелёный плюс), 1 = лицо «в шкаф» (графит, вещь).
   *  Едет 0→1 как rotateY 0→180°, лица с `backfaceVisibility: hidden` меняются на 90°.
   *  Reduce-motion — кроссфейд лиц без вращения. */
  flip: Animated.Value;
  mode: 'give' | 'wardrobe';
  onPress: () => void;
}) {
  const reduceMotion = useReducedMotion();
  const [press] = useState(() => new Animated.Value(0));
  // Перспектива первой в списке — Android иначе рисует плоский оборот без ракурса.
  const faceGive = reduceMotion
    ? { opacity: flip.interpolate({ inputRange: [0, 1], outputRange: [1, 0] }) }
    : {
        transform: [
          { perspective: 600 },
          { rotateY: flip.interpolate({ inputRange: [0, 1], outputRange: ['0deg', '180deg'] }) },
        ],
      };
  const faceCloset = reduceMotion
    ? { opacity: flip }
    : {
        transform: [
          { perspective: 600 },
          { rotateY: flip.interpolate({ inputRange: [0, 1], outputRange: ['180deg', '360deg'] }) },
        ],
      };

  const animate = (to: number): void => {
    Animated.timing(press, {
      toValue: to,
      duration: dur.d1,
      easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
      useNativeDriver: true,
    }).start();
  };

  // Reduce-motion: гасим только прозрачностью — масштаб тоже движение.
  const scale = reduceMotion
    ? 1
    : press.interpolate({ inputRange: [0, 1], outputRange: [1, 0.92] });
  const opacity = reduceMotion
    ? press.interpolate({ inputRange: [0, 1], outputRange: [1, 0.75] })
    : 1;

  return (
    <Pressable
      onPressIn={() => animate(1)}
      onPressOut={() => animate(0)}
      onPress={() => {
        // `tick`, не `commit`: commit занят моментом «решение приземлилось» (публикация в конце
        // формы), вход в форму его не заслуживает.
        haptics.tick();
        // В режиме шкафа `wardrobe_add_open` шлёт сама шторка (знаменатель воронки заведения),
        // а `upload_start` тут был бы ложным входом в публикацию. Как и повторный тап, когда
        // форма уже на экране (`focused`): `navigate` тогда ничего не открывает.
        if (uploadStartOnPress(mode, focused)) track('client:tap', { target: 'upload_start' });
        onPress();
      }}
      accessibilityRole="button"
      accessibilityLabel={mode === 'wardrobe' ? 'Добавить вещь в гардероб' : 'Отдать вещь'}
      accessibilityHint={
        mode === 'wardrobe'
          ? 'Открывает выбор: из галереи или снять камерой'
          : 'Открывает форму: фото, категория, публикация'
      }
      hitSlop={4}
    >
      <Animated.View style={[styles.discBox, { transform: [{ scale }], opacity }]}>
        {/* Два лица одного диска. Зелёный плюс — «Отдать». Графит с вещью — «в шкаф» (таб
            гардероба): по DESIGN.md зелёный только «отдаю», а иконка меняется вместе с цветом,
            чтобы оборот читался сменой кнопки, а не перекраской (owner 2026-09-08). Графит —
            тот же `btnBg`, что у primary-кнопок. */}
        <Animated.View style={[styles.giveDisc, focused && styles.giveDiscOn, faceGive]}>
          <View style={styles.givePlusH} />
          <View style={styles.givePlusV} />
        </Animated.View>
        <Animated.View style={[styles.giveDisc, styles.closetDisc, faceCloset]}>
          {/* Вещь с плюсом на груди (owner 2026-09-08: «по иконке не очень понятно, что это
              добавление» → «плюс в середину футболки»): одна вещь без плюса читалась как
              «гардероб», а не «добавить». Плюс — графит диска, вырезом в белой футболке. */}
          <Ionicons name="shirt" size={26} color={color.surface} />
          <View style={styles.closetPlusH} />
          <View style={styles.closetPlusV} />
        </Animated.View>
      </Animated.View>
    </Pressable>
  );
}

// ── Слот «Отдать» при `SHOP_FEED` (D-0.18, вариант Б) ───────────────────────────────────────────
/**
 * Слот под диском с флагом `SHOP_FEED`. Ширина слота едет 0 ↔ ширина одного из пяти: на
 * магазинных лентах (Shop, Kids) он схлопнут, и четыре соседа делят строку поровну; при входе в
 * Даром раскрывается, и соседи разъезжаются на свои пятислотные места под появляющийся диск.
 * Ширину ведёт reanimated в UI-потоке: это layout-проп, native driver RN его не умеет, а
 * JS-driven `Animated` дёргал бы весь бар из JS каждый кадр. Reduce-motion — мгновенно
 * (`ReduceMotion.System`), в такт диску (`reveal` ниже).
 *
 * Содержимого в слоте нет (иконка и подпись у «Отдать» пустые, см. опции экрана), тап по нему
 * по-прежнему ведёт в форму — но только пока слот раскрыт: схлопнутый слот выключен и для пальца,
 * и для экранного диктора.
 */
function GiveSlotButton({
  width,
  open,
  onPress,
  onLongPress,
  testID,
  'aria-label': ariaLabel,
}: BottomTabBarButtonProps & { width: SharedValue<number>; open: boolean }) {
  const animated = useAnimatedStyle(() => ({ width: width.value }));
  return (
    <Reanimated.View
      style={[styles.giveSlot, animated]}
      pointerEvents={open ? 'auto' : 'none'}
      accessibilityElementsHidden={!open}
      importantForAccessibility={open ? 'auto' : 'no-hide-descendants'}
    >
      <Pressable
        onPress={onPress}
        onLongPress={onLongPress}
        testID={testID}
        style={styles.giveSlotTap}
        accessibilityRole="button"
        accessibilityLabel={ariaLabel}
      />
    </Reanimated.View>
  );
}

const RE_EASE = ReEasing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);

/** Подпись слота. Общая для всех пяти: пятый слот сжал ширину, и подпись обязана переживать и
 *  системное укрупнение шрифта, и «Избранное» — самое длинное слово в баре. `numberOfLines` режет
 *  многоточием вместо переноса на вторую строку (она бы уехала под край бара), `maxFontSizeMultiplier`
 *  ставит потолок системному масштабу: на Android при типовых 1.15× подпись рвалась посередине. */
function TabLabel({ children, color: c }: { children: React.ReactNode; color: string }) {
  return (
    <Text
      style={[styles.label, { color: c }]}
      numberOfLines={1}
      maxFontSizeMultiplier={1.2}
      allowFontScaling
    >
      {children}
    </Text>
  );
}

// Dev-only initial tab for the simulator loop. Guard against a stale env value (e.g. a removed
// «Upload»/«MyItems» tab): неизвестное значение навигатор не роняет, но и не откроет — гард молча
// откатывает на «Ленту», поэтому список надо держать в актуальном состоянии руками.
const VALID_TABS: readonly string[] = ['Feed', 'Favorites', 'Give', 'Wardrobe', 'Profile'];
const envTab = __DEV__ ? process.env.EXPO_PUBLIC_DEV_TAB : undefined;
const initialTab: keyof TabParamList =
  envTab != null && VALID_TABS.includes(envTab) ? (envTab as keyof TabParamList) : 'Feed';

/** Слотов в баре: пять с гардеробом, четыре без. Все слоты равные (flex:1), поэтому центр слота
 *  «Отдать» считается в процентах: с гардеробом ровно 50%, без — 62.5%. */
const SLOT_COUNT = WARDROBE_ENABLED ? 5 : 4;
const GIVE_LEFT_PCT = ((GIVE_SLOT_INDEX + 0.5) / SLOT_COUNT) * 100;

export function TabNavigatorClassic() {
  useRealtime(); // connect WS + route deal events into the stores
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  // Диск живёт вне навигатора → фокус таба и клавиатуру приходится отслеживать руками:
  // `tabBarHideOnKeyboard` прячет бар, но не абсолютного соседа над ним.
  const [giveFocused, setGiveFocused] = useState(false);
  // Парение — привилегия экранов с главным действием (owner 2026-08-14): на ленте диск выплывает
  // над бар, на остальных табах заплывает внутрь и стоит в своём пустом слоте как обычная иконка.
  const [onFeed, setOnFeed] = useState(initialTab === 'Feed');
  // Owner 2026-09-08: на табе гардероба диск переиспользуется как «добавить вещь в шкаф» —
  // плавающая пилюля «+ Добавить вещь» закрывала грид, а второй «＋» на одном экране путал.
  // Там он тоже парит. Стартовое значение — от стартового таба: `state`-слушатель стреляет
  // только на переключении.
  const [onWardrobe, setOnWardrobe] = useState(initialTab === 'Wardrobe');
  const [keyboardUp, setKeyboardUp] = useState(false);
  useEffect(() => {
    const show = Keyboard.addListener('keyboardDidShow', () => setKeyboardUp(true));
    const hide = Keyboard.addListener('keyboardDidHide', () => setKeyboardUp(false));
    return () => {
      show.remove();
      hide.remove();
    };
  }, []);
  // Respect the OS "reduce motion" setting: a gentle cross-fade instead of the lateral shift.
  const reduceMotion = useReducedMotion();
  // 0 = выплыл над бар, 1 = внутри бара. `flip`: 0 = лицо «Отдать», 1 = лицо «в шкаф».
  // Хореография смены таба (owner 2026-09-08: «въезжает в навбар — анимация смены — выезжает»):
  // если лицо меняется, диск сначала заплывает в бар, там оборачивается, и, если на новом табе
  // ему положено парить, выплывает обратно. Без смены лица — просто заплыв или выплыв, как было.
  // Reduce-motion — те же шаги мгновенно (оборот при этом кроссфейд, см. GiveDisc).
  // ── D-0.18, вариант Б (только с `SHOP_FEED`) ─────────────────────────────────────────────────
  // Триггер — ПОЗИЦИЯ ЛЕНТЫ из стора, не фокус таба: на любой вкладке при Shop/Kids диска нет,
  // включая второе лицо «в шкаф» на табе гардероба (владелец: диска на магазинных лентах нет
  // вообще). D-92 «вход в отдачу в один тап с любого места» при `SHOP_FEED` снимается по D-0.2.
  // Без флага `barLayout` всегда отдаёт пять слотов и диск, и ни одна ветка ниже бар не трогает.
  const feedPosition = useFeedMode((s) => s.feedPosition);
  // На табе гардероба диск нужен и при магазинной ленте: там он «добавить вещь в шкаф».
  // REL: Shop выключен на сервере — лента живёт как Даром, и диск «Отдать» обязан быть на месте.
  const shopLive = useShopLive();
  const bar = barLayout(feedPosition, shopLive, { wardrobeTab: onWardrobe });
  const floating = onFeed || onWardrobe;
  const face = onWardrobe ? 1 : 0;
  const [tuck] = useState(() => new Animated.Value(floating ? 0 : 1));
  const [flip] = useState(() => new Animated.Value(face));
  const faceRef = useRef(face);
  const runRef = useRef<Animated.CompositeAnimation | null>(null);
  // Был ли диск на экране на прошлом рендере: появление ведёт `reveal`, а не хореография.
  const discShownRef = useRef(bar.disc);
  useEffect(() => {
    const step = (v: Animated.Value, to: number): Animated.CompositeAnimation =>
      Animated.timing(v, {
        toValue: to,
        duration: reduceMotion ? 0 : dur.d2,
        easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
        useNativeDriver: true,
      });
    // ПОЯВЛЕНИЕ И УХОД ДИСКА ЛИЦО НЕ АНИМИРУЮТ (владелец 22.09: «видно, как она меняется с
    // добавления на отдачу», потом «успеваю увидеть плюс при переходе с гардероба в ленту»).
    // Вход в гардероб с магазинной ленты играл разом проявление и оборот, и в кадре мелькало
    // зелёное лицо «Отдать»; обратный путь ставил лицо мгновенно, пока диск ещё догасал, и
    // мелькал зелёный плюс. Правило простое: пока диска нет или он только появился, его вид
    // ставится молча, а видимость ведёт `reveal`.
    if (!bar.disc) {
      // Уходит: НИЧЕГО не трогаем, пусть гаснет тем лицом, каким был. Лицо поправится при
      // следующем появлении, оно всё равно ставится мгновенно.
      runRef.current?.stop();
      faceRef.current = face;
      discShownRef.current = false;
      return;
    }
    if (!discShownRef.current) {
      // Появился: сразу в нужном лице и в нужной посадке, без оборота и заплыва.
      runRef.current?.stop();
      flip.setValue(face);
      tuck.setValue(floating ? 0 : 1);
      faceRef.current = face;
      discShownRef.current = true;
      return;
    }
    const steps: Animated.CompositeAnimation[] = [];
    if (faceRef.current !== face) {
      // Оборот — только внутри бара: над кромкой вращающийся диск задевал бы впадину.
      steps.push(step(tuck, 1), step(flip, face));
      if (floating) steps.push(step(tuck, 0));
    } else {
      steps.push(step(tuck, floating ? 0 : 1));
    }
    faceRef.current = face;
    // Прерванная хореография (быстрый перебор табов) не доигрывается: новая едет из текущих
    // значений, `timing` их и берёт.
    runRef.current?.stop();
    const run = Animated.sequence(steps);
    runRef.current = run;
    run.start();
  }, [floating, face, reduceMotion, tuck, flip, bar.disc]);
  // B-27: lift the tab bar off the physical bottom edge. Under Android edge-to-edge (B-23, hidden
  // system nav bar) `insets.bottom` is ~0, so a floor keeps the bar from gluing to the screen edge.
  // −10 от системного инсета (owner 2026-08-14: «нижний отступ слишком большой»): полный
  // home-indicator-инсет iOS (34) делал бар пузатым снизу; строка иконок при этом остаётся выше
  // зоны индикатора, наезжает на неё только пустое поле.
  const insets = useSafeAreaInsets();
  const tabBottomPad = Math.max(insets.bottom - 10, 8);
  // M-04: в леттербокс-окне (Android держит портретный лок, вписывая ~194 dp окно в повёрнутый
  // экран) на слот приходится ~39 dp, и подписи превращались в «Изб…» / «Проф…». Обрезанное
  // слово не значит ничего — иконки значат, поэтому ниже порога остаются они одни. Экранный
  // диктор при этом читает `title` вкладки, он от подписи не зависит. Порог стоит ниже любого
  // живого портрета: на 320 dp и шире бар выглядит ровно как раньше (см. lib/narrowLayout).
  const { width } = useWindowDimensions();
  const showTabLabels = tabLabelsVisible(width, SLOT_COUNT);
  // Load the profile once so `userId` (giver/receiver role) is available app-wide.
  useEffect(() => {
    void useProfile.getState().refresh();
  }, []);

  // Ширина строки бара: окно минус боковые инсеты, которые `BottomTabBar` кладёт в padding.
  const barInner = width - 2 * Math.max(insets.left, insets.right);
  const giveSlotTarget = bar.giveSlot ? barInner / SLOT_COUNT : 0;
  const giveSlotWidth = useSharedValue(giveSlotTarget);
  useEffect(() => {
    giveSlotWidth.value = withTiming(giveSlotTarget, {
      duration: dur.d2,
      easing: RE_EASE,
      reduceMotion: ReduceMotion.System,
    });
  }, [giveSlotTarget, giveSlotWidth]);
  // Диск и выемка: 0 = спрятаны (масштаб 0,6, прозрачно), 1 = на месте. Едут в такт слоту.
  const [reveal] = useState(() => new Animated.Value(bar.disc ? 1 : 0));
  useEffect(() => {
    Animated.timing(reveal, {
      toValue: bar.disc ? 1 : 0,
      duration: reduceMotion ? 0 : dur.d2,
      easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
      useNativeDriver: true,
    }).start();
  }, [bar.disc, reduceMotion, reveal]);
  const notchOpacity = tuck.interpolate({ inputRange: [0, 1], outputRange: [1, 0] });
  const discShift = {
    // Заплыв внутрь: вниз ровно на выступ над кромкой + 3dp воздуха, диск встаёт
    // в свой пустой слот заподлицо с соседями.
    translateY: tuck.interpolate({
      inputRange: [0, 1],
      outputRange: [0, GIVE_OUTER / 2 + GIVE_LIFT + 3],
    }),
  };
  const renderGiveSlot = (props: BottomTabBarButtonProps) => (
    <GiveSlotButton {...props} width={giveSlotWidth} open={bar.giveSlot} />
  );

  return (
    <View style={{ flex: 1 }}>
      <Tab.Navigator
        initialRouteName={initialTab}
        // iOS: таб-`animation` + отсоединение неактивных сцен даёт СЛУЧАЙНУЮ пустую сцену при
        // возврате на таб (react-native-screens#3550, react-navigation#12755 — «пустой профиль»).
        // Держим сцены прикреплёнными: 5 табов в памяти — приемлемая цена, анимация остаётся.
        detachInactiveScreens={false}
        screenListeners={{
          // Фокус «Отдать» и «мы на ленте» для диска, который живёт вне навигатора и
          // focused-пропа не получает.
          state: (e) => {
            const s = e.data?.state;
            if (!s) return;
            const name = s.routes[s.index]?.name;
            setGiveFocused(name === 'Give');
            setOnFeed(name === 'Feed');
            setOnWardrobe(name === 'Wardrobe');
          },
        }}
        screenOptions={{
          headerShown: false,
          tabBarActiveTintColor: color.primaryDeep,
          tabBarInactiveTintColor: color.muted,
          tabBarStyle: {
            backgroundColor: color.surface,
            borderTopColor: color.line,
            height: 54 + tabBottomPad,
            paddingBottom: tabBottomPad,
            paddingTop: 6,
          },
          // Бар над клавиатурой перекрывал поля ввода; попутный фикс из D-92-итераций, оставлен.
          tabBarHideOnKeyboard: true,
          // M-04: ниже порога слот физически не вмещает слово — остаются иконки.
          tabBarShowLabel: showTabLabels,
          // Подпись рисуем сами на всех слотах (а не через tabBarLabelStyle): пяти слотам нужны
          // обрезка в одну строку и потолок системного масштаба, а они задаются только компонентом.
          tabBarLabel: ({ color: c, children }) => <TabLabel color={c}>{children}</TabLabel>,
          // Tab switches animate so a screen doesn't just pop in: a small lateral shift + cross-fade
          // (directional, matches tab order), on our ease-out-expo curve. Reduced-motion → plain fade.
          animation: reduceMotion ? 'fade' : 'shift',
          transitionSpec: {
            animation: 'timing',
            config: {
              duration: reduceMotion ? dur.d1 : dur.d2,
              easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
            },
          },
        }}
      >
        <Tab.Screen
          name="Feed"
          component={FeedScreen}
          options={{
            title: 'Лента',
            tabBarIcon: ({ color: c, focused }) => (
              <Ionicons name={focused ? 'albums' : 'albums-outline'} size={24} color={c} />
            ),
          }}
        />
        <Tab.Screen
          name="Favorites"
          component={FavoritesScreen}
          options={{
            title: 'Избранное',
            tabBarIcon: ({ color: c, focused }) => <FavoritesTabIcon color={c} focused={focused} />,
          }}
        />
        {/* B-12: «Отдать» — обычный таб, как соседи: мгновенное переключение, без «назад», бар на
            месте. Контент — экран загрузки, и слот НАВСЕГДА покрашен в give-зелёный (DESIGN.md:
            зелёный = «отдаю»), чтобы читаться главным действием петли. Красим прямо на иконке и
            подписи, НЕ через tabBarActiveTintColor: RN читает его с фокусного экрана и красил бы
            весь бар в зелёный.
            D-92-финал (owner 2026-08-14, после четырёх итераций с кнопкой-действием): «будет просто
            5-й иконкой в навбаре, посередине — 2 слева 2 справа». Все леса плавающей кнопки снесены. */}
        <Tab.Screen
          name="Give"
          component={UploadItemScreen}
          options={{
            title: 'Отдать',
            // Слот пустой намеренно (owner 2026-08-14: «убери слово Отдать»): диск парит над баром
            // сам по себе, а слово только увеличивало зазор между ним и строкой подписей. Слот
            // остаётся живым — тап по пустому месту под диском тоже ведёт в форму.
            tabBarIcon: () => null,
            tabBarLabel: () => null,
            // D-0.18 (вариант Б): с флагом слот сам задаёт ширину (`GiveSlotButton`), а не делит
            // строку как `flex: 1`, — иначе четыре соседа не смогли бы занять его место.
            ...(SHOP_FEED ? { tabBarItemStyle: styles.giveItem, tabBarButton: renderGiveSlot } : null),
          }}
          listeners={({ navigation }) => ({
            // Вход в публикацию не измерялся ниоткуда: таргет `upload_start` лежал в серверном
            // allowlist и не эмитился ни одной строкой мобилки (находка гейтов D-92).
            // Слот классического бара ведёт в форму всегда (лицо «в шкаф» есть только у диска,
            // а `navigate` диска `tabPress` не шлёт — двойного счёта нет); повторный тап по уже
            // открытой форме ничего не открывает и не считается (аналитика v2).
            tabPress: () => {
              if (uploadStartOnPress('give', navigation.isFocused())) {
                track('client:tap', { target: 'upload_start' });
              }
            },
          })}
        />
        {/* D-92-амендмент: гардероб в баре. Условный рендер — при выключенном флаге бар просто
            четырёхслотовый, без дырки. Зелёным НЕ красим: по DESIGN.md зелёный это строго «отдаю».
            Иконка — ВЕШАЛКА (owner 2026-08-14): `file-tray-stacked` сливалась с `albums` у Ленты,
            обе читались как «стопка чего-то». Вешалка живёт только в MaterialCommunityIcons и
            только заливкой, парного outline у неё нет — состояние таба несёт цвет, как в барах,
            где иконки одноконтурные. */}
        {WARDROBE_ENABLED ? (
          <Tab.Screen
            name="Wardrobe"
            component={WardrobeScreen}
            options={{
              title: 'Гардероб',
              tabBarIcon: ({ color: c }) => (
                <MaterialCommunityIcons name="hanger" size={26} color={c} />
              ),
            }}
          />
        ) : null}
        <Tab.Screen
          name="Profile"
          component={ProfileScreen}
          options={{
            title: 'Профиль',
            tabBarIcon: ({ color: c, focused }) => (
              <Ionicons name={focused ? 'person-circle' : 'person-circle-outline'} size={26} color={c} />
            ),
          }}
        />
      </Tab.Navigator>
      {/* Диск «Отдать» — сестра бара, не его часть (касание за границами родителя, см. GiveDisc).
          Под ним ВПАДИНА: круг цвета бумаги (color.bg) с центром на кромке бара. Верхняя половина
          сливается с экраном (Screen красит фон ровно в bg) и невидима, нижняя ложится на полотно
          бара и читается вырезом в кромке — диск парит над ней с просветом GIVE_NOTCH_GAP по
          контуру. Чистые View, ноль нативных зависимостей — едет по OTA. Прячется с клавиатурой
          вместе с баром. */}
      {keyboardUp ? null : (
        <>
          {/* Впадина гаснет, пока диск внутри бара: вырез без парящей над ним кнопки — просто дыра.
              С `SHOP_FEED` гаснет и вместе с диском (`reveal`): на магазинных лентах выемки нет. */}
          <Animated.View
            style={[
              styles.giveDock,
              {
                left: `${GIVE_LEFT_PCT}%`,
                bottom: 54 + tabBottomPad - GIVE_NOTCH / 2 + GIVE_LIFT,
                opacity: SHOP_FEED ? Animated.multiply(notchOpacity, reveal) : notchOpacity,
              },
            ]}
            pointerEvents="none"
          >
            <View style={styles.giveNotch} />
          </Animated.View>
          {/* С `SHOP_FEED` диск проявляется из точки с усадкой 0,6→1 и прозрачностью при входе в
              Даром и так же уходит на Shop/Kids; спрятанный — выключен для пальца и диктора. */}
          <Animated.View
            style={[
              styles.giveDock,
              styles.giveDockTop,
              {
                left: `${GIVE_LEFT_PCT}%`,
                bottom: 54 + tabBottomPad - GIVE_OUTER / 2 + GIVE_LIFT,
                transform: SHOP_FEED
                  ? [
                      discShift,
                      { scale: reveal.interpolate({ inputRange: [0, 1], outputRange: [0.6, 1] }) },
                    ]
                  : [discShift],
                ...(SHOP_FEED ? { opacity: reveal } : null),
              },
            ]}
            pointerEvents={SHOP_FEED && !bar.disc ? 'none' : 'box-none'}
            {...(SHOP_FEED
              ? {
                  accessibilityElementsHidden: !bar.disc,
                  importantForAccessibility: bar.disc ? 'auto' : 'no-hide-descendants',
                }
              : null)}
          >
            <GiveDisc
              focused={giveFocused}
              flip={flip}
              mode={onWardrobe ? 'wardrobe' : 'give'}
              onPress={() =>
                onWardrobe
                  ? nav.navigate('Tabs', { screen: 'Wardrobe', params: { addSeq: Date.now() } })
                  : nav.navigate('Tabs', { screen: 'Give' })
              }
            />
          </Animated.View>
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  // Метрики подписи — бывший tabBarLabelStyle, теперь внутри TabLabel (см. его коммент).
  label: { fontFamily: font.medium, fontSize: 11, textAlign: 'center' },
  // D-0.18: слот «Отдать» с флагом. Обёртка `BottomTabItem` перестаёт делить строку (`flex: 0`)
  // и обнимает кнопку, ширину которой ведёт `GiveSlotButton`; `overflow` режет её на нуле.
  giveItem: { flex: 0 },
  giveSlot: { flex: 1, overflow: 'hidden' },
  giveSlotTap: { flex: 1 },
  // Док: нулевой по ширине якорь в центре слота; тапы вокруг контента не ловит.
  // `elevation` тут стоит РАДИ ПОРЯДКА НАЛОЖЕНИЯ, а не ради тени — теневых свойств
  // (shadowColor/Opacity/Radius/Offset) в этих стилях нет, и на iOS диск не отбрасывает ничего.
  // Но на Android `elevation` обязан нарисовать тень, отказаться нельзя, — и вокруг диска
  // появлялся ореол, которого никто не заказывал (owner 2026-08-18, только на Android).
  // `shadowColor: 'transparent'` гасит именно эту тень, оставляя z-порядок на месте.
  // NB: цвет elevation-тени Android учитывает с API 28; на более старых ореол останется.
  giveDock: {
    position: 'absolute',
    width: 0,
    alignItems: 'center',
    zIndex: 15,
    elevation: 10,
    shadowColor: 'transparent',
  },
  giveDockTop: { zIndex: 20, elevation: 12, shadowColor: 'transparent' },
  // Впадина в кромке бара — круг цвета БУМАГИ (bg, не surface): сверху сливается с экраном,
  // снизу читается вырезом в полотне бара, между ней и диском остаётся просвет «парения».
  giveNotch: {
    width: GIVE_NOTCH,
    height: GIVE_NOTCH,
    borderRadius: GIVE_NOTCH / 2,
    backgroundColor: color.bg,
  },
  // Диск (см. GiveDisc). Кольцо — полотно бара, дальше просвет впадины. Плюс — два absolute-бара,
  // пропорция штриха глифовая (0.461 диаметра): 20×3 при диске 44.
  giveDisc: {
    position: 'absolute',
    top: 0,
    left: 0,
    width: GIVE_OUTER,
    height: GIVE_OUTER,
    borderRadius: GIVE_OUTER / 2,
    backfaceVisibility: 'hidden',
    borderWidth: GIVE_RING,
    borderColor: color.surface,
    backgroundColor: color.give,
    alignItems: 'center',
    justifyContent: 'center',
  },
  giveDiscOn: { backgroundColor: color.giveDeep },
  // Коробка оборота: оба лица лежат в ней абсолютом, вращается каждое своё (см. GiveDisc).
  discBox: { width: GIVE_OUTER, height: GIVE_OUTER },
  // Лицо «в шкаф»: графит primary-кнопок, повёрнуто на 180° и спрятано, пока диск смотрит
  // лицом «Отдать». `backfaceVisibility` — на обоих лицах через giveDisc.
  closetDisc: { backgroundColor: color.btnBg },
  // Плюс на груди: центр тела футболки у глифа `shirt` лежит чуть ниже центра диска.
  closetPlusH: {
    position: 'absolute',
    width: 10,
    height: 2,
    borderRadius: 1,
    backgroundColor: color.btnBg,
    transform: [{ translateY: 3 }],
  },
  closetPlusV: {
    position: 'absolute',
    width: 2,
    height: 10,
    borderRadius: 1,
    backgroundColor: color.btnBg,
    transform: [{ translateY: 3 }],
  },
  givePlusH: { position: 'absolute', width: 20, height: 3, borderRadius: 1.5, backgroundColor: color.surface },
  givePlusV: { position: 'absolute', width: 3, height: 20, borderRadius: 1.5, backgroundColor: color.surface },
  // D-89 reduce-motion фолбэк: статичная точка вместо пульса (паттерн triggerDot из FeedScreen).
  unreadDot: {
    position: 'absolute',
    top: -1,
    right: -3,
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: color.accent,
    borderWidth: 1.5,
    borderColor: color.surface, // окантовка полотном — точка читается поверх любой иконки
  },
  pulseDot: {
    position: 'absolute',
    top: -1,
    right: -3,
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: color.primaryDeep, // в тон активного таба, не радужный accent
    borderWidth: 1.5,
    borderColor: color.surface,
  },
});
