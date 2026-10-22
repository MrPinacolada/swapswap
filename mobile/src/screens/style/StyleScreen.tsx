/**
 * Вкладка «Стиль» (волна 3, `14-wave3-spec.md` 1.8, 3.3, 4.4; холст `Prisms`, `StyleProgress`,
 * `StyleDone`, `StyleDoneBottom`): мудборд, звёзды и третьей — роза Нити (волна 4, 6.4; холст v95
 * `StyleNitUnread`). Внизу всегда строка «Что учитываю в образах ›».
 *
 * Мудборд: пусто (10) → «Собрать · 4 минуты»; не дошла (10б) → «N из 10 досок просмотрено»,
 * «Продолжить · осталось M»; собран (10а) → слот коллажа (до волны 5 — её доски), три слова,
 * палитра. Звёзды: знака нет → «Указать знак»; есть → ночная карточка с её вещами и «Открыть ›».
 */
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { Ionicons } from '@expo/vector-icons';
import { useCallback, useEffect, useState } from 'react';
import { Image } from 'expo-image';
import { Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withRepeat, withTiming } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { apiUrl } from '../../api/client';
import { NIGHT } from '../../components/onboarding2/Wheel';
import { Img } from '../../components/ui/Img';
import { isLive } from '../../lib/moodCollage';
import { track } from '../../lib/telemetry';
import { moodProgress } from '../../lib/moodProgress';
import { hasUnread, roseQuote } from '../../lib/stylist';
import { glyphOf } from '../../lib/zodiac';
import type { RootStackParamList } from '../../navigation/types';
import { useStyleTab } from '../../store/styleTab';
import { useStylist } from '../../store/stylist';
import { color, font } from '../../theme';
import type { StarsCard, StyleState } from '../../types/style';

type Nav = NativeStackNavigationProp<RootStackParamList>;
const PAPER = '#F3EEE7';

export function StyleScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  // Данные — из общего стора: прогреты на входе в приложение и лежат на телефоне, поэтому вкладка
  // не перещёлкивает «пусто» → «собран» на глазах (владелец 21.10). На каждом заходе — тихое
  // обновление: анкету и знак меняют соседние экраны.
  const style = useStyleTab((s) => s.style);
  const stars = useStyleTab((s) => s.stars);
  const collage = useStyleTab((s) => s.collage);
  // Волна 5: коллаж рисуется (10в) — карточка «Рисую» с «Смотреть»; готов — картинка вместо досок.
  const live = collage && collage !== 'off' && isLive(collage.collage) ? collage.collage : null;
  const done = collage && collage !== 'off' && collage.collage?.status === 'done' ? collage.collage.image_url : null;
  // Первый запуск без связи и без кэша — не вечные заглушки, а «Повторить» (гейт tester 21.10, L-9).
  const [failed, setFailed] = useState(false);
  const reload = useCallback(() => {
    void useStyleTab
      .getState()
      .refresh()
      .then(() => setFailed(useStyleTab.getState().style == null));
  }, []);
  useFocusEffect(reload);

  const openMood = () => {
    if (style?.stage === 'built') nav.navigate('MoodResult');
    else {
      if (style?.stage === 'partial') track('client:mood_resume', {});
      nav.navigate('Mood');
    }
  };

  const built = style?.stage === 'built' && style.profile != null;
  const sub = built && stars !== 'none' && stars != null ? 'Мудборд и знак учтены в образах' : 'Из чего собираю образы';

  return (
    <ScrollView
      style={styles.root}
      contentContainerStyle={[styles.content, { paddingTop: insets.top + 16 }]}
      showsVerticalScrollIndicator={false}
    >
      <Text style={styles.title} accessibilityRole="header">
        Стиль
      </Text>
      <Text style={styles.sub}>{sub}</Text>

      {style == null && failed ? (
        <Pressable onPress={reload} accessibilityRole="button" style={styles.retry}>
          <Text style={styles.retryText}>Не загрузилось · Повторить</Text>
        </Pressable>
      ) : null}
      {style == null ? (
        <Placeholder variant="mood" />
      ) : live ? (
        <MoodCard state={style} drawing onOpen={() => nav.navigate('MoodBuild', { buildId: live.build_id })} />
      ) : built ? (
        <MoodBuilt state={style} image={done} onOpen={openMood} />
      ) : (
        <MoodCard state={style} onOpen={openMood} />
      )}

      {stars == null ? (
        <Placeholder variant="night" />
      ) : stars !== 'none' ? (
        <StarsBuilt card={stars} onOpen={() => nav.navigate('StarsCard', { from: 'tab' })} />
      ) : (
        <Pressable
          onPress={() => nav.navigate('StarsDate', { then: 'card' })}
          accessibilityRole="button"
          style={({ pressed }) => [styles.night, styles.nightEmpty, pressed && styles.pressed]}
        >
          <CardSky height={200} />
          <View style={styles.cardHead}>
            <Text style={styles.nightTitle}>Звёзды</Text>
          </View>
          <Text style={styles.nightText}>Характер и вкус твоего знака: цвета, ткани, крой. Без прогнозов.</Text>
          <View style={styles.outlineBtn}>
            <Text style={styles.outlineBtnText}>Указать знак</Text>
          </View>
        </Pressable>
      )}

      <NitCard onOpen={() => nav.navigate('Stylist', { entry: 'style' })} />

      <Pressable
        onPress={() => {
          track('client:style_explain_open', {});
          nav.navigate('StyleExplain');
        }}
        accessibilityRole="button"
        style={({ pressed }) => [styles.explain, pressed && styles.pressed]}
      >
        <Text style={styles.explainText}>Что учитываю в образах</Text>
        <Ionicons name="chevron-forward" size={18} color={color.muted} />
      </Pressable>
    </ScrollView>
  );
}

