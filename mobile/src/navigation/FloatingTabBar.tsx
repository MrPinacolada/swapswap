/* eslint-disable react-hooks/immutability -- shared value круга пишется из колбэка нажатия по
   замыслу (Reanimated); правило React Compiler этого не моделирует. */
import { BottomTabBarHeightCallbackContext, BottomTabBarHeightContext } from '@react-navigation/bottom-tabs';
import type { BottomTabBarProps } from '@react-navigation/bottom-tabs';
import { useCallback, useContext, useEffect, useRef, useState } from 'react';
import {
  Animated,
  Easing,
  Keyboard,
  Pressable,
  StyleSheet,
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
import { windowFit } from '../lib/narrowLayout';
import { Phosphor } from '../lib/phosphor';
import { TAB_BAR_FLOATING, uploadStartOnPress } from '../lib/tabBar';
import { track } from '../lib/telemetry';
import { color, dur, easeOut, shadow } from '../theme';

/** Метрики бара: обычные и для узкого окна M-04 (~194dp), где пилюля берёт все пять слотов. */
// Высота 58: референс 64, owner 2026-09-14 пробовал −20 % (52), вернул и попросил −10 %.
const METRICS = {
  regular: { barH: 58, activeD: 44, icon: 22, side: 16, gap: 12, discIcon: 26 },
  compact: { barH: 50, activeD: 36, icon: 19, side: 8, gap: 0, discIcon: 22 },
} as const;

/** Полотно пилюли и диска: «мутное зеркало» (owner 2026-09-14). Бар лежит ПОВЕРХ экрана, списки
 *  уезжают под него, и полупрозрачное белое читается матовым стеклом над контентом. Настоящего
 *  блюра нет: expo-blur не в бинарниках 0.1.0/0.1.1, только альфа; когда приедет в следующей
 *  нативной сборке, под пилюлю встаёт BlurView, а эта заливка остаётся его подложкой.
 *  0.9, не 0.8: без размытия контуры фото под стеклом читались как предметы, перекрывающие
 *  иконки (owner поймал такой кадр на гардеробе: светлое фото под диском «в шкаф»). */
const GLASS = 'rgba(255,255,255,0.9)';

/**
 * Высота бара для экранов под ним: списки добавляют её к нижнему отступу контента, чтобы последний
 * ряд дочитывался над стеклом, а лента отдаёт её корню экрана (там бар непрозрачный). Вне таб-
 * навигатора (пушнутые экраны) даёт 0. Под классическим баром (`lib/tabBar.ts`) тоже 0: он стоит в
 * потоке вёрстки и ничего не перекрывает, а контекст высоты бара отдаёт число и там.
 */
export function useTabBarInset(): number {
  const h = useContext(BottomTabBarHeightContext) ?? 0;
  return TAB_BAR_FLOATING ? h : 0;
}

// Две кривые одной формы: RN Animated (оборот и нажатие диска) и Reanimated (круг в пилюле).
const EASE = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const RE_EASE = ReEasing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);

export type DiscMode = 'give' | 'wardrobe';

/**
 * Плавающий таб-бар по референсу владельца (2026-09-14): пилюля с четырьмя иконками без подписей,
 * активная на круге чернил, и отдельный круг «Отдать» справа. Иконки одной коллекции (Phosphor,
 * см. lib/phosphor.ts).
 *
 * Что изменилось против прежнего бара (react-navigation по умолчанию + диск над кромкой):
 * - подписей нет, имена вкладок остались только скринридеру (`accessibilityLabel` = title);
 * - диск «Отдать» больше не парит над кромкой и не заплывает внутрь: у него своё место всегда,
 *   отдельный круг той же высоты, что пилюля. Впадина в кромке, подъём и заплыв сняты. Оборот
 *   лица (owner 2026-09-08: на гардеробе диск это «добавить вещь в шкаф») остался;
 * - бар стоит в потоке вёрстки, а не поверх контента: экраны кончаются над ним, фон области
 *   это та же бумага, поэтому пилюля читается парящей и без наложения на колоду.
 *
 * Узкое окно M-04 (~194dp): отдельному кругу места нет, «Отдать» встаёт пятым слотом в пилюлю.
 */
