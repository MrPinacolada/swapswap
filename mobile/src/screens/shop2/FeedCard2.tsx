/**
 * Карточка вертикальной ленты 2.0 (13 `Feed`, 13а `FeedSquare`, 13б `FeedTall`, 13г `FeedSaved`,
 * 13г′ `FeedSavedFirst`, 13с `FeedDismiss`, 13д `FeedInWardrobe`, 13м `FeedSoldOut`;
 * `11-wave2-spec.md` 4.1–4.2).
 *
 * Вещь на весь экран над баром; кадры листаются вбок, чёрточки сверху. Кадр от 0,9 и шире
 * (пэкшот) — целиком на светлом фоне, и тогда текст и значки тёмные без тени (решение 20.10).
 * Компоновка — «колонка без капсулы» (владелец 20.10, вариант 1 из `wave2-feed-layout/`): справа
 * значки прямо на фото, без подложки — «Нравится» и «Не моё» крупнее и без подписей, ниже «Похожие»,
 * «Примерить», «В шкаф» с подписями; слева бренд, название (тап — экран товара), строка состояния,
 * цена текстом и «В магазин ↗». Под текстом мягкое затемнение снизу, его плотность — по светлоте
 * кадра под текстом. Двойной тап — «Нравится».
 */
import { Ionicons, MaterialCommunityIcons } from '@expo/vector-icons';
import { Image } from 'expo-image';
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AccessibilityInfo,
  ActivityIndicator,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  type NativeScrollEvent,
  type NativeSyntheticEvent,
  type TextStyle,
} from 'react-native';
import Reanimated, {
  Easing,
  FadeIn,
  FadeOut,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withSequence,
  withTiming,
} from 'react-native-reanimated';

import { cardPhotoFit } from '../../lib/glassBand';
import { glassScrimAlpha, scrimAlphaRect } from '../../lib/verticalFeed';
import { NOTCH_R } from '../../navigation/TabBar2';
import { priceLabel, productPicture } from '../../lib/shopCard';
import { color, easeOut, font } from '../../theme';
import type { ShopProductCard } from '../../types/shop';
import type { ShopCardReason } from '../../types/shopApi';

const SHADOW: TextStyle = { textShadowColor: 'rgba(0,0,0,0.45)', textShadowRadius: 6, textShadowOffset: { width: 0, height: 1 } };

/** Значки колонки лежат прямо на фото и держатся тенью (макет: drop-shadow 0 1 3 / .35). Над
 *  светлым местом кадра тень гуще и шире, иначе белый контур сердца на светло-сером фоне тает. */
function glyphShadowFor(alpha: number, label = false): TextStyle {
  return {
    textShadowColor: `rgba(0,0,0,${Math.min(0.8, (label ? 0.42 : 0.38) + alpha).toFixed(2)})`,
    textShadowRadius: Math.round((label ? 4 : 3) + alpha * 8),
    textShadowOffset: { width: 0, height: 1 },
  };
}
const HALO: TextStyle = { textShadowColor: color.surface, textShadowRadius: 4, textShadowOffset: { width: 0, height: 0 } };

type GlyphName = keyof typeof Ionicons.glyphMap | 'hanger';

/**
 * Значок колонки. На пэкшоте (`halo`) под тёмным значком лежат две его светлые копии с тенью: тень
 * тонкой линии одним слоем почти не видна, а стопкой даёт кольцо цвета фона — на белом его нет, на
 * чёрной туфле под крестиком значок не тонет.
 */
function Glyph({ name, size, ink, shadow, halo }: { name: GlyphName; size: number; ink: string; shadow: TextStyle | null; halo: boolean }) {
  const icon = (c: string, s: TextStyle | null, extra?: object) =>
    name === 'hanger' ? (
      <MaterialCommunityIcons name="hanger" size={size} color={c} style={[s, extra]} />
    ) : (
      <Ionicons name={name} size={size} color={c} style={[s, extra]} />
    );
  if (!halo) return icon(ink, shadow);
  return (
    <View>
      {icon(color.surface, HALO, styles.haloCopy)}
      {icon(color.surface, HALO, styles.haloCopy)}
      {icon(ink, null)}
    </View>
  );
}
const ACCENT_HEART = '#a8425f';
const SCENE = '#141113';
/** Карточка заходит под бар на глубину выемки под диском «+» (владелец 20.10): в зазоре вокруг
 *  диска видно фото. Всё, что стоит от низа, отсчитывается от кромки бара. */