const THREAD = require('../../../assets/stylist/nit-thread.png');

/** Роза Нити (6.4): пусто — «ИИ-стилист…» и «Спросить»; есть переписка — последняя реплика и
 *  «Продолжить», без времени (владелец 22.10); непрочитанный ответ — точка у заголовка. Без линии у
 *  «Нить» (21.10). */
function NitCard({ onOpen }: { onOpen: () => void }) {
  const messages = useStylist((s) => s.messages);
  const lastSeen = useStylist((s) => s.lastSeenId);
  const quote = roseQuote(messages);
  const unread = hasUnread(messages, lastSeen);
  return (
    <Pressable
      onPress={onOpen}
      accessibilityRole="button"
      accessibilityLabel={unread ? 'Нить, новый ответ' : 'Нить'}
      style={({ pressed }) => [styles.nit, pressed && styles.pressed]}
    >
      <Image source={THREAD} style={styles.nitThread} accessibilityIgnoresInvertColors />
      <View style={styles.cardHead}>
        <Text style={styles.nitTitle}>Нить</Text>
        {unread ? <View style={styles.nitDot} /> : null}
      </View>
      <Text style={styles.nitText} numberOfLines={quote ? 2 : 3}>
        {quote ?? 'ИИ-стилист. Спроси, что надеть, с чем носить и чего не хватает.'}
      </Text>
      <View style={styles.nitBtn}>
        <Text style={styles.nitBtnText}>{quote ? 'Продолжить' : 'Спросить'}</Text>
      </View>
    </Pressable>
  );
}

/** Заглушка той же формы, пока данных нет совсем (первый запуск): без смены одной плашки на
 *  другую. Тихо дышит; при «Уменьшении движения» — стоит. */
function Placeholder({ variant }: { variant: 'mood' | 'night' }) {
  const reduce = useReducedMotion();
  const pulse = useSharedValue(1);
  useEffect(() => {
    if (!reduce) pulse.set(withRepeat(withTiming(0.55, { duration: 900 }), -1, true));
  }, [pulse, reduce]);
  const breath = useAnimatedStyle(() => ({ opacity: pulse.get() }));
  return (
    <Animated.View
      style={[variant === 'mood' ? styles.phMood : styles.phNight, breath]}
      accessibilityLabel="Загружаю"
    />
  );
}

