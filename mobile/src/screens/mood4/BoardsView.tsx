/**
 * Тройка мудбордов: Г7 «Рисую три мудборда» и Г8 «Твои мудборды» (холст Mb4Wait, Mb4Result,
 * Mb4ResultNoPhoto). Состояние — `GET /style/collage` раз в 3 с и сразу по сокету (`mood:plan` —
 * названия трёх, `mood:board` — готов очередной). Ожидание: строки с названиями, заглушки
 * проявляются по готовности. Результат: карусель 4:5 вбок, тап — на весь экран с жалобой;
 * «Нарисовать ещё три» — по лимиту, нет лимита — экран доступа (D-189).
 *
 * `entry` — шаг входа: город одной просьбой, с 90 с «Дальше, мудборды пришлю», сбой — «Идём
 * дальше» к Нити. `tab` — вкладка «Стиль»: «Ещё три направления» и «Изменить ответы».
 */
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  type NativeScrollEvent,
  type NativeSyntheticEvent,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getCollage, reportCollage, startCollage } from '../../api/style';
import { CitySheet, type CitySheetHandle } from '../../components/onboarding2/CitySheet';
import { Img } from '../../components/ui/Img';
import { PhotoViewer } from '../../components/ui/PhotoViewer';
import { newInteractionId } from '../../lib/feedSignals';
import { haptics } from '../../lib/haptics';
import { openPaywall } from '../../lib/paywall';
import { askPushPrimer } from '../../lib/pushPrimer';
import type { RootStackParamList } from '../../navigation/types';
import { notifyDialog, showDialog } from '../../store/dialog';
import { useMoodLive } from '../../store/moodLive';
import { useStyleTab } from '../../store/styleTab';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { MoodBoard, MoodReportReason, StyleCollageState } from '../../types/style';
import { M4Ask, M4Bar, M4Dots, M4Link, M4Main, M4Sub, M4Title, PAPER } from './parts';

const POLL_MS = 3000;
const LONG_MS = 90_000;
const CARD_W = 294;
const CARD_GAP = 14;

const PHOTO_NAME: Record<string, string> = { face1: 'Лицо прямо', face2: 'Лицо в повороте', body: 'В полный рост' };

const REPORT: { id: MoodReportReason; label: string }[] = [
  { id: 'not_me', label: 'Не похожа на себя, искажена фигура' },
  { id: 'indecent', label: 'Неприличное' },
  { id: 'someone_else', label: 'Чужое лицо' },
  { id: 'other', label: 'Другое' },
];

type Nav = NativeStackNavigationProp<RootStackParamList>;

/**
 * Поставить тройку. Лимит кончился — экран доступа (D-189) с датой следующей; уже рисуется — `true`
 * (экран тройки покажет её). Иначе — текст ошибки тостом.
 */
export async function startTriple(
  nav: Nav,
  trigger: 'try' | 'rebuild',
  showToast: (m: string) => void,
): Promise<boolean> {
  try {
    await startCollage({ req_id: newInteractionId(), trigger });
    haptics.commit();
    void useStyleTab.getState().refresh();
    return true;
  } catch (e) {
    // Суточный потолок на человека покупкой не снимается — только слова сервера, без экрана доступа
    // (гейт tester 20.11, MEDIUM-2).
    if (e instanceof ApiClientError && e.code === 'mood_day_limit') {
      showToast(e.message);
      return false;
    }
    if (e instanceof ApiClientError && e.code === 'mood_gen_limit') {
      const until = (e.details as { gen_next_at?: string } | undefined)?.gen_next_at ?? null;
      if (!(await openPaywall(nav, { trigger: 'mood', until }))) showToast(e.message);
      return false;
    }
    if (e instanceof ApiClientError && e.code === 'mood_build_busy') return true;
    showToast(e instanceof ApiClientError ? e.message : 'Нет связи. Попробуй ещё раз.');
    return false;
  }
}

