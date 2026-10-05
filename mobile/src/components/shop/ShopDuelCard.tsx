import { Ionicons, MaterialCommunityIcons } from '@expo/vector-icons';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Linking, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  cancelAnimation,
  Easing,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withSequence,
  withTiming,
} from 'react-native-reanimated';
import type { LayoutChangeEvent } from 'react-native';

import { getShopProduct, productOut } from '../../api/shop';
import { reportAppMetricaEvent } from '../../lib/appMetrica';
import { haptics } from '../../lib/haptics';
import { adMarkLine, formatRub, SHOP_COPY } from '../../lib/shopScreen';
import { useShop } from '../../store/shop';
import { color, font, radius } from '../../theme';
import type { ShopProductCard } from '../../types/shop';
import type { ShopDuel } from '../../types/shopApi';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';

export type DuelSide = 'left' | 'right';

interface Props {
  duel: ShopDuel;
  /** Выбор (`photo` — тап по фото, `label` — действие скринридера). Зовётся после подсветки. */
  onPick: (side: DuelSide, via: 'photo' | 'label') => void;
  onBoth: () => void;
  /** «Передумала» на итоге: назад к паре. */
  onUndo: () => void;
  /** Что выбрано сейчас (стор дуэли): есть — карточка показывает итог. */
  chosen: DuelSide | null;
}

/** Сколько держится подсветка выбранной перед итогом: глаз должен успеть увидеть, что выбор принят. */
const PICK_HOLD_MS = 420;

export const DUEL_COPY = {
  kicker: 'Из твоих сохранённых',
  title: 'Если одну, то какую?',
  or: 'или',
  both: 'Обе нравятся',
  resultKicker: 'Твой выбор',
  chosen: 'Выбрала',
  undo: 'Передумала',
} as const;

/**
 * Карточка-дуэль в колоде Shop (владелец 04–05.10, холст «Shop: дуэль», кадры 01–03).
 *
 * Карточка колоды, а не шторка: свайп ловит дека (`ShopSwipeDeck.insert`), и свайп в любую
 * сторону значит «пропустить», и с пары, и с итога. Кнопок ✕ и ♥ под ней нет, подсказок про
 * свайп тоже (владелец 05.10).
 *
 * Пара веером (вариант Б, выбор владельца): две карточки внахлёст с небольшим наклоном и кругом
 * «или» между ними. Выбирают тапом по вещи; строки «Эту или эту» нет (владелец 05.10: «пусть
 * догадаются»), подсказку даёт палец, который нажимает на одну вещь и на другую (`TapHint`). Под
 * фото название вещи, а не магазина.
 *
 * Итог — выбранная крупно с меткой «Выбрала», название, цена и «В магазин». Кнопка появляется
 * только вместе с пометкой рекламы и erid: уход в магазин — реклама (legal 05.10, как в шторке
 * примерки), строка приезжает с экрана товара. «Дальше» нет (владелец 05.10): с итога уходят
 * свайпом, как с любой карточки.
 */
export function ShopDuelCard({ duel, onPick, onBoth, onUndo, chosen }: Props) {
  // Подсветка выбранной до итога: глаз должен успеть увидеть, что выбор принят.
  const [picked, setPicked] = useState<DuelSide | null>(null);
  // Палец-подсказка — один раз на карточку: после «Передумала» человек уже знает, что тапать.
  const [hinted, setHinted] = useState(false);
  const hold = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => {
    if (hold.current) clearTimeout(hold.current);
  }, []);

  const pick = useCallback(
    (side: DuelSide, via: 'photo' | 'label') => {
      if (picked || chosen) return;
      haptics.commit();
      setPicked(side);
      setHinted(true);
      hold.current = setTimeout(() => onPick(side, via), PICK_HOLD_MS);
    },
    [picked, chosen, onPick],
  );
  const undo = useCallback(() => {
    haptics.tick();
    setPicked(null);
    setHinted(true);
    onUndo();
  }, [onUndo]);

  if (chosen) {
    return <DuelResult product={chosen === 'left' ? duel.left : duel.right} onUndo={undo} />;
  }

  return (
    <View style={styles.card}>
      <Text style={styles.kicker}>{DUEL_COPY.kicker}</Text>
      <Text style={styles.title}>{DUEL_COPY.title}</Text>
      <Fan duel={duel} picked={picked} hint={!hinted} onPick={(side) => pick(side, 'photo')} />
      <Button
        label={DUEL_COPY.both}
        variant="ghost"
        onPress={() => {
          if (picked) return;
          haptics.commit();
          onBoth();
        }}
        style={styles.both}
      />
    </View>
  );
}