function MoodCard({
  state,
  onOpen,
  drawing = false,
}: {
  state: StyleState | null;
  onOpen: () => void;
  /** 10в: коллаж рисуется — «Рисую твой мудборд», «Смотреть», без полоски шагов. */
  drawing?: boolean;
}) {
  const partial = !drawing && state?.stage === 'partial';
  // Общий счёт по всем шагам: доски и вопросы после них (владелец 21.10).
  const prog = state ? moodProgress(state) : null;
  const left = prog ? Math.max(0, prog.total - prog.done) : 0;
  const share = prog && prog.total ? prog.done / prog.total : 0;
  const ready = partial && prog?.next == null;
  const fan = state?.deck.slice(0, 3) ?? [];
  return (
    <Pressable onPress={onOpen} accessibilityRole="button" style={({ pressed }) => [styles.mood, pressed && styles.pressed]}>
      {fan.map((b, i) => (
        <View
          key={b.n}
          style={[styles.fan, { left: 196 + i * 35, top: 26 - i * 8, transform: [{ rotate: `${FAN_TILT[i]}deg` }] }]}
        >
          <Img uri={apiUrl(b.img)} style={styles.fanImg} contentFit="cover" contentPosition="top" />
        </View>
      ))}
      <View style={styles.fanFade} pointerEvents="none" />
      <View style={styles.cardBody}>
        <View style={styles.cardHead}>
          <Text style={styles.moodTitle}>Мудборд</Text>
        </View>
        <Text style={styles.moodText}>
          {drawing
            ? 'Рисую твой мудборд. Пришлю, когда будет готов.'
            : partial
              ? ready
                ? 'Всё отвечено. Осталось собрать.'
                : `Пройдено ${prog?.done ?? 0} из ${prog?.total ?? 0} шагов. Ответы сохранены.`
              : '10 досок свайпом и пара вопросов. Нарисую твой коллаж.'}
        </Text>
        {partial ? (
          <View style={styles.track}>
            <View style={[styles.bar, { width: `${Math.round(share * 100)}%` }]} />
          </View>
        ) : null}
        <View style={styles.darkBtn}>
          <Text style={styles.darkBtnText}>
            {drawing ? 'Смотреть' : ready ? 'Собрать' : partial ? `Продолжить · осталось ${left}` : 'Собрать · 4 минуты'}
          </Text>
        </View>
      </View>
    </Pressable>
  );
}

function MoodBuilt({ state, image, onOpen }: { state: StyleState; image: string | null; onOpen: () => void }) {
  const profile = state.profile!;
  const boards = profile.boards.slice(0, 3);
  return (
    <View style={styles.builtWrap}>
      {/* Слот коллажа: нарисованный коллаж (волна 5), до него — её понравившиеся доски. */}
      <Pressable
        onPress={onOpen}
        accessibilityRole="button"
        accessibilityLabel="Открыть мудборд"
        style={[styles.collage, image != null && styles.collageImage]}
      >
        {image ? (
          <Img uri={image} style={styles.tileFull} contentFit="cover" />
        ) : boards[0] ? (
          <Img uri={apiUrl(boards[0].img)} style={boards.length > 1 ? styles.tileBig : styles.tileFull} contentFit="cover" />
        ) : null}
        {boards.length > 1 ? (
          <View style={styles.tileCol}>
            {boards.slice(1).map((b) => (
              <Img key={b.n} uri={apiUrl(b.img)} style={styles.tileSmall} contentFit="cover" />
            ))}
          </View>
        ) : null}
      </Pressable>
      {/* «изменить» и точки палитры владелец 21.10 убрал: слова — и сразу «Открыть мудборд». */}
      <Text style={styles.words}>{profile.words.join(' · ')}</Text>
      <Pressable onPress={onOpen} accessibilityRole="button" style={({ pressed }) => [styles.lightBtn, pressed && styles.pressed]}>
        <Text style={styles.lightBtnText}>Открыть мудборд ›</Text>
      </Pressable>
    </View>
  );
}