const UNDER_BAR = NOTCH_R;
/** Низ текста и колонки — 44 над кромкой бара (холст: 128 − бар 84). */
const LOW = 44 + UNDER_BAR;
/** Колонка справа: ширина под самую длинную подпись («Примерить»), центр в 36 от края, как на макете. */
const COL_RIGHT = 4;
const COL_W = 64;
/** Реакции: значок 32 / 30 в коробке 44 — она же цель касания; между ними 4, до действий 20,
 *  между действиями 12 (видимый шаг ~16, как на макете). */
const REACT_BOX = 44;
const REACT_GAP = 4;
const GROUP_GAP = 20;
const ACTION_GAP = 12;
/** Текст слева до колонки с зазором 12. */
const TEXT_RIGHT = COL_RIGHT + COL_W + 12;
/** Затемнение начинается над брендом и набирает плотность за эти 88 pt. */
const SCRIM_FADE = 88;
const DOUBLE_TAP_MS = 280;
const EXPO = Easing.bezier(...easeOut);

export interface FeedThumb {
  url: string;
  own: boolean;
}

export type FeedStatus =
  | { kind: 'reason'; reason: ShopCardReason }
  | { kind: 'anchor'; title: string; sub?: string; thumbs?: FeedThumb[] }
  | { kind: 'wardrobe' }
  | null;

export interface FeedCard2Props {
  product: ShopProductCard;
  width: number;
  height: number;
  topInset: number;
  status: FeedStatus;
  saved: boolean;
  inWardrobe: boolean;
  dismissed: boolean;
  /** Подпись первого раза у значка (13г′ / 13с), ровно одна или ни одной. */
  caption: 'saved' | 'dismissed' | null;
  offline: boolean;
  onHeart: (gesture: 'button' | 'double_tap') => void;
  /** Пролистнула до кадра `i` (>0) — сигнал внимания `photo_views` в решении (сверка 26.10). */
  onPhoto?: (i: number) => void;
  onDismiss: () => void;
  onSimilar: () => void;
  onTryOn: () => void;
  onWardrobe: () => void;
  onGo: () => void;
  onInfo: () => void;
  /** Нет — строка состояния подпись, а не кнопка (опора 13к). */
  onStatus?: () => void;
  /** Волна 3 (13е, 13е″): фоновая примерка этой вещи идёт или не вышла. */
  tryon?: FeedTryon | null;
  /** Волна 3 (13е′): карточка — готовая примерка, плашка «✓ На тебе · примерка». */
  tryonBadge?: boolean;
}

/** Ход фоновой примерки на карточке: «Примеряю пальто на тебе» или «Не получилось примерить». */
export interface FeedTryon {
  phase: 'running' | 'failed';
  /** Категория в винительном («пальто», «юбку»); нет слова — «вещь». */
  word: string | null;
}

interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/**
 * Реакция в колонке (13г, 13с): контур перетекает в заливку за 180 мс — сердце в акцент, крестик в
 * белый круг, — значок коротко пружинит. Ответ только в самом значке, без вспышек и тостов
 * (спека 4.2). С «Уменьшением движения» — сразу.
 */