export function FloatingTabBar({ state, descriptors, navigation }: BottomTabBarProps) {
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const compact = windowFit(width).narrow;
  const m = compact ? METRICS.compact : METRICS.regular;
  const reduceMotion = useReducedMotion();

  // Бар над клавиатурой перекрывал поля ввода (D-92-итерации): с клавиатурой его нет.
  const [keyboardUp, setKeyboardUp] = useState(false);
  useEffect(() => {
    const show = Keyboard.addListener('keyboardDidShow', () => setKeyboardUp(true));
    const hide = Keyboard.addListener('keyboardDidHide', () => setKeyboardUp(false));
    return () => {
      show.remove();
      hide.remove();
    };
  }, []);

  // Высота бара уезжает в навигатор: экраны читают её через useTabBarInset (бар лежит поверх
  // них абсолютом, места в потоке не занимает).
  const reportHeight = useContext(BottomTabBarHeightCallbackContext);

  // Слоты пилюли: все вкладки, кроме «Отдать» (она живёт диском). В узком окне диск встаёт слотом.
  const routes = state.routes;
  const activeName = routes[state.index]?.name;
  // На ленте под баром бумага, карточка кончается над ним (owner: стекло «везде, кроме ленты»).
  const onFeed = activeName === 'Feed';
  const slotRoutes = compact ? routes : routes.filter((r) => r.name !== 'Give');
  const activeSlot = slotRoutes.findIndex((r) => r.name === activeName);
  const giveFocused = activeName === 'Give';
  // Owner 2026-09-08: на табе гардероба диск переиспользуется как «добавить вещь в шкаф»:
  // плавающая пилюля «+ Добавить вещь» закрывала грид, а второй «＋» на одном экране путал.
  const discMode: DiscMode = activeName === 'Wardrobe' ? 'wardrobe' : 'give';
  // Единственная точка `upload_start` плавающего бара: и диск, и пятый слот узкого окна приходят
  // сюда. Слушателя `tabPress` у «Отдать» больше нет — он срабатывал и в лице «в шкаф».
  const onDiscPress = useCallback(
    (mode: DiscMode) => {
      if (uploadStartOnPress(mode, giveFocused)) track('client:tap', { target: 'upload_start' });
      if (mode === 'wardrobe') navigation.navigate('Wardrobe', { addSeq: Date.now() });
      else navigation.navigate('Give');
    },
    [navigation, giveFocused],
  );

  // Круг активного слота едет между слотами: позиция в слотах, дробная в дороге. На «Отдать»
  // (не слот) он не едет никуда, а гаснет на месте (`shown`): с профиля до левого края это
  // проезд через всю пилюлю, и он читался как баг (owner 2026-09-14). Обратно круг проявляется
  // сразу в нужном слоте.
  const pos = useSharedValue(Math.max(0, activeSlot));
  const shown = useSharedValue(activeSlot < 0 ? 0 : 1);
  const [slotW, setSlotW] = useState(0);
  // Куда круг уже послан. Круг трогается вместе с новым состоянием навигации, а не из нажатия:
  // пробовали стартовать из нажатия (2026-09-14), но смена таба стоит JS-потоку 100…400 мс в
  // дебаге (Favorites и Wardrobe перечитывают данные на фокусе и перерисовывают списки, трасса
  // Time Profiler), и круг, ушедший вперёд экрана, делал эту задержку видимой: две стадии вместо
  // одной читались как лаг. Повторный посыл в ту же цель не перезапускает анимацию.
  const sentRef = useRef(activeSlot < 0 ? -1 : activeSlot);
  const send = useCallback(
    (slot: number) => {
      if (sentRef.current === slot) return;
      const wasHidden = sentRef.current < 0;
      sentRef.current = slot;
      // Тайминг, не пружина: тот же d2 и та же кривая, что у сдвига сцен, круг и экран едут вместе.
      const timing = {
        duration: reduceMotion ? 0 : dur.d2,
        easing: RE_EASE,
        reduceMotion: ReduceMotion.System,
      };
      if (slot < 0) {
        shown.value = withTiming(0, timing);
        return;
      }
      if (wasHidden) {
        // Из «Отдать»: не ехать из старого слота, встать в новый и проявиться там.
        pos.value = slot;
        shown.value = withTiming(1, timing);
        return;
      }
      pos.value = withTiming(slot, timing);
    },
    [pos, shown, reduceMotion],
  );
  useEffect(() => {
    send(activeSlot < 0 ? -1 : activeSlot);
  }, [activeSlot, send]);
  const circleStyle = useAnimatedStyle(
    () => ({
      opacity: shown.value,
      transform: [{ translateX: pos.value * slotW + (slotW - m.activeD) / 2 }],
    }),
    [slotW, m.activeD],
  );

  if (keyboardUp) return null;

  // Снизу: системный инсет минус 10 (owner 2026-08-14: полный инсет делал бар пузатым), пол 10.
  // Итог на iPhone с индикатором: 8 + 58 + 24 = 90 против прежних 78 (+12), на Android без
  // инсета 76 против 62 (+14). Экраны стоят над баром в потоке, колода и грид ужимаются сами.
  const bottomPad = Math.max(insets.bottom - 10, 10);

  return (
    <View
      style={[
        styles.root,
        onFeed && styles.rootPaper,
        { paddingBottom: bottomPad, paddingHorizontal: m.side, gap: m.gap },
      ]}
      onLayout={(e) => reportHeight?.(e.nativeEvent.layout.height)}
    >
      {/* Стекло с тенью лежит ОТДЕЛЬНЫМ статичным слоем под содержимым. iOS считает тень по
          альфа-маске слоя, и если в том же слое едет круг, тень пересчитывается каждый кадр
          (офскрин-проход на всю пилюлю), анимация лагает. Пустой слой без детей CoreAnimation
          кеширует, `shouldRasterizeIOS` закрепляет это битмапом. Клипа на содержимом нет: круг
          больше не уезжает за кромку (на «Отдать» гаснет на месте), а overflow hidden со
          скруглением заставлял бы iOS рендерить пилюлю офскрин на каждом кадре движения. */}
      <View style={[styles.pill, { height: m.barH }]}>
        <View
          style={[styles.glass, { borderRadius: m.barH / 2 }]}
          pointerEvents="none"
          shouldRasterizeIOS
        />
        <View
          style={[styles.pillClip, { borderRadius: m.barH / 2 }]}
          accessibilityRole="tablist"
          onLayout={(e) => setSlotW(e.nativeEvent.layout.width / Math.max(1, slotRoutes.length))}
        >
          <Reanimated.View
            pointerEvents="none"
            style={[
              styles.circle,
              {
                width: m.activeD,
                height: m.activeD,
                borderRadius: m.activeD / 2,
                top: (m.barH - m.activeD) / 2,
              },
              circleStyle,
            ]}
          />
          {slotRoutes.map((route, i) => {
            const { options } = descriptors[route.key] ?? {};
            const focused = i === activeSlot;
            const isGive = route.name === 'Give';
            const label =
              typeof options?.tabBarLabel === 'string'
                ? options.tabBarLabel
                : (options?.title ?? route.name);
            const onPress = () => {
              const event = navigation.emit({
                type: 'tabPress',
                target: route.key,
                canPreventDefault: true,
              });
              if (isGive) {
                haptics.tick();
                onDiscPress(discMode);
                return;
              }
              if (!focused && !event.defaultPrevented) navigation.navigate(route.name);
            };
            return (
              <Pressable
                key={route.key}
                onPress={onPress}
                style={styles.slot}
                accessibilityRole="tab"
                accessibilityState={{ selected: focused }}
                accessibilityLabel={isGive ? discLabel(discMode) : label}
                testID={options?.tabBarButtonTestID}
              >
                {isGive ? (
                  <DiscFace
                    mode={discMode}
                    size={m.icon + 2}
                    tint={focused ? color.surface : undefined}
                  />
                ) : (
                  <SlotIcon
                    render={options?.tabBarIcon}
                    size={m.icon}
                    slot={i}
                    pos={pos}
                    shown={shown}
                  />
                )}
              </Pressable>
            );
          })}
        </View>
      </View>
      {compact ? null : (
        <GiveDisc
          mode={discMode}
          focused={giveFocused}
          size={m.barH}
          iconSize={m.discIcon}
          reduceMotion={reduceMotion}
          onPress={() => {
            haptics.tick();
            // `upload_start` решает `onDiscPress`: в режиме шкафа `wardrobe_add_open` шлёт сама
            // шторка (знаменатель воронки заведения), а вход в публикацию тут был бы ложным.
            onDiscPress(discMode);
          }}
        />
      )}
    </View>
  );
}