export function BoardsView({
  mode,
  city,
  onLooks,
  onBack,
  onEdit,
  onCity,
}: {
  mode: 'entry' | 'tab';
  /** Вход: город уже известен — просьбы нет. */
  city?: string | null;
  /** Вход: к Нити (`ready` — тройка готова, иначе «без мудбордов»). */
  onLooks?: (ready: boolean) => void;
  onBack?: () => void;
  /** Вкладка: «Изменить ответы». */
  onEdit?: () => void;
  onCity?: () => void;
}) {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const { width } = useWindowDimensions();
  const showToast = useToast((s) => s.show);
  const live = useMoodLive((s) => s.last);
  const [data, setData] = useState<StyleCollageState | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [long, setLong] = useState(false);
  const [askCity, setAskCity] = useState(mode === 'entry' && !city);
  const [cur, setCur] = useState(0);
  const [zoom, setZoom] = useState<MoodBoard | null>(null);
  const [again, setAgain] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const citySheet = useRef<CitySheetHandle>(null);
  const primed = useRef(false);

  const load = useCallback(() => {
    getCollage()
      .then((d) => {
        setData(d);
        setLoadFailed(false);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiClientError && e.status === 404) setData({ collage: null } as StyleCollageState);
        else setLoadFailed(true);
      });
  }, []);

  const c = data?.collage ?? null;
  const status = c?.status ?? (data ? 'failed' : 'queued');
  const building = status === 'queued' || status === 'building';
  const boards = c?.boards ?? [];
  const ready = status === 'done' && boards.some((b) => b.status === 'done');
  const deferred = building && c?.step === 'deferred';

  useEffect(() => {
    load();
  }, [load]);

  // Опрос — пока сборка идёт или состояние ещё не пришло; готово или сбой — тихо.
  const polling = building || data == null;
  useEffect(() => {
    if (!polling) return;
    const t = setInterval(load, POLL_MS);
    return () => clearInterval(t);
  }, [polling, load]);

  useEffect(() => {
    if (live && c && live.buildId === c.build_id) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live?.seq]);

  useEffect(() => {
    if (mode !== 'entry') return;
    const l = setTimeout(() => setLong(true), LONG_MS);
    return () => clearTimeout(l);
  }, [mode]);

  // Город решён (или его не просили) — один раз просим пуш «мудборды готовы».
  useEffect(() => {
    if (askCity || primed.current || !building) return;
    primed.current = true;
    void askPushPrimer('mood_build');
  }, [askCity, building]);

  const drawAgain = useCallback(
    async (trigger: 'try' | 'rebuild' = 'try') => {
      if (again) return;
      setAgain(true);
      if (await startTriple(nav, trigger, showToast)) {
        setCur(0);
        load();
      }
      setAgain(false);
    },
    [again, load, nav, showToast],
  );

  const report = useCallback(async () => {
    if (!c) return;
    const id = await showDialog({
      title: 'Что не так с мудбордом?',
      actions: [
        ...REPORT.map((r) => ({ id: r.id, label: r.label, tone: 'cancel' as const })),
        { id: 'cancel', label: 'Отмена', tone: 'cancel' },
      ],
    });
    const reason = REPORT.find((r) => r.id === id)?.id;
    if (!reason) return;
    try {
      await reportCollage(c.build_id, reason, null);
      setZoom(null);
      await notifyDialog({ title: 'Спасибо, посмотрим', body: 'Ответим в течение 48 часов.' });
    } catch {
      showToast('Не отправилось. Попробуй ещё раз.');
    }
  }, [c, showToast]);

  const leave = (withBoards: boolean) => {
    if (leaving || !onLooks) return;
    setLeaving(true);
    onLooks(withBoards);
  };

  const onCarousel = (e: NativeSyntheticEvent<NativeScrollEvent>) => {
    const i = Math.round(e.nativeEvent.contentOffset.x / (CARD_W + CARD_GAP));
    if (i !== cur) {
      setCur(i);
      haptics.tick();
    }
  };

  const pad = { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 16 };

  // ── Г8: готово ──────────────────────────────────────────────────────────────────────────────
  if (ready && c) {
    const shown = boards.filter((b) => b.status !== 'pending');
    const board = shown[Math.min(cur, shown.length - 1)];
    const bad = Object.entries(c.photos ?? {}).filter(([, v]) => v && v !== 'ok');
    const note = !c.face
      ? 'Добавишь фото в профиле, и следующие будут с тобой.'
      : bad.length
        ? `${bad.map(([k]) => PHOTO_NAME[k] ?? 'Фото').join(', ')}: фото не подошло, замени в профиле.`
        : null;
    const side = (width - CARD_W) / 2;
    return (
      <View style={[styles.root, pad]}>
        {onBack ? <M4Bar onBack={onBack} /> : null}
        <M4Title top={onBack ? 4 : 0}>Твои мудборды</M4Title>
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          snapToInterval={CARD_W + CARD_GAP}
          decelerationRate="fast"
          onScroll={onCarousel}
          scrollEventThrottle={32}
          style={[styles.carousel, { width }]}
          contentContainerStyle={{ paddingHorizontal: side, gap: CARD_GAP, alignItems: 'center' }}
        >
          {shown.map((b, i) => (
            <Pressable
              key={b.n}
              onPress={() => b.image_url && setZoom(b)}
              disabled={!b.image_url}
              accessibilityRole="imagebutton"
              accessibilityLabel={`Мудборд «${b.title ?? ''}». Открыть крупно`}
              style={[styles.card, i !== cur && styles.cardSide]}
            >
              {b.image_url ? (
                <Img uri={b.image_url} style={styles.cardImg} contentFit="cover" priority={i === 0 ? 'high' : 'normal'} />
              ) : (
                <View style={styles.cardFailed}>
                  <Text style={styles.cardFailedText}>Этот не получился</Text>
                </View>
              )}
            </Pressable>
          ))}
        </ScrollView>
        <M4Dots n={shown.length} cur={cur} top={10} />
        <Text style={styles.cap}>{board?.title ?? ''}</Text>
        {board?.line ? <Text style={styles.line}>{board.line}</Text> : null}
        {note ? <Text style={styles.note}>{note}</Text> : null}
        <View style={styles.flex} />
        {mode === 'entry' ? (
          <>
            <M4Main label="Смотреть образы" busy={leaving} onPress={() => leave(true)} />
            <M4Link label="Нарисовать ещё три" onPress={() => void drawAgain()} />
          </>
        ) : (
          <>
            <M4Main label="Ещё три направления" busy={again} onPress={() => void drawAgain()} />
            {onEdit ? <M4Link label="Изменить ответы" onPress={onEdit} /> : null}
          </>
        )}
        <PhotoViewer
          uri={zoom?.image_url ?? null}
          onClose={() => setZoom(null)}
          onReport={() => void report()}
          accessibilityLabel={zoom?.title ? `Мудборд «${zoom.title}»` : 'Мудборд'}
          hint="Создано нейросетью. Щипок приближает"
        />
      </View>
    );
  }

  // ── вкладка: тройки ещё не было ─────────────────────────────────────────────────────────────
  if (mode === 'tab' && data != null && c == null) {
    return (
      <View style={[styles.root, pad]}>
        {onBack ? <M4Bar onBack={onBack} /> : null}
        <M4Title top={onBack ? 4 : 0}>Мудбордов пока нет</M4Title>
        <M4Sub>Нарисую три мудборда по твоим ответам. Около минуты.</M4Sub>
        <View style={styles.flex} />
        <M4Main label="Нарисовать" busy={again} onPress={() => void drawAgain('rebuild')} />
        {onEdit ? <M4Link label="Изменить ответы" onPress={onEdit} /> : null}
      </View>
    );
  }

  // ── сбой ────────────────────────────────────────────────────────────────────────────────────
  const failed = status === 'failed' || (data != null && c == null);
  if (failed && !building) {
    return (
      <View style={[styles.root, pad]}>
        {onBack ? <M4Bar onBack={onBack} /> : null}
        <M4Title top={onBack ? 4 : 0}>Не получилось</M4Title>
        <M4Sub>
          {mode === 'entry'
            ? 'Мудборды сейчас не нарисовались. Нить подберёт образы по твоим ответам.'
            : 'Мудборды не нарисовались. Ответы сохранены, лимит не потрачен.'}
        </M4Sub>
        <View style={styles.flex} />
        {mode === 'entry' ? (
          <M4Main label="Смотреть образы" busy={leaving} onPress={() => leave(false)} />
        ) : (
          <M4Main label="Попробовать ещё раз" busy={again} onPress={() => void drawAgain('rebuild')} />
        )}
      </View>
    );
  }

  // ── Г7: рисую ───────────────────────────────────────────────────────────────────────────────
  const rows: (MoodBoard | null)[] = boards.length ? boards : [null, null, null];
  return (
    <View style={[styles.root, pad]}>
      {onBack ? <M4Bar onBack={onBack} /> : <View style={styles.barSpace} />}
      <M4Title top={0}>{deferred ? 'Сейчас много желающих' : 'Рисую три мудборда'}</M4Title>
      <M4Sub>
        {deferred
          ? 'Нарисую через пару часов и пришлю пуш. Ответы сохранены.'
          : 'Около минуты. Можно уйти, пришлю, когда будут готовы.'}
      </M4Sub>
      <View style={styles.rows}>
        {rows.map((b, i) => (
          <View key={b?.n ?? i} style={[styles.row, i > 0 && styles.rowLine]}>
            {b?.image_url ? (
              <Img uri={b.image_url} style={styles.thumb} contentFit="cover" />
            ) : (
              <View style={[styles.thumb, styles.thumbWait]} accessibilityRole="progressbar" accessibilityLabel="Мудборд рисуется" />
            )}
            <View style={styles.flex}>
              {b?.title ? (
                <>
                  <Text style={styles.rowTitle}>{b.title}</Text>
                  {b.line ? <Text style={styles.rowLineText}>{b.line}</Text> : null}
                </>
              ) : (
                <>
                  <View style={[styles.skel, { width: '58%' }]} />
                  <View style={[styles.skel, styles.skelThin, { width: '86%' }]} />
                </>
              )}
            </View>
          </View>
        ))}
      </View>
      {mode === 'entry' && askCity ? (
        <M4Ask
          title="Где ты сейчас?"
          body="Город нужен для погоды: «Сегодня» подберёт образ под неё."
          main="Определить город"
          onMain={() => citySheet.current?.open()}
          alt="Потом"
          onAlt={() => setAskCity(false)}
        />
      ) : mode === 'entry' && (long || deferred) ? (
        <M4Ask
          title={deferred ? 'Нарисую позже' : 'Дольше обычного'}
          body="Можно идти дальше: Нить подберёт образы по твоим ответам, а мудборды пришлю."
          main="Дальше, мудборды пришлю"
          onMain={() => leave(false)}
          busy={leaving}
        />
      ) : loadFailed ? (
        <M4Ask
          title="Нет связи"
          body="Мудборды рисуются дальше. Покажу, как появится сеть, ответы сохранены."
          main="Повторить"
          onMain={load}
        />
      ) : null}
      {mode === 'entry' ? (
        <CitySheet
          ref={citySheet}
          onDone={() => {
            setAskCity(false);
            onCity?.();
          }}
        />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: 24, backgroundColor: PAPER },
  flex: { flex: 1 },
  barSpace: { height: 44 },
  carousel: { flexGrow: 0, marginTop: 14, marginLeft: -24, height: 382 },
  card: {
    width: CARD_W,
    height: 368,
    borderRadius: 20,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
    shadowColor: '#272128',
    shadowOpacity: 0.35,
    shadowRadius: 18,
    shadowOffset: { width: 0, height: 14 },
    elevation: 5,
  },
  cardSide: { opacity: 0.55, transform: [{ scale: 0.94 }] },
  cardImg: { width: '100%', height: '100%' },
  cardFailed: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 24 },
  cardFailedText: { fontFamily: font.semibold, fontSize: 15, color: color.muted, textAlign: 'center' },
  cap: {
    marginTop: 6,
    textAlign: 'center',
    fontFamily: font.display,
    fontSize: 18,
    lineHeight: 23,
    color: color.ink,
  },
  line: { marginTop: 4, textAlign: 'center', fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: color.muted },
  note: { marginTop: 8, textAlign: 'center', fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  rows: { marginTop: 16 },
  row: { flexDirection: 'row', gap: 12, alignItems: 'center', paddingVertical: 10 },
  rowLine: { borderTopWidth: 1, borderTopColor: color.line },
  thumb: { width: 64, height: 80, borderRadius: 12 },
  thumbWait: { backgroundColor: '#e3dbd3' },
  rowTitle: { fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.ink },
  rowLineText: { marginTop: 2, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  skel: { height: 14, borderRadius: 7, backgroundColor: color.line },
  skelThin: { marginTop: 8, height: 10, borderRadius: 5 },
});