function ReactionGlyph({
  on,
  kind,
  label,
  ink,
  shadow,
  halo,
  onPress,
}: {
  on: boolean;
  kind: 'heart' | 'dismiss';
  label: string;
  ink: string;
  shadow: TextStyle | null;
  halo: boolean;
  onPress: () => void;
}) {
  const reduce = useReducedMotion();
  const fill = useSharedValue(on ? 1 : 0);
  const scale = useSharedValue(1);
  const was = useRef(on);
  useEffect(() => {
    if (was.current === on) return;
    was.current = on;
    if (reduce) {
      fill.set(on ? 1 : 0);
      return;
    }
    fill.set(withTiming(on ? 1 : 0, { duration: 180, easing: EXPO }));
    scale.set(
      on
        ? withSequence(withTiming(1.2, { duration: 110, easing: EXPO }), withTiming(1, { duration: 240, easing: EXPO }))
        : withSequence(withTiming(0.88, { duration: 90, easing: EXPO }), withTiming(1, { duration: 200, easing: EXPO })),
    );
  }, [on, reduce, fill, scale]);
  const pop = useAnimatedStyle(() => ({ transform: [{ scale: scale.get() }] }));
  const outline = useAnimatedStyle(() => ({ opacity: 1 - fill.get() }));
  const filled = useAnimatedStyle(() => ({ opacity: fill.get() }));
  const heart = kind === 'heart';
  const size = heart ? 32 : 30;
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ selected: on }}
      hitSlop={{ top: REACT_GAP / 2, bottom: REACT_GAP / 2, left: 0, right: 0 }}
      style={styles.react}
    >
      <Reanimated.View style={[styles.glyph, pop]}>
        <Reanimated.View style={[styles.iconLayer, outline]}>
          <Glyph name={heart ? 'heart-outline' : 'close'} size={size} ink={ink} shadow={shadow} halo={halo} />
        </Reanimated.View>
        <Reanimated.View style={[styles.iconLayer, filled]}>
          <Glyph name={heart ? 'heart' : 'close-circle'} size={size} ink={heart ? ACCENT_HEART : ink} shadow={shadow} halo={halo} />
        </Reanimated.View>
      </Reanimated.View>
    </Pressable>
  );
}