function discLabel(mode: DiscMode): string {
  return mode === 'wardrobe' ? 'Добавить вещь в гардероб' : 'Отдать вещь';
}

/**
 * Иконка слота в двух слоях: приглушённая и белая, кроссфейд по положению круга. Иначе иконка
 * становилась бы белой мгновенно и пропадала на пилюле, пока круг ещё едет к ней.
 */
function SlotIcon({
  render,
  size,
  slot,
  pos,
  shown,
}: {
  render: ((p: { focused: boolean; color: string; size: number }) => React.ReactNode) | undefined;
  size: number;
  slot: number;
  pos: SharedValue<number>;
  shown: SharedValue<number>;
}) {
  // Белый слой виден ровно настолько, насколько круг под ним: и по положению, и по видимости.
  const onStyle = useAnimatedStyle(
    () => ({ opacity: Math.max(0, 1 - Math.abs(pos.value - slot)) * shown.value }),
    [slot],
  );
  const offStyle = useAnimatedStyle(
    () => ({ opacity: 1 - Math.max(0, 1 - Math.abs(pos.value - slot)) * shown.value }),
    [slot],
  );
  if (!render) return null;
  return (
    <View style={styles.iconBox}>
      <Reanimated.View style={offStyle}>
        {render({ focused: false, color: color.muted, size })}
      </Reanimated.View>
      {/* Белый слой всегда рендерится как активный: у него нет ни пульса, ни точек, он только
          принимает круг. Иначе сердце D-89 било бы двумя петлями RN Animated на главном потоке. */}
      <Reanimated.View style={[styles.iconOn, onStyle]}>
        {render({ focused: true, color: color.surface, size })}
      </Reanimated.View>
    </View>
  );
}