/** Две вещи веером. Размер считается от места, которое осталось карточке на этом телефоне. */
function Fan({
  duel,
  picked,
  hint,
  onPick,
}: {
  duel: ShopDuel;
  picked: DuelSide | null;
  hint: boolean;
  onPick: (side: DuelSide) => void;
}) {
  const [box, setBox] = useState<{ w: number; h: number } | null>(null);
  const onLayout = (e: LayoutChangeEvent) => {
    const { width, height } = e.nativeEvent.layout;
    setBox({ w: width, h: height });
  };
  // Карточка вещи — 56 % ширины; высота по пропорции кадра, но не выше коробки с запасом на наклон.
  const w = box ? box.w * 0.56 : 0;
  const h = box ? Math.min(w * 1.45, box.h - 28) : 0;
  return (
    <View style={styles.fan} onLayout={onLayout}>
      {box ? (
        <>
          <FanItem
            product={duel.left}
            style={{ left: -4, top: 22, width: w, height: h, transform: [{ rotate: '-7deg' }] }}
            state={picked == null ? 'idle' : picked === 'left' ? 'on' : 'off'}
            onPress={() => onPick('left')}
          />
          <FanItem
            product={duel.right}
            style={{ right: -4, top: 4, width: w, height: h, transform: [{ rotate: '6deg' }] }}
            state={picked == null ? 'idle' : picked === 'right' ? 'on' : 'off'}
            onPress={() => onPick('right')}
          />
          {/* Круг «или» между вещами (холст, кадр 01; владелец 05.10: «вернуть, как было»). */}
          {/* Кольцо — белый круг под тёмным, а не `borderWidth`: обводка по краю круга давала
              неровное кольцо и сбитый по вертикали текст (владелец 05.10). */}
          <View style={[styles.orRing, { top: h * 0.42 }]} pointerEvents="none">
            <View style={styles.orDot}>
              <Text style={styles.orText}>{DUEL_COPY.or}</Text>
            </View>
          </View>
          {hint && picked == null ? <TapHint w={box.w} y={h * 0.62} /> : null}
        </>
      ) : null}
    </View>
  );
}

/**
 * Подсказка «вещь выбирают тапом» (владелец 05.10: «пальчик, который показывает»): палец
 * появляется над левой вещью, нажимает (круг-волна), переезжает к правой, нажимает там и гаснет.
 * Один раз на показ карточки; после выбора не рисуется. «Уменьшение движения» — подсказки нет.
 */
const HINT_START_MS = 700;
const HINT_PRESS_MS = 140;
const HINT_MOVE_MS = 520;

function TapHint({ w, y }: { w: number; y: number }) {
  const reduced = useReducedMotion();
  const x = useSharedValue(0);
  const shown = useSharedValue(0);
  const press = useSharedValue(0);
  useEffect(() => {
    if (reduced) return;
    const tap = () =>
      withSequence(
        withTiming(1, { duration: HINT_PRESS_MS, easing: Easing.out(Easing.quad) }),
        withTiming(0, { duration: HINT_PRESS_MS * 2, easing: Easing.out(Easing.quad) }),
      );
    shown.value = withDelay(
      HINT_START_MS,
      withSequence(
        withTiming(1, { duration: 200 }),
        withDelay(HINT_PRESS_MS * 3 + HINT_MOVE_MS + HINT_PRESS_MS * 3 + 300, withTiming(0, { duration: 260 })),
      ),
    );
    press.value = withDelay(
      HINT_START_MS + 260,
      withSequence(tap(), withDelay(HINT_MOVE_MS + 80, tap())),
    );
    x.value = withDelay(
      HINT_START_MS + 260 + HINT_PRESS_MS * 3 + 40,
      withTiming(1, { duration: HINT_MOVE_MS, easing: Easing.inOut(Easing.cubic) }),
    );
    return () => {
      cancelAnimation(x);
      cancelAnimation(shown);
      cancelAnimation(press);
    };
  }, [reduced, x, shown, press]);

  const left = w * 0.3 - 22;
  const right = w * 0.7 - 22;
  const hand = useAnimatedStyle(() => ({
    opacity: shown.value,
    transform: [
      { translateX: left + (right - left) * x.value },
      { translateY: y + 6 * press.value },
      { scale: 1 - 0.12 * press.value },
    ],
  }));
  const wave = useAnimatedStyle(() => ({
    opacity: 0.9 * press.value * shown.value,
    transform: [{ scale: 0.6 + 0.9 * press.value }],
  }));
  if (reduced) return null;
  return (
    <Animated.View style={[styles.hint, hand]} pointerEvents="none" importantForAccessibility="no-hide-descendants">
      <Animated.View style={[styles.ripple, wave]} />
      <MaterialCommunityIcons name="gesture-tap" size={48} color={color.white} style={styles.finger} />
    </Animated.View>
  );
}