export const FeedCard2 = memo(function FeedCard2(p: FeedCard2Props) {
  const { product, width, height } = p;
  const [index, setIndex] = useState(0);
  const lastTap = useRef(0);
  const reduce = useReducedMotion();
  const pictures = product.pictures;
  const fits = useMemo(
    () => pictures.map((_, i) => cardPhotoFit('product', productPicture(product, i))),
    [pictures, product],
  );
  const light = fits[index] === 'contain';
  const ink = light ? color.ink : color.white;
  const textShadow = light ? null : SHADOW;
  const sold = product.status !== 'ACTIVE';

  const onPage = useCallback(
    (e: NativeSyntheticEvent<NativeScrollEvent>) => {
      const i = Math.round(e.nativeEvent.contentOffset.x / Math.max(width, 1));
      if (i !== index) {
        setIndex(i);
        if (i > 0) p.onPhoto?.(i);
      }
    },
    [width, index, p],
  );

  const [block, setBlock] = useState<Rect | null>(null);
  const [col, setCol] = useState<Rect | null>(null);

  const tapPhoto = useCallback(() => {
    const now = Date.now();
    if (now - lastTap.current < DOUBLE_TAP_MS) {
      lastTap.current = 0;
      if (!p.saved) p.onHeart('double_tap');
      return;
    }
    lastTap.current = now;
  }, [p]);

  // Мини-кадры у строки состояния (холст 13а, 13д, 13к): вещи образа, её вещь-опора или сама вещь.
  const thumbs: FeedThumb[] =
    p.status?.kind === 'reason'
      ? p.status.reason.thumbs
      : p.status?.kind === 'anchor'
        ? (p.status.thumbs ?? [])
        : p.status?.kind === 'wardrobe' && pictures[0]
          ? [{ url: pictures[0], own: false }]
          : [];
  // Затемнение под текстом (вариант 1): тёмный кадр — .3, едва заметно; светлый студийный кадр под
  // текстом — до .78, иначе белый текст пропадает (владелец 15.10: «текст видно всегда»). Светлота —
  // по месту самого текста, а не по всей нижней полосе. Пэкшот на светлом фоне — без затемнения.
  const blurhash = product.pictures_meta[index]?.blurhash;
  const textAlpha =
    block && width > 0 && height > 0
      ? scrimAlphaRect(blurhash, {
          x0: block.x / width,
          y0: block.y / height,
          x1: (block.x + block.w) / width,
          y1: (block.y + block.h) / height,
        })
      : glassScrimAlpha(blurhash);
  const scrim = light ? 0 : Math.min(0.78, 0.3 + textAlpha * 1.07);
  const topShade = light ? 0 : glassScrimAlpha(blurhash, 'top');
  // Светлота кадра под реакциями (верх колонки, над затемнением) — для тени значков.
  const colAlpha =
    col && width > 0 && height > 0
      ? scrimAlphaRect(blurhash, {
          x0: col.x / width,
          y0: col.y / height,
          x1: (col.x + col.w) / width,
          y1: (col.y + REACT_BOX * 2 + REACT_GAP) / height,
        })
      : 0.3;
  // На пэкшоте значки тёмные, а колонка неизбежно заходит на вещь (носок туфли, ремень сумки):
  // ореол цвета фона невидим на белом и отделяет значок от тёмной вещи.
  const glyphShadow = light ? null : glyphShadowFor(colAlpha);
  const labelShadow = light ? HALO : glyphShadowFor(colAlpha, true);
  // Кадры листаются вбок — плотность перетекает, а не прыгает.
  const scrimOp = useSharedValue(scrim);
  useEffect(() => {
    scrimOp.set(reduce ? scrim : withTiming(scrim, { duration: 220, easing: EXPO }));
  }, [scrim, reduce, scrimOp]);
  const scrimStyle = useAnimatedStyle(() => ({ opacity: scrimOp.get() }));
  const scrimTop = block ? Math.max(0, block.y - SCRIM_FADE) : Math.round(height * 0.55);
  const scrimH = Math.max(1, height - scrimTop);
  const fadeTo = Math.min(100, Math.round(((block ? block.y - scrimTop : SCRIM_FADE) / scrimH) * 100));

  // Подсказки первого раза — VoiceOver на iOS (`accessibilityLiveRegion` работает только на Android).
  useEffect(() => {
    if (!p.caption || Platform.OS !== 'ios') return;
    AccessibilityInfo.announceForAccessibility(CAPTION_TEXT[p.caption]);
  }, [p.caption]);

  return (
    <View style={{ width, height, backgroundColor: light ? color.surface : SCENE }}>
      <ScrollView
        horizontal
        pagingEnabled
        showsHorizontalScrollIndicator={false}
        onMomentumScrollEnd={onPage}
        scrollEnabled={pictures.length > 1}
      >
        {pictures.map((uri, i) => (
          <Pressable
            key={`${uri}-${i}`}
            onPress={tapPhoto}
            accessible={false}
            // Фон под пэкшотом в том же слое, что и кадр: иначе `multiply` смешивать не с чем и белый
            // прямоугольник фото виден на розоватом фоне карточки.
            style={[{ width, height }, fits[i] === 'contain' && styles.pageLight]}
          >
            {/* Пэкшот на белом сливается с фоном карточки (холст 13а: multiply по #fdf7f9). */}
            <View style={[styles.fill, fits[i] === 'contain' && styles.multiply]}>
              <Image
                source={{ uri }}
                style={[styles.fill, sold && styles.soldPhoto]}
                contentFit={fits[i] ?? 'cover'}
                contentPosition={fits[i] === 'contain' ? 'center' : 'top'}
                cachePolicy="memory-disk"
                transition={120}
                recyclingKey={`f2-${product.id}-${i}`}
                accessibilityLabel={i === 0 ? `${product.title}, ${product.store.name}` : undefined}
              />
            </View>
          </Pressable>
        ))}
      </ScrollView>

      {/* Тень под шапкой экрана на светлом верхе кадра: белые «Для тебя» и лупа держатся ею. */}
      {topShade > 0 ? (
        <View
          pointerEvents="none"
          style={[
            styles.topShade,
            {
              // Полная плотность до низа шапки (top + 10 + 44), дальше гаснет.
              height: p.topInset + 130,
              experimental_backgroundImage: `linear-gradient(rgba(20,17,19,${topShade}) 0%, rgba(20,17,19,${topShade}) 45%, rgba(20,17,19,0) 100%)`,
            },
          ]}
        />
      ) : null}

      {/* Затемнение снизу: мягко набирается над брендом, дальше густеет к бару. Плотность — прозрачностью
          слоя, чтобы перетекать между кадрами. */}
      {light ? null : (
        <Reanimated.View
          pointerEvents="none"
          style={[
            styles.scrim,
            {
              top: scrimTop,
              experimental_backgroundImage: `linear-gradient(rgba(20,17,19,0) 0%, rgba(20,17,19,0.3) ${Math.round(fadeTo * 0.45)}%, rgba(20,17,19,0.66) ${Math.round(fadeTo * 0.8)}%, rgba(20,17,19,0.8) ${fadeTo}%, rgba(20,17,19,1) 100%)`,
            },
            scrimStyle,
          ]}
        />
      )}

      {pictures.length > 1 ? (
        <View pointerEvents="none" style={[styles.dashes, { top: p.topInset + 2 }]}>
          {pictures.map((uri, i) => (
            <View
              key={`${uri}-d${i}`}
              style={[
                styles.dash,
                light ? (i === index ? styles.dashOnLight : styles.dashOffLight) : i === index ? styles.dashOn : styles.dashOff,
              ]}
            />
          ))}
        </View>
      ) : null}

      {sold ? (
        <View style={[styles.soldTag, { top: p.topInset + 56 }]}>
          <Text style={styles.soldTagText}>Раскупили</Text>
        </View>
      ) : null}

      {p.tryon ? <TryonOverlay tryon={p.tryon} reduce={reduce} /> : null}

      {/* Низ слева: бренд, название, строка состояния, цена и «В магазин». */}
      <View
        style={styles.textBlock}
        pointerEvents="box-none"
        onLayout={(e) => {
          const l = e.nativeEvent.layout;
          setBlock((prev) =>
            prev && prev.x === l.x && prev.y === l.y && prev.w === l.width && prev.h === l.height
              ? prev
              : { x: l.x, y: l.y, w: l.width, h: l.height },
          );
        }}
      >
        {p.tryonBadge ? (
          <View style={styles.tryonBadge}>
            <Ionicons name="checkmark" size={14} color={color.white} />
            <Text style={styles.tryonBadgeText}>На тебе · примерка</Text>
          </View>
        ) : null}
        <Pressable onPress={p.onInfo} accessibilityRole="button" accessibilityHint="Открыть вещь">
          <Text
            style={[styles.brand, { color: light ? 'rgba(39,33,40,0.72)' : 'rgba(255,255,255,0.86)' }, textShadow]}
            numberOfLines={1}
          >
            {product.store.name.toUpperCase()}
          </Text>
          <Text style={[styles.title, { color: ink }, textShadow]} numberOfLines={2}>
            {product.title}
          </Text>
        </Pressable>
        {p.status ? (
          <Pressable
            onPress={p.onStatus}
            disabled={!p.onStatus}
            accessibilityRole={p.onStatus ? 'button' : 'text'}
            style={styles.statusRow}
          >
            {thumbs.length > 0 ? (
              <View style={styles.thumbs}>
                {thumbs.map((t, i) => (
                  <View key={`${t.url}-${i}`} style={[styles.thumb, t.own && styles.thumbOwn]}>
                    <Image source={{ uri: t.url }} style={styles.fill} contentFit="contain" cachePolicy="memory-disk" />
                  </View>
                ))}
              </View>
            ) : null}
            <Text style={[styles.status, styles.statusText, { color: ink }, textShadow]}>
              {p.status.kind === 'reason'
                ? p.status.reason.title
                : p.status.kind === 'anchor'
                  ? p.status.title
                  : 'Лежит в Шкафу'}
              {'\n'}
              <Text style={[styles.statusSub, { color: light ? 'rgba(39,33,40,0.78)' : 'rgba(255,255,255,0.88)' }]}>
                {p.status.kind === 'reason'
                  ? p.status.reason.sub
                  : p.status.kind === 'anchor'
                    ? (p.status.sub ?? '')
                    : 'собери с ним образ'}
              </Text>
            </Text>
          </Pressable>
        ) : null}
        <View style={styles.priceRow}>
          <Text
            style={[styles.price, { color: ink }, textShadow, sold && styles.priceSold]}
            numberOfLines={1}
            adjustsFontSizeToFit
            maxFontSizeMultiplier={1.2}
          >
            {priceLabel(product)}
          </Text>
          {sold ? (
            <Pressable
              onPress={p.onSimilar}
              accessibilityRole="button"
              hitSlop={GO_SLOP}
              style={({ pressed }) => [styles.goPill, light && styles.goPillLight, pressed && styles.dim]}
            >
              <Text style={styles.goText}>Похожие</Text>
            </Pressable>
          ) : (
            <Pressable
              onPress={p.offline ? undefined : p.onGo}
              disabled={p.offline}
              accessibilityRole="button"
              accessibilityState={{ disabled: p.offline }}
              hitSlop={GO_SLOP}
              style={({ pressed }) => [styles.goPill, light && styles.goPillLight, (pressed || p.offline) && styles.dim]}
            >
              <Text style={styles.goText}>{p.offline ? 'Нет связи' : 'В магазин'}</Text>
              {p.offline ? null : <Ionicons name="arrow-up-outline" size={16} color={color.ink} style={styles.arrow} />}
            </Pressable>
          )}
        </View>
      </View>

      {/* Колонка справа (решение 20.10, вариант 1): значки прямо на фото, без капсулы и кругов. Пустые
          места пропускают жест к фото под ней: листание кадров вбок стартует и отсюда. */}
      <View
        style={styles.column}
        pointerEvents="box-none"
        onLayout={(e) => {
          const l = e.nativeEvent.layout;
          setCol((prev) =>
            prev && prev.x === l.x && prev.y === l.y && prev.w === l.width && prev.h === l.height
              ? prev
              : { x: l.x, y: l.y, w: l.width, h: l.height },
          );
        }}
      >
        <ReactionGlyph
          on={p.saved}
          kind="heart"
          label="Нравится"
          ink={ink}
          shadow={glyphShadow}
          halo={light}
          onPress={() => p.onHeart('button')}
        />
        <View style={styles.reactGap} pointerEvents="none" />
        <ReactionGlyph
          on={p.dismissed}
          kind="dismiss"
          label="Не моё"
          ink={ink}
          shadow={glyphShadow}
          halo={light}
          onPress={p.onDismiss}
        />
        <View style={styles.groupGap} pointerEvents="none" />
        <View style={styles.actions} pointerEvents="box-none">
          <ColAction
            icon="copy-outline"
            label="Похожие"
            ink={ink}
            iconShadow={glyphShadow}
            labelShadow={labelShadow}
            halo={light}
            onPress={p.onSimilar}
          />
          <ColAction
            icon={p.tryon?.phase === 'failed' ? 'refresh' : 'body-outline'}
            label={
              p.tryon?.phase === 'running' ? 'Примеряю' : p.tryon?.phase === 'failed' ? 'Повторить' : 'Примерить'
            }
            ink={ink}
            iconShadow={glyphShadow}
            labelShadow={labelShadow}
            halo={light}
            onPress={p.onTryOn}
            busy={p.tryon?.phase === 'running'}
          />
          <ColAction
            icon={p.inWardrobe ? 'checkmark' : 'hanger'}
            label={p.inWardrobe ? 'В Шкафу' : 'В шкаф'}
            ink={ink}
            iconShadow={glyphShadow}
            labelShadow={labelShadow}
            halo={light}
            onPress={p.onWardrobe}
            selected={p.inWardrobe}
          />
        </View>
      </View>

      {p.caption && col ? (
        <Reanimated.View
          entering={FadeIn.duration(180)}
          exiting={FadeOut.duration(180)}
          accessibilityLiveRegion="polite"
          style={[
            styles.caption,
            { top: col.y + (p.caption === 'saved' ? 0 : REACT_BOX + REACT_GAP) + REACT_BOX / 2 - 17 },
          ]}
        >
          <Text style={styles.captionText}>{CAPTION_TEXT[p.caption]}</Text>
        </Reanimated.View>
      ) : null}
    </View>
  );
});