/** Лицо диска: зелёный плюс «Отдать» или футболка с плюсом «в шкаф». `tint` перекрашивает под круг. */
function DiscFace({ mode, size, tint }: { mode: DiscMode; size: number; tint?: string }) {
  if (mode === 'wardrobe') {
    return (
      <View style={styles.face}>
        <Phosphor name="t-shirt" size={size} color={tint ?? color.ink} />
        {/* Плюс в середине футболки (owner 2026-09-08: одна вещь без плюса читалась как
            «гардероб», а не «добавить»). Штрих тот же, что у контура иконки. */}
        <View
          style={[styles.shirtPlusH, { width: size * 0.36, backgroundColor: tint ?? color.ink }]}
        />
        <View
          style={[styles.shirtPlusV, { height: size * 0.36, backgroundColor: tint ?? color.ink }]}
        />
      </View>
    );
  }
  return <Phosphor name="plus" size={size} color={tint ?? color.give} />;
}

/**
 * Круг «Отдать» справа от пилюли. Два лица: плюс «Отдать» и футболка «в шкаф». Смена лица это
 * кроссфейд с усадкой (уходящее гаснет и сжимается, приходящее растёт и проявляется, с нахлёстом
 * по времени), а не оборот rotateY, как у прежнего диска: там крутилась непрозрачная монета, а
 * здесь стекло статично и вращались бы одни глифы, и на 90° кадр пустел, что читалось морганием
 * (owner 2026-09-14). Reduce-motion: только кроссфейд. На фокусе таба «Отдать» круг заливается
 * зелёным (единственная роль зелёного по DESIGN.md), плюс становится белым.
 */