/** Веер досок на карточке мудборда (холст `Prisms`, `StyleProgress`). */
const FAN_TILT = [-9, 2, 11] as const;

/** Звёзды и созвездие на ночных карточках вкладки — точки и ломаная из холста (`Prisms`, `StyleDone`),
 *  координаты карточки 342 × 200; по высоте тянутся под карточку. Статичные: живое небо — на экранах
 *  звёзд, здесь оно было бы шумом над списком. */
const SKY_DOTS: readonly (readonly [x: number, y: number, r: number, o: number])[] = [
  [41, 36, 2.2, 0.6],
  [294, 24, 1.4, 0.9],
  [246, 84, 1.4, 0.6],
  [68, 148, 2.2, 0.9],
  [171, 172, 1.4, 0.6],
  [318, 140, 1.4, 0.9],
  [123, 60, 2.2, 0.6],
];
const SKY_LINE: readonly (readonly [x: number, y: number])[] = [
  [212, 40],
  [246, 84],
  [294, 100],
  [318, 140],
];

function CardSky({ height }: { height: number }) {
  const { width } = useWindowDimensions();
  const kx = (width - 48) / 342;
  const ky = height / 200;
  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      {SKY_LINE.slice(1).map(([x2, y2], i) => {
        const [x1, y1] = SKY_LINE[i] as readonly [number, number];
        const ax = x1 * kx;
        const ay = y1 * ky;
        const dx = x2 * kx - ax;
        const dy = y2 * ky - ay;
        return (
          <View
            key={i}
            style={[
              styles.skyLine,
              { left: ax, top: ay, width: Math.hypot(dx, dy), transform: [{ rotate: `${Math.atan2(dy, dx)}rad` }] },
            ]}
          />
        );
      })}
      {SKY_DOTS.map(([x, y, r, o], i) => (
        <View
          key={i}
          style={[styles.skyDot, { left: x * kx - r, top: y * ky - r, width: r * 2, height: r * 2, borderRadius: r, opacity: o }]}
        />
      ))}
    </View>
  );
}