/** 13е / 13е″: фото приглушено, по центру — ход примерки или сбой. Полоса хода без процента:
 *  длительность у провайдера плавает, обещать «70 %» нечем. */
function TryonOverlay({ tryon, reduce }: { tryon: FeedTryon; reduce: boolean }) {
  const word = tryon.word ?? 'вещь';
  const x = useSharedValue(0);
  useEffect(() => {
    if (tryon.phase !== 'running' || reduce) return;
    x.set(withRepeat(withTiming(1, { duration: 1600, easing: EXPO }), -1, false));
  }, [tryon.phase, reduce, x]);
  // Отрезок 74 проходит дорожку 160 из-за левого края за правый.
  const bar = useAnimatedStyle(() => ({ transform: [{ translateX: -74 + x.get() * 234 }] }));
  const running = tryon.phase === 'running';
  return (
    <View style={styles.tryonDim} pointerEvents="none" accessibilityLiveRegion="polite">
      <Text style={styles.tryonTitle}>
        {running ? `Примеряю ${word} на тебе` : `Не получилось примерить ${word}`}
      </Text>
      <Text style={styles.tryonSub}>
        {running
          ? 'Около минуты. Листай дальше: готовую покажу следующей'
          : 'Попытка не потратилась.\nМожно попробовать ещё раз'}
      </Text>
      {running ? (
        <View style={styles.tryonTrack}>
          <Reanimated.View style={[styles.tryonFill, bar]} />
        </View>
      ) : null}
    </View>
  );
}