function GiveDisc({
  mode,
  focused,
  size,
  iconSize,
  reduceMotion,
  onPress,
}: {
  mode: DiscMode;
  focused: boolean;
  size: number;
  iconSize: number;
  reduceMotion: boolean;
  onPress: () => void;
}) {
  const face = mode === 'wardrobe' ? 1 : 0;
  const [flip] = useState(() => new Animated.Value(face));
  const [press] = useState(() => new Animated.Value(0));
  const faceRef = useRef(face);
  useEffect(() => {
    if (faceRef.current === face) return;
    faceRef.current = face;
    Animated.timing(flip, {
      toValue: face,
      duration: reduceMotion ? 0 : dur.d2,
      easing: EASE,
      useNativeDriver: true,
    }).start();
  }, [face, flip, reduceMotion]);

  // Нахлёст: уходящее лицо гаснет к 0.55, приходящее проявляется с 0.45, пустого кадра нет.
  const faceGive = {
    opacity: flip.interpolate({ inputRange: [0, 0.55, 1], outputRange: [1, 0, 0] }),
    transform: reduceMotion
      ? []
      : [{ scale: flip.interpolate({ inputRange: [0, 1], outputRange: [1, 0.6] }) }],
  };
  const faceCloset = {
    opacity: flip.interpolate({ inputRange: [0, 0.45, 1], outputRange: [0, 0, 1] }),
    transform: reduceMotion
      ? []
      : [{ scale: flip.interpolate({ inputRange: [0, 1], outputRange: [0.6, 1] }) }],
  };
  const animate = (to: number): void => {
    Animated.timing(press, {
      toValue: to,
      duration: dur.d1,
      easing: EASE,
      useNativeDriver: true,
    }).start();
  };
  // Reduce-motion: гасим только прозрачностью, масштаб тоже движение.
  const scale = reduceMotion
    ? 1
    : press.interpolate({ inputRange: [0, 1], outputRange: [1, 0.94] });
  const opacity = reduceMotion
    ? press.interpolate({ inputRange: [0, 1], outputRange: [1, 0.75] })
    : 1;
  const round = { width: size, height: size, borderRadius: size / 2 };

  return (
    <Pressable
      onPressIn={() => animate(1)}
      onPressOut={() => animate(0)}
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={discLabel(mode)}
      accessibilityHint={
        mode === 'wardrobe'
          ? 'Открывает выбор: из галереи или снять камерой'
          : 'Открывает форму: фото, категория, публикация'
      }
      hitSlop={4}
    >
      <Animated.View style={[round, { transform: [{ scale }], opacity }]}>
        {/* Стекло с тенью отдельным статичным слоем, как у пилюли: лица меняются над ним. */}
        <View
          style={[styles.glass, round, focused && styles.discOn]}
          pointerEvents="none"
          shouldRasterizeIOS
        />
        <Animated.View style={[styles.disc, round, faceGive]}>
          <DiscFace mode="give" size={iconSize} tint={focused ? color.surface : undefined} />
        </Animated.View>
        <Animated.View style={[styles.disc, round, faceCloset]}>
          <DiscFace mode="wardrobe" size={iconSize} />
        </Animated.View>
      </Animated.View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  // Бар лежит поверх экрана: списки уезжают под стекло. Область прозрачная, кроме ленты.
  root: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    flexDirection: 'row',
    alignItems: 'center',
    paddingTop: 8,
  },
  rootPaper: { backgroundColor: color.bg },
  pill: { flex: 1 },
  glass: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: GLASS,
    ...shadow.float,
  },
  pillClip: { flex: 1, flexDirection: 'row' },
  // Круг активного слота: глубокая роза, не чернила референса (owner 2026-09-14, по замечанию
  // ux-гейта: графит в системе зарезервирован под действие, а это состояние «ты здесь»).
  circle: { position: 'absolute', left: 0, backgroundColor: color.primaryDeep },
  slot: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  iconBox: { alignItems: 'center', justifyContent: 'center' },
  iconOn: { position: 'absolute' },
  face: { alignItems: 'center', justifyContent: 'center' },
  // Плюс на груди футболки: тело глифа `t-shirt` лежит чуть ниже центра.
  shirtPlusH: {
    position: 'absolute',
    height: 1.5,
    borderRadius: 1,
    transform: [{ translateY: 2 }],
  },
  shirtPlusV: {
    position: 'absolute',
    width: 1.5,
    borderRadius: 1,
    transform: [{ translateY: 2 }],
  },
  disc: {
    position: 'absolute',
    top: 0,
    left: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  discOn: { backgroundColor: color.give },
});
