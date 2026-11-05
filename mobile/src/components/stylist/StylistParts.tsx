/**
 * Части экрана Нити (волна 4, холст 12-серии v95): пузыри, «думает», сбой, плитка образа, строка
 * «где взять», меню долгого нажатия, ряд быстрых вопросов. Размеры — по холсту: плитка 156×208,
 * чип 40 (касание 44), пузырь до 82% ширины.
 */
import { Ionicons } from '@expo/vector-icons';
import { Image } from 'expo-image';
import { useEffect } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import Animated, {
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';

import { PATH_CHIPS, STEP_TEXT, stageItems, timeLabel } from '../../lib/stylist';
import { color, font } from '../../theme';
import type { StylistChip, StylistLook, StylistMessage, StylistShopLine, StylistStep } from '../../types/stylist';
import { Img } from '../ui/Img';
import { LookStage } from '../wardrobe/LookStage';

const AVATAR = require('../../../assets/stylist/nit-avatar.png');
export const TILE_W = 156;
export const TILE_H = 208;
const SUNK = '#ece0e5';
const BODY = '#4a4046';

export function NitAvatar({ size }: { size: number }) {
  return <Image source={AVATAR} style={{ width: size, height: size }} accessibilityIgnoresInvertColors />;
}

/** Знакомство в начале переписки (12). */
export function Intro() {
  return (
    <View style={styles.intro}>
      <NitAvatar size={64} />
      <Text style={styles.introName}>Нить</Text>
      <Text style={styles.introText}>
        ИИ-стилист. Вижу твой Шкаф, сохранённое в магазинах и мерки из профиля. Подскажу, что надеть, с чем
        носить и чего не хватает.
      </Text>
      <Text style={styles.introNote}>Про фигуру, питание и здоровье не советую.</Text>
    </View>
  );
}

export function DaySeparator({ label }: { label: string }) {
  return <Text style={styles.day}>{label}</Text>;
}

/** Её вопрос: фото, подпись контекста, текст; у неотправленного — «Отправлю, когда будет связь». */
export function UserBubble({ msg, queued }: { msg: StylistMessage; queued: boolean }) {
  const hasPhoto = msg.photo_url != null;
  return (
    <View style={[styles.user, hasPhoto && styles.userPhoto]}>
      {hasPhoto ? (
        <Img uri={msg.photo_url} style={styles.userImg} contentFit="cover" contentPosition="top" />
      ) : null}
      <View style={hasPhoto ? styles.userPhotoText : null}>
        {msg.photo_gone ? <Text style={styles.meta}>Фото удалено</Text> : null}
        {msg.context ? <Text style={styles.contextLine}>{msg.context.label}</Text> : null}
        {msg.text ? <Text style={styles.text}>{msg.text}</Text> : null}
        <Text style={styles.time}>{queued ? 'Отправлю, когда будет связь' : timeLabel(msg.created_at)}</Text>
      </View>
    </View>
  );
}

/** Реплика Нити. Текст — простым текстом, без автоссылок (6.2). */
export function NitBubble({
  text,
  time,
  onLongPress,
  selected,
}: {
  text: string;
  time: string | null;
  onLongPress?: () => void;
  /** Открыто меню долгого нажатия (12м′): ответ обведён акцентом — видно, к чему «Плохой ответ». */
  selected?: boolean;
}) {
  return (
    <Pressable
      onLongPress={onLongPress}
      delayLongPress={350}
      style={[styles.nit, selected && styles.nitSelected]}
      accessibilityRole="text"
      accessibilityState={{ selected: !!selected }}
    >
      <Text style={styles.text}>{text}</Text>
      {time ? <Text style={styles.time}>{time}</Text> : null}
    </Pressable>
  );
}

function usePulse() {
  const reduce = useReducedMotion();
  const v = useSharedValue(1);
  useEffect(() => {
    if (!reduce) v.set(withRepeat(withTiming(0.35, { duration: 700 }), -1, true));
  }, [v, reduce]);
  return useAnimatedStyle(() => ({ opacity: v.get() }));
}

/** 12а / 12а′: шаг из сокета; через 20 с — «Дольше обычного». Плитки — только когда образы правда
 *  собираются (владелец 05.11): пока вопрос не разобран, это обычное «думаю», а не разбор Шкафа. */
export function Thinking({ step, long }: { step: StylistStep | null; long: boolean }) {
  const pulse = usePulse();
  const building = step === 'build_looks' || step === 'pick_shop' || step === 'look_wardrobe';
  return (
    <View accessibilityLiveRegion="polite">
      <View style={styles.nit}>
        <Animated.Text style={[styles.text, styles.mutedText, pulse]}>
          {step ? STEP_TEXT[step] : 'Думаю'}
        </Animated.Text>
      </View>
      {building ? (
        <View style={styles.row}>
          {[0, 1, 2].map((i) => (
            <Animated.View key={i} style={[styles.skeleton, pulse]} />
          ))}
        </View>
      ) : null}
      {long ? <Text style={styles.longWait}>Дольше обычного. Ответ придёт сюда, можно уйти с экрана</Text> : null}
    </View>
  );
}

/** 12к: «Не получилось ответить · Повторить», вопрос на месте. */
export function Failed({ text, onRetry }: { text: string; onRetry?: () => void }) {
  return (
    <View style={styles.failed}>
      <Text style={styles.text}>{text}</Text>
      {onRetry ? (
        <Pressable onPress={onRetry} accessibilityRole="button" style={styles.retry} hitSlop={6}>
          <Text style={styles.retryText}>Повторить</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

/** Плитка образа (2.4): раскладка, вещь с фото — миниатюрой в углу, реакции — круглыми значками в
 *  правом верхнем углу: ♥ и «Не очень» (владелец 22.10: «значки в углу»). Реакция живёт на образе
 *  и не путается с быстрыми вопросами над полем; при «Не очень» гаснет раскладка, значок только заливается: акцент
 *  остаётся у ♥, как в паре «Не очень / Нравится» на других экранах. */
export function LookTile({
  look,
  photoUrl,
  onOpen,
  onMeh,
  onLike,
}: {
  look: StylistLook;
  photoUrl: string | null;
  onOpen: () => void;
  onMeh: () => void;
  onLike: () => void;
}) {
  const meh = look.reaction === 'meh';
  const liked = look.reaction === 'like';
  const photo = look.members.some((m) => m.role === 'photo') && photoUrl != null;
  return (
    <View style={styles.tileWrap}>
      <Pressable
        onPress={onOpen}
        accessibilityRole="button"
        accessibilityLabel={`Образ: ${look.members.map((m) => m.word).join(', ')}`}
        style={({ pressed }) => [styles.tile, pressed && styles.pressed]}
      >
        <View style={[styles.stage, meh && styles.dim]} pointerEvents="none">
          <LookStage items={stageItems(look)} compact width={TILE_W - 16} mannequin={false} />
        </View>
        {photo ? (
          <Img
            uri={photoUrl}
            style={[styles.photoThumb, meh && styles.dim]}
            contentFit="cover"
            accessibilityLabel="Вещь с твоего фото"
          />
        ) : null}
      </Pressable>
      <View style={styles.corner}>
        <Pressable
          onPress={onLike}
          hitSlop={4}
          accessibilityRole="button"
          accessibilityLabel={liked ? 'Нравится: образ на полке' : 'Нравится: образ в Шкаф'}
          accessibilityState={{ selected: liked }}
          style={({ pressed }) => [styles.round, liked && styles.roundLike, pressed && styles.pressed]}
        >
          <Ionicons name={liked ? 'heart' : 'heart-outline'} size={19} color={liked ? color.white : color.ink} />
        </Pressable>
        <Pressable
          onPress={onMeh}
          hitSlop={4}
          accessibilityRole="button"
          accessibilityLabel="Не очень"
          accessibilityState={{ selected: meh }}
          style={({ pressed }) => [styles.round, pressed && styles.pressed]}
        >
          <Ionicons name={meh ? 'thumbs-down' : 'thumbs-down-outline'} size={17} color={color.ink} />
        </Pressable>
      </View>
    </View>
  );
}

/** «К пальто не хватает сумки · Есть в магазинах-партнёрах ›» (2.4): к чему и что из магазина. */
export function ShopLine({ line, look, onPress }: { line: StylistShopLine; look: StylistLook | null; onPress: () => void }) {
  const anchor = look?.members.find((m) => m.role === 'own' || m.role === 'saved') ?? null;
  const product = look?.members.find((m) => m.product_id === line.product_id) ?? null;
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="link"
      style={({ pressed }) => [styles.shop, pressed && styles.pressed]}
    >
      <View style={styles.shopThumbs}>
        {anchor?.image ? (
          <View style={styles.anchorThumb}>
            <Img uri={anchor.image} style={styles.fill} contentFit="contain" />
          </View>
        ) : null}
        <View style={styles.missThumb}>
          {product?.image ? <Img uri={product.image} style={styles.fill} contentFit="contain" /> : null}
        </View>
      </View>
      <View style={styles.shopText}>
        <Text style={styles.shopTitle}>{line.text}</Text>
        <Text style={styles.shopSub}>Есть в магазинах-партнёрах</Text>
      </View>
      <Ionicons name="chevron-forward" size={18} color={color.muted} />
    </Pressable>
  );
}

/** 12м′: долгое нажатие на ответ — «Скопировать · Плохой ответ». */
export function AnswerMenu({ onCopy, onReport }: { onCopy: () => void; onReport: () => void }) {
  return (
    <View style={styles.menu}>
      <Pressable onPress={onCopy} accessibilityRole="button" style={styles.menuBtn}>
        <Text style={styles.menuText}>Скопировать</Text>
      </Pressable>
      <Pressable onPress={onReport} accessibilityRole="button" style={styles.menuBtn}>
        <Text style={styles.menuText}>Плохой ответ</Text>
      </Pressable>
    </View>
  );
}

/** Пути из 12д под ответом: карточка с иконкой, названием и подписью (холст `StylistNothing`). */
export function PathCards({ chips, onPress }: { chips: StylistChip[]; onPress: (chip: StylistChip) => void }) {
  return (
    <View style={styles.paths}>
      {chips.map((c) => {
        const path = PATH_CHIPS[c.id];
        if (!path) return null;
        return (
          <Pressable
            key={c.id}
            onPress={() => onPress(c)}
            accessibilityRole="button"
            accessibilityHint={path.sub}
            style={({ pressed }) => [styles.path, pressed && styles.pressed]}
          >
            <View style={styles.pathLead}>
              <Ionicons name={path.icon} size={21} color={color.primaryDeep} />
            </View>
            <View style={styles.pathText}>
              <Text style={styles.pathTitle}>{c.label}</Text>
              <Text style={styles.pathSub}>{path.sub}</Text>
            </View>
            <Ionicons name="chevron-forward" size={18} color={color.muted} />
          </Pressable>
        );
      })}
    </View>
  );
}

/** Быстрые вопросы, уточнения и причины «Не очень» над полем: одна строка вбок, у края — мягкое
 *  затухание, видно, что дальше есть ещё (владелец 22.10). Причины встают на место вопросов той же
 *  высоты: панель не прыгает. */
export function ChipRow({
  chips,
  onPress,
  disabled,
  label = 'Быстрые вопросы',
  inset = 16,
}: {
  chips: { id: string; label: string }[];
  onPress: (chip: StylistChip) => void;
  disabled?: boolean;
  label?: string;
  /** Отступ первого чипа от края экрана: строка сама во всю ширину, чипы — по колонке текста. */
  inset?: number;
}) {
  if (!chips.length) return null;
  return (
    <View style={[styles.chipRow, disabled && styles.dim]}>
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        accessibilityLabel={label}
        contentContainerStyle={[styles.chipRowContent, { paddingLeft: inset }]}
        keyboardShouldPersistTaps="handled"
      >
        {chips.map((c) => (
          <Pressable
            key={c.id}
            onPress={() => onPress(c)}
            disabled={disabled}
            accessibilityRole="button"
            hitSlop={{ top: 2, bottom: 2 }}
            style={({ pressed }) => [styles.chip, pressed && styles.pressed]}
          >
            <Text style={styles.chipText}>{c.label}</Text>
          </Pressable>
        ))}
      </ScrollView>
      <View pointerEvents="none" style={styles.chipFade} />
    </View>
  );
}

/** Причины «Не очень» (12б′): та же строка, что быстрые вопросы. */
export function ReasonChips({
  reasons,
  onPress,
  inset,
}: {
  reasons: readonly { key: string; label: string }[];
  onPress: (key: string) => void;
  inset?: number;
}) {
  return (
    <ChipRow
      chips={reasons.map((r) => ({ id: r.key, label: r.label }))}
      onPress={(c) => onPress(c.id)}
      label="Что не так с образом"
      inset={inset}
    />
  );
}

const styles = StyleSheet.create({
  pressed: { opacity: 0.8 },
  dim: { opacity: 0.45 },
  fill: { width: '100%', height: '100%' },
  intro: { alignItems: 'center', paddingHorizontal: 12, paddingBottom: 6 },
  introName: { marginTop: 10, fontFamily: font.bold, fontSize: 20, lineHeight: 26, color: color.ink },
  introText: { marginTop: 8, textAlign: 'center', fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: BODY },
  introNote: { marginTop: 8, textAlign: 'center', fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  day: {
    alignSelf: 'center',
    marginTop: 16,
    fontFamily: font.semibold,
    fontSize: 12,
    lineHeight: 16,
    color: color.muted,
  },
  user: {
    alignSelf: 'flex-end',
    maxWidth: '82%',
    marginTop: 12,
    paddingVertical: 9,
    paddingHorizontal: 13,
    backgroundColor: color.accentTint,
    borderRadius: 20,
    borderBottomRightRadius: 6,
  },
  userPhoto: { width: 200, padding: 0, overflow: 'hidden' },
  userImg: { width: 200, height: 236, backgroundColor: SUNK },
  userPhotoText: { paddingTop: 8, paddingHorizontal: 13, paddingBottom: 9 },
  contextLine: { fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.muted },
  // Холст 12м′: кольцо 2 цвета accentDeep поверх обычной рамки.
  nitSelected: { boxShadow: `0 0 0 2px ${color.accentDeep}` },
  nit: {
    alignSelf: 'flex-start',
    maxWidth: '82%',
    marginTop: 12,
    paddingVertical: 9,
    paddingHorizontal: 13,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 20,
    borderBottomLeftRadius: 6,
  },
  text: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.ink },
  mutedText: { color: color.muted },
  meta: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  time: { marginTop: 2, alignSelf: 'flex-end', fontFamily: font.regular, fontSize: 11, lineHeight: 14, color: color.muted },
  row: { flexDirection: 'row', gap: 10, marginTop: 8, marginRight: -16, overflow: 'hidden' },
  skeleton: { width: TILE_W, height: TILE_H, borderRadius: 20, backgroundColor: SUNK },
  longWait: { marginTop: 8, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  failed: {
    alignSelf: 'flex-start',
    maxWidth: '82%',
    marginTop: 12,
    paddingVertical: 10,
    paddingHorizontal: 14,
    gap: 2,
    backgroundColor: SUNK,
    borderRadius: 20,
    borderBottomLeftRadius: 6,
  },
  retry: { minHeight: 32, justifyContent: 'center' },
  retryText: { fontFamily: font.semibold, fontSize: 15, color: color.accentDeep },
  tileWrap: { width: TILE_W },
  tile: {
    width: TILE_W,
    height: TILE_H,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 20,
    overflow: 'hidden',
    backgroundColor: color.surface,
  },
  stage: { flex: 1, padding: 8, alignItems: 'center', justifyContent: 'center' },
  photoThumb: {
    position: 'absolute',
    left: 10,
    top: 134,
    width: 50,
    height: 62,
    borderRadius: 10,
    borderWidth: 2,
    borderColor: color.surface,
  },
  corner: { position: 'absolute', right: 8, top: 8, gap: 8 },
  round: {
    width: 38,
    height: 38,
    borderRadius: 19,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
    boxShadow: '0 1px 2px rgba(44,42,38,0.08), 0 4px 10px -4px rgba(44,42,38,0.22)',
  },
  roundLike: { backgroundColor: color.primaryDeep },
  shop: {
    marginTop: 8,
    minHeight: 64,
    paddingVertical: 10,
    paddingHorizontal: 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 16,
  },
  shopThumbs: { flexDirection: 'row', gap: 4 },
  anchorThumb: {
    width: 32,
    height: 40,
    padding: 2,
    borderRadius: 6,
    borderWidth: 1.5,
    borderColor: color.ink,
    backgroundColor: color.surface,
  },
  missThumb: {
    width: 32,
    height: 40,
    padding: 3,
    borderRadius: 6,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: color.muted,
    backgroundColor: color.surface,
  },
  shopText: { flex: 1, gap: 1 },
  shopTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  shopSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  menu: { alignSelf: 'flex-start', flexDirection: 'row', gap: 8, marginTop: 8 },
  menuBtn: {
    height: 40,
    paddingHorizontal: 14,
    borderRadius: 12,
    backgroundColor: color.ink,
    justifyContent: 'center',
  },
  menuText: { fontFamily: font.semibold, fontSize: 14, color: color.surface },
  // Быстрые вопросы и причины — её следующая реплика: цвет её пузыря, пилюля без рамки, внутри
  // панели ввода (владелец 22.10), а не кнопками под ответом.
  paths: { marginTop: 4 },
  path: {
    minHeight: 64,
    marginTop: 8,
    paddingVertical: 10,
    paddingHorizontal: 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.surface,
  },
  pathLead: {
    width: 40,
    height: 40,
    borderRadius: 12,
    backgroundColor: color.surfaceSunk,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pathText: { flex: 1, gap: 1 },
  pathTitle: { fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: color.ink },
  pathSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  chipRow: { marginBottom: 8 },
  chipRowContent: { gap: 8, paddingRight: 32 },
  chipFade: {
    position: 'absolute',
    right: 0,
    top: 0,
    bottom: 0,
    width: 32,
    experimental_backgroundImage: 'linear-gradient(90deg, rgba(244,235,239,0) 0%, #f4ebef 100%)',
  },
  chip: {
    height: 40,
    paddingHorizontal: 16,
    borderRadius: 20,
    backgroundColor: color.accentTint,
    justifyContent: 'center',
  },
  chipText: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
});