const CAPTION_TEXT = { saved: 'В Шкафу, в «Из магазинов»', dismissed: 'Больше не покажу' } as const;
/** «В магазин» 40 на вид (макет), цель касания 48. */
const GO_SLOP = { top: 4, bottom: 4, left: 4, right: 4 };

function ColAction({
  icon,
  label,
  ink,
  iconShadow,
  labelShadow,
  halo,
  onPress,
  selected,
  busy = false,
}: {
  /** `hanger` — вешалка, как у вкладки «Шкаф» (футболка уже на кнопке «+» рядом). */
  icon: GlyphName;
  label: string;
  ink: string;
  iconShadow: TextStyle | null;
  labelShadow: TextStyle | null;
  halo: boolean;
  onPress: () => void;
  selected?: boolean;
  /** Идёт фоновая примерка: вместо значка — кольцо, нажатие ничего не делает. */
  busy?: boolean;
}) {
  return (
    <Pressable
      onPress={busy ? undefined : onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={selected || busy ? { selected, busy } : undefined}
      hitSlop={{ top: ACTION_GAP / 2, bottom: ACTION_GAP / 2, left: 0, right: 0 }}
      style={({ pressed }) => [styles.action, pressed && styles.dim]}
    >
      {busy ? (
        <View style={styles.busyRing}>
          <ActivityIndicator size="small" color={ink} />
        </View>
      ) : (
        <Glyph name={icon} size={26} ink={ink} shadow={iconShadow} halo={halo} />
      )}
      <Text
        style={[styles.actionLabel, { color: ink }, labelShadow]}
        numberOfLines={1}
        adjustsFontSizeToFit
        maxFontSizeMultiplier={1.2}
      >
        {label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  // Холст `FeedTryOn` / `FeedTryOnFail`: фото вдвое темнее, текст левее колонки значков (справа
  // 92) и чуть выше середины кадра.
  tryonDim: {
    ...StyleSheet.absoluteFill,
    backgroundColor: 'rgba(20,17,19,0.5)',
    alignItems: 'center',
    justifyContent: 'center',
    // По центру экрана (владелец 26.10): отступ справа под колонку значков сдвигал блок влево, а
    // колонка начинается ниже блока — места хватает и с равными полями.
    paddingHorizontal: 32,
    paddingBottom: 82,
  },
  tryonTitle: {
    fontFamily: font.bold,
    fontSize: 17,
    lineHeight: 22,
    color: color.white,
    textAlign: 'center',
    textShadowColor: 'rgba(0,0,0,0.4)',
    textShadowRadius: 6,
  },
  tryonSub: {
    marginTop: 4,
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 18,
    color: 'rgba(255,255,255,0.8)',
    textAlign: 'center',
  },
  tryonTrack: {
    marginTop: 12,
    width: 160,
    height: 4,
    borderRadius: 2,
    overflow: 'hidden',
    backgroundColor: 'rgba(255,255,255,0.22)',
  },
  tryonFill: { width: 74, height: 4, borderRadius: 2, backgroundColor: '#f5c6a6' },
  // Холст `FeedTryOnDone`: 32, тёплая кайма поверх акцента.
  tryonBadge: {
    alignSelf: 'flex-start',
    marginBottom: 10,
    height: 32,
    paddingHorizontal: 12,
    borderRadius: 16,
    borderWidth: 1.5,
    borderColor: 'rgba(245,198,166,0.55)',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    backgroundColor: ACCENT_HEART,
  },
  tryonBadgeText: { fontFamily: font.bold, fontSize: 14, color: color.white },
  busyRing: { width: 30, height: 30, alignItems: 'center', justifyContent: 'center' },
  fill: { width: '100%', height: '100%' },
  multiply: { mixBlendMode: 'multiply' },
  pageLight: { backgroundColor: color.surface },
  soldPhoto: { opacity: 0.6 },
  topShade: { position: 'absolute', top: 0, left: 0, right: 0 },
  scrim: { position: 'absolute', left: 0, right: 0, bottom: 0 },
  dim: { opacity: 0.6 },
  dashes: { position: 'absolute', left: 0, right: 0, flexDirection: 'row', justifyContent: 'center', gap: 5 },
  dash: { width: 16, height: 3, borderRadius: 2 },
  dashOn: { backgroundColor: 'rgba(255,255,255,0.95)', boxShadow: '0 0 3px rgba(0,0,0,0.25)' },
  dashOff: { backgroundColor: 'rgba(255,255,255,0.38)', boxShadow: '0 0 3px rgba(0,0,0,0.25)' },
  dashOnLight: { backgroundColor: 'rgba(39,33,40,0.82)' },
  dashOffLight: { backgroundColor: 'rgba(39,33,40,0.2)' },
  soldTag: {
    position: 'absolute',
    left: 16,
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 999,
    backgroundColor: 'rgba(20,17,19,0.62)',
  },
  soldTagText: { fontFamily: font.semibold, fontSize: 13, color: color.white },
  textBlock: { position: 'absolute', left: 16, right: TEXT_RIGHT, bottom: LOW },
  // Макет варианта 1: бренд 700 12/16 с разрядкой .06em, название 700 20/25.
  brand: { fontFamily: font.bold, fontSize: 12, lineHeight: 16, letterSpacing: 0.72 },
  title: { marginTop: 2, fontFamily: font.bold, fontSize: 20, lineHeight: 25 },
  statusRow: { marginTop: 8, minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 12 },
  statusText: { flexShrink: 1 },
  thumbs: { flexDirection: 'row', gap: 4 },
  // Холст: 28×36, поле 2, светлая подложка, радиус 6; своя вещь — с каймой.
  thumb: { width: 28, height: 36, padding: 2, borderRadius: 6, backgroundColor: '#fdf7f9', overflow: 'hidden' },
  thumbOwn: { boxShadow: '0 0 0 1.5px #fdf7f9' },
  status: { fontFamily: font.bold, fontSize: 13, lineHeight: 17 },
  statusSub: { fontFamily: font.regular, fontSize: 12, lineHeight: 16 },
  // Цена текстом, без пилюли (макет: Unbounded 800 20), рядом одна светлая кнопка.
  priceRow: { flexDirection: 'row', alignItems: 'center', gap: 14, marginTop: 12 },
  price: { flexShrink: 1, fontFamily: font.display, fontSize: 20, lineHeight: 24, letterSpacing: -0.4 },
  priceSold: { textDecorationLine: 'line-through', opacity: 0.6 },
  goPill: {
    height: 40,
    paddingHorizontal: 16,
    borderRadius: 20,
    backgroundColor: color.surface,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  goPillLight: { borderWidth: 1.5, borderColor: 'rgba(39,33,40,0.22)' },
  goText: { fontFamily: font.semibold, fontSize: 15, color: '#272128' },
  arrow: { transform: [{ rotate: '45deg' }] },
  column: { position: 'absolute', right: COL_RIGHT, bottom: LOW, width: COL_W, alignItems: 'center' },
  react: { width: COL_W, height: REACT_BOX, alignItems: 'center', justifyContent: 'center' },
  glyph: { width: REACT_BOX, height: REACT_BOX },
  iconLayer: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, alignItems: 'center', justifyContent: 'center' },
  haloCopy: { position: 'absolute', top: 0, left: 0 },
  reactGap: { height: REACT_GAP },
  groupGap: { height: GROUP_GAP },
  actions: { alignItems: 'center', gap: ACTION_GAP },
  action: { width: COL_W, minHeight: 44, alignItems: 'center', justifyContent: 'center', gap: 2 },
  actionLabel: { fontFamily: font.semibold, fontSize: 11, lineHeight: 13 },
  caption: {
    position: 'absolute',
    right: COL_RIGHT + COL_W + 4,
    height: 34,
    paddingHorizontal: 12,
    borderRadius: 17,
    backgroundColor: 'rgba(20,17,19,0.72)',
    justifyContent: 'center',
    boxShadow: '0 2px 10px rgba(0,0,0,0.22)',
  },
  captionText: { fontFamily: font.semibold, fontSize: 14, lineHeight: 18, color: color.white },
});