function StarsBuilt({ card, onOpen }: { card: StarsCard; onOpen: () => void }) {
  return (
    <Pressable
      onPress={onOpen}
      accessibilityRole="button"
      // Высота 380 — под ряд её вещей внизу (холст `StyleDone`); вещей под знак нет — карточка по
      // содержимому, без пустого поля (владелец 22.10: «блок звёзд растянулся»).
      style={({ pressed }) => [styles.night, card.items.length > 0 && styles.nightBuilt, pressed && styles.pressed]}
    >
      <CardSky height={card.items.length > 0 ? 380 : 260} />
      <Text style={styles.nightGlyph} aria-hidden>
        {glyphOf(card.sign)}
      </Text>
      <View style={styles.cardHead}>
        <Text style={styles.kicker}>ЗВЁЗДЫ</Text>
      </View>
      <Text style={styles.signName}>{card.name}</Text>
      {card.venus ? <Text style={styles.venus}>{card.venus}</Text> : null}
      <Text style={styles.archetype}>{card.archetype}</Text>
      <View style={styles.paletteRow}>
        {card.palette.map((hex) => (
          <View key={hex} style={[styles.swatch, styles.swatchNight, { backgroundColor: hex }]} />
        ))}
      </View>
      <View style={[styles.nightFoot, card.items.length === 0 && styles.nightFootBare]}>
        <View style={styles.thumbs}>
          {card.items.slice(0, 3).map((it) => (
            <View key={it.id} style={styles.thumb}>
              <Img uri={it.image} style={styles.thumbImg} contentFit="contain" />
            </View>
          ))}
        </View>
        <Text style={styles.open}>Открыть ›</Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  content: { paddingHorizontal: 24, paddingBottom: 32 },
  title: { fontFamily: font.display, fontSize: 26, lineHeight: 30, letterSpacing: -0.5, color: color.ink },
  sub: { marginTop: 2, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  pressed: { opacity: 0.85 },
  cardHead: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  cardBody: { flex: 1 },
  // Мудборд, бумага досок
  mood: {
    marginTop: 20,
    height: 200,
    padding: 20,
    borderRadius: 24,
    backgroundColor: PAPER,
    overflow: 'hidden',
    borderWidth: 1,
    borderColor: '#e6d6dc',
  },
  fan: {
    position: 'absolute',
    width: 118,
    height: 177,
    borderRadius: 10,
    boxShadow: '0 10px 24px -12px rgba(44,42,38,0.45)',
  },
  fanImg: { width: '100%', height: '100%', borderRadius: 10 },
  // Холст: бумага держит текст слева и мягко отпускает веер к краю.
  fanFade: {
    ...StyleSheet.absoluteFill,
    experimental_backgroundImage:
      'linear-gradient(90deg, #F3EEE7 46%, rgba(243,238,231,0.55) 68%, rgba(243,238,231,0) 100%)',
  },
  moodTitle: { fontFamily: font.display, fontSize: 22, lineHeight: 26, letterSpacing: -0.4, color: color.ink },
  moodText: { marginTop: 10, maxWidth: 190, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.ink },
  track: { marginTop: 10, width: 190, height: 4, borderRadius: 2, backgroundColor: '#e6d6dc', overflow: 'hidden' },
  bar: { height: 4, borderRadius: 2, backgroundColor: '#a8425f' },
  darkBtn: {
    marginTop: 'auto',
    alignSelf: 'flex-start',
    height: 44,
    paddingHorizontal: 18,
    borderRadius: 12,
    backgroundColor: '#232323',
    justifyContent: 'center',
  },
  darkBtnText: { fontFamily: font.semibold, fontSize: 15, color: '#ffffff' },
  // Мудборд собран
  builtWrap: { marginTop: 16 },
  collage: {
    flexDirection: 'row',
    gap: 8,
    padding: 8,
    aspectRatio: 2 / 3,
    borderRadius: 20,
    backgroundColor: '#f4f1ec',
    borderWidth: 1,
    borderColor: '#e6d6dc',
    overflow: 'hidden',
  },
  collageImage: { padding: 0 },
  tileFull: { flex: 1, borderRadius: 10 },
  tileBig: { flex: 1.1, borderRadius: 10 },
  tileCol: { flex: 1, gap: 8 },
  tileSmall: { flex: 1, borderRadius: 10 },
  words: { flex: 1, fontFamily: font.bold, fontSize: 22, lineHeight: 26, color: color.ink },
  paletteRow: { marginTop: 12, flexDirection: 'row', gap: 6 },
  swatch: { width: 22, height: 22, borderRadius: 11, borderWidth: 1, borderColor: 'rgba(39,33,40,0.12)' },
  swatchNight: { width: 22, height: 22, borderRadius: 11, borderColor: 'rgba(244,234,235,0.4)' },
  lightBtn: {
    marginTop: 12,
    height: 44,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: '#e6d6dc',
    alignItems: 'center',
    justifyContent: 'center',
  },
  lightBtnText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  // Звёзды, ночная бумага
  night: {
    marginTop: 20,
    padding: 20,
    borderRadius: 24,
    backgroundColor: NIGHT.bg,
    overflow: 'hidden',
  },
  nightEmpty: { height: 200 },
  // Холст `StyleDone`: карточка 380, низ (вещи и «Открыть ›») прижат к краю.
  nightBuilt: { minHeight: 380 },
  skyDot: { position: 'absolute', backgroundColor: '#E8D9B5' },
  skyLine: { position: 'absolute', height: 1, backgroundColor: '#6F6C8E', transformOrigin: 'left center' },
  phMood: {
    marginTop: 20,
    height: 200,
    borderRadius: 24,
    backgroundColor: PAPER,
    borderWidth: 1,
    borderColor: '#e6d6dc',
  },
  retry: { marginTop: 16, minHeight: 44, justifyContent: 'center' },
  retryText: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  phNight: { marginTop: 20, height: 240, borderRadius: 24, backgroundColor: NIGHT.bg },
  nightGlyph: {
    position: 'absolute',
    right: -26,
    top: '50%',
    marginTop: -110,
    fontSize: 220,
    lineHeight: 220,
    color: '#2E2D4F',
  },
  nightTitle: { fontFamily: font.display, fontSize: 22, lineHeight: 26, letterSpacing: -0.4, color: NIGHT.ink },
  nightText: { marginTop: 10, maxWidth: 250, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: NIGHT.ink },
  outlineBtn: {
    marginTop: 'auto',
    alignSelf: 'flex-start',
    height: 44,
    paddingHorizontal: 18,
    borderRadius: 12,
    borderWidth: 1.5,
    borderColor: NIGHT.ink,
    justifyContent: 'center',
  },
  outlineBtnText: { fontFamily: font.semibold, fontSize: 15, color: NIGHT.ink },
  kicker: { fontFamily: font.semibold, fontSize: 13, lineHeight: 17, letterSpacing: 0.5, color: NIGHT.muted },
  signName: { marginTop: 10, fontFamily: font.display, fontSize: 28, lineHeight: 32, letterSpacing: -0.5, color: NIGHT.ink },
  venus: { marginTop: 2, fontFamily: font.regular, fontSize: 14, lineHeight: 18, color: NIGHT.muted },
  archetype: { marginTop: 10, maxWidth: 240, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: NIGHT.ink },
  nightFoot: {
    marginTop: 'auto',
    paddingTop: 16,
    flexDirection: 'row',
    alignItems: 'flex-end',
    justifyContent: 'space-between',
    gap: 12,
  },
  nightFootBare: { marginTop: 8, justifyContent: 'flex-end' },
  thumbs: { flexDirection: 'row', gap: 8 },
  thumb: {
    width: 68,
    height: 72,
    padding: 8,
    borderRadius: 12,
    backgroundColor: '#232240',
    alignItems: 'center',
    justifyContent: 'center',
  },
  thumbImg: { width: '100%', height: '100%' },
  open: { fontFamily: font.semibold, fontSize: 15, color: NIGHT.ink },
  // Роза Нити (холст `StyleDone`, `StyleNitUnread`)
  nit: {
    marginTop: 20,
    minHeight: 176,
    padding: 20,
    borderRadius: 24,
    backgroundColor: color.primaryDeep,
    overflow: 'hidden',
  },
  nitThread: { position: 'absolute', right: -34, top: -8, width: 260, height: 200 },
  nitTitle: { fontFamily: font.display, fontSize: 22, lineHeight: 26, letterSpacing: -0.4, color: color.surface },
  nitDot: {
    width: 10,
    height: 10,
    borderRadius: 5,
    backgroundColor: color.onDeepAccent,
    boxShadow: '0 0 0 3px rgba(245,198,166,0.25)',
  },
  nitText: { marginTop: 10, marginBottom: 14, maxWidth: 240, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.surface },
  nitBtn: {
    marginTop: 'auto',
    alignSelf: 'flex-start',
    height: 44,
    paddingHorizontal: 18,
    borderRadius: 12,
    borderWidth: 1.5,
    borderColor: color.surface,
    justifyContent: 'center',
  },
  nitBtnText: { fontFamily: font.semibold, fontSize: 15, color: color.surface },
  // «Что учитываю»
  explain: {
    marginTop: 20,
    minHeight: 52,
    paddingHorizontal: 16,
    borderRadius: 14,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: '#e6d6dc',
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  explainText: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
});