function FanItem({
  product,
  style,
  state,
  onPress,
}: {
  product: ShopProductCard;
  style: object;
  state: 'idle' | 'on' | 'off';
  onPress: () => void;
}) {
  const photo = product.pictures[0];
  return (
    <View style={[styles.itemBox, style]}>
      <View style={StyleSheet.absoluteFill}>
        <Pressable
      onPress={onPress}
      style={[styles.item, state === 'on' && styles.itemOn, state === 'off' && styles.itemOff]}
      accessibilityRole="button"
      accessibilityLabel={`Выбрать: ${product.title}, ${formatRub(product.price)}, ${product.store.name}`}
    >
      {/* Фото сверху, название под ним на светлом поле, как подпись у полароида: градиентов в
          сборке нет, а полупрозрачные полосы по фото читались серыми плитами (владелец 05.10). */}
      <View style={styles.photo}>
        {photo ? <Img uri={photo} style={StyleSheet.absoluteFill} contentPosition="top" /> : null}
        <View style={styles.price}>
          <Text style={styles.priceText}>{formatRub(product.price)}</Text>
        </View>
      </View>
      <Text style={styles.name} numberOfLines={2}>
        {product.title}
      </Text>
        </Pressable>
      </View>
    </View>
  );
}

function DuelResult({ product, onUndo }: { product: ShopProductCard; onUndo: () => void }) {
  const [adLine, setAdLine] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true;
    getShopProduct(product.id)
      .then((detail) => {
        if (alive) setAdLine(adMarkLine(detail));
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [product.id]);

  const goOut = useCallback(() => {
    if (busy) return;
    setBusy(true);
    setFailed(false);
    haptics.commit();
    // `duel` — метка «ушла с итога дуэли» в событии ухода (бэк: SHOP_OUT_ENTRIES).
    productOut(product.id, null, 'duel')
      .then(({ url }) => {
        // Security 21.09 (M-2): ссылка из фида магазина; в системный браузер только http(s).
        if (!/^https?:\/\//i.test(url)) throw new Error('bad_scheme');
        return Linking.openURL(url);
      })
      .then(() => {
        reportAppMetricaEvent('shop_out');
        useShop
          .getState()
          .noteOut({ id: product.id, title: product.title, photo: product.pictures[0] ?? null });
      })
      .catch(() => setFailed(true))
      .finally(() => setBusy(false));
  }, [busy, product]);

  const photo = product.pictures[0];
  return (
    <View style={[styles.card, styles.resultCard]}>
      {/* Фото на всю ширину карточки, от края до края, как у карточки товара в колоде (владелец
          05.10: «почему не на всю карточку»). Текст и кнопка — на светлой панели под фото. */}
      <View style={styles.win}>
        {photo ? <Img uri={photo} style={StyleSheet.absoluteFill} /> : null}
        <View style={styles.badge}>
          <Ionicons name="checkmark" size={14} color={color.white} />
          <Text style={styles.badgeText}>{DUEL_COPY.chosen}</Text>
        </View>
        {/* «Передумала» — назад к паре (владелец 05.10). Проигравшая уходит из сохранённых только
            когда с итога ушли свайпом, поэтому здесь возвращать нечего. */}
        <Pressable
          onPress={onUndo}
          hitSlop={8}
          style={({ pressed }) => [styles.undo, pressed && styles.pressed]}
          accessibilityRole="button"
          accessibilityLabel={DUEL_COPY.undo}
        >
          <Ionicons name="arrow-undo" size={15} color={color.ink} />
          <Text style={styles.undoText}>{DUEL_COPY.undo}</Text>
        </Pressable>
      </View>
      <View style={styles.panel}>
        <Text style={styles.store}>{product.store.name}</Text>
        <Text style={styles.resultTitle} numberOfLines={2}>
          {product.title}
        </Text>
        <Text style={styles.resultPrice}>{formatRub(product.price)}</Text>
        {adLine != null ? (
          <>
            <Button label={SHOP_COPY.toStore} onPress={goOut} loading={busy} style={styles.toStore} />
            <Text style={styles.ad} numberOfLines={2}>
              {adLine}
            </Text>
          </>
        ) : null}
        {failed ? <Text style={styles.failed}>{SHOP_COPY.openFailed}</Text> : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: radius.xl,
    backgroundColor: color.surface,
    paddingTop: 18,
    paddingHorizontal: 16,
    paddingBottom: 18,
    overflow: 'hidden',
  },
  kicker: { fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.muted },
  title: {
    marginTop: 6,
    fontFamily: font.bold,
    fontSize: 24,
    lineHeight: 28,
    letterSpacing: -0.4,
    color: color.ink,
  },
  fan: { flex: 1, marginTop: 14 },
  itemBox: { position: 'absolute' },
  item: {
    flex: 1,
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.white,
    padding: 6,
    shadowColor: '#272128',
    shadowOpacity: 0.18,
    shadowRadius: 14,
    shadowOffset: { width: 0, height: 8 },
    elevation: 6,
  },
  photo: {
    flex: 1,
    borderRadius: radius.lg - 6,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  itemOn: { borderWidth: 3, borderColor: color.ink, zIndex: 2 },
  itemOff: { opacity: 0.35 },
  price: {
    position: 'absolute',
    left: 10,
    top: 10,
    height: 30,
    paddingHorizontal: 12,
    borderRadius: radius.pill,
    backgroundColor: color.btnBg,
    justifyContent: 'center',
  },
  priceText: { fontFamily: font.bold, fontSize: 14, color: color.white },
  name: {
    minHeight: 40,
    paddingHorizontal: 4,
    paddingTop: 6,
    fontFamily: font.semibold,
    fontSize: 13,
    lineHeight: 17,
    color: color.ink,
  },
  orRing: {
    position: 'absolute',
    alignSelf: 'center',
    width: 54,
    height: 54,
    borderRadius: 27,
    backgroundColor: color.white,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 3,
  },
  orDot: {
    width: 46,
    height: 46,
    borderRadius: 23,
    backgroundColor: color.ink,
    alignItems: 'center',
    justifyContent: 'center',
  },
  orText: {
    fontFamily: font.bold,
    fontSize: 14,
    lineHeight: 17,
    color: color.white,
    textAlign: 'center',
    includeFontPadding: false,
  },
  hint: { position: 'absolute', left: 0, top: 0, width: 64, height: 64, zIndex: 4 },
  ripple: {
    position: 'absolute',
    left: 2,
    top: -2,
    width: 36,
    height: 36,
    borderRadius: 18,
    backgroundColor: 'rgba(255,255,255,0.85)',
  },
  finger: {
    textShadowColor: 'rgba(39,33,40,0.45)',
    textShadowRadius: 8,
    textShadowOffset: { width: 0, height: 2 },
  },
  both: { marginTop: 10 },
  pressed: { opacity: 0.7 },
  resultCard: { paddingTop: 0, paddingHorizontal: 0, paddingBottom: 0 },
  panel: { paddingHorizontal: 16, paddingBottom: 16 },
  win: {
    flex: 1,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  badge: {
    position: 'absolute',
    left: 16,
    top: 16,
    height: 30,
    paddingHorizontal: 12,
    borderRadius: radius.pill,
    backgroundColor: color.btnBg,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  badgeText: { fontFamily: font.semibold, fontSize: 13, color: color.white },
  undo: {
    position: 'absolute',
    right: 16,
    top: 16,
    height: 30,
    paddingHorizontal: 12,
    borderRadius: radius.pill,
    backgroundColor: color.white,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  undoText: { fontFamily: font.semibold, fontSize: 13, color: color.ink },
  store: { marginTop: 12, fontFamily: font.semibold, fontSize: 12, lineHeight: 16, color: color.muted },
  resultTitle: { marginTop: 2, fontFamily: font.semibold, fontSize: 17, lineHeight: 22, color: color.ink },
  resultPrice: { marginTop: 2, fontFamily: font.bold, fontSize: 22, lineHeight: 28, color: color.ink },
  toStore: { marginTop: 12 },
  ad: { marginTop: 6, fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted, textAlign: 'center' },
  failed: { marginTop: 6, fontFamily: font.regular, fontSize: 13, color: color.danger, textAlign: 'center' },
});
