/**
 * M11 «Твой мудборд» (волна 5, `21-wave5-spec.md` 6.3–6.5; холст v97 `MoodResult`, `MoodResultBottom`,
 * `MoodResultZero`, `MoodResultStale`, `MoodMeh`, `MoodReport`, `MoodWordsSheet`).
 *
 * Коллаж 2:3 рисует нейросеть по её ответам (с ней на нём — по согласию `mood_face`). Реакция —
 * ♡ и 👎 значками в углу коллажа, как плитки Нити; «Поделиться» — единственная заливка; «Нарисовать
 * иначе» с остатком пересборок; «С моим фото | Без моего фото» — переключатель согласия, сборку не
 * тратит (бриф impeccable 22.10). Тихая ссылка «Вернуть прежний»; жалоба — в шторке 👎 (23.10).
 *
 * Решения владельца 21.10 с волны 3 остаются: шапка как у профиля, слово меняется тапом по нему
 * (M11б), «изменить» и точки палитры не рисуем. Коллаж выключен на сервере (404) или ещё не
 * рисовался — на его месте её доски, как в волне 3.
 */
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError, apiUrl } from '../../api/client';
import {
  getCollage,
  getStyle,
  getStyleShop,
  putStyleAnswers,
  reportCollage,
  resetStyle,
  restoreCollage,
  setMoodFaceConsent,
} from '../../api/style';
import { MOOD, PaletteMist } from '../../components/style/MoodParts';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { haptics } from '../../lib/haptics';
import {
  faceSkipText,
  isCollageOff,
  isLive,
  newReqId,
  openCollage,
  rebuildsLine,
} from '../../lib/moodCollage';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { confirmDialog } from '../../store/dialog';
import { useProfile } from '../../store/profile';
import { useStyleTab } from '../../store/styleTab';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type {
  CollageReason,
  CollageTrigger,
  MehReason,
  MoodReportReason,
  StyleCollageState,
  StyleShopRow,
  StyleState,
} from '../../types/style';

type Nav = NativeStackNavigationProp<RootStackParamList>;
type Collage = StyleCollageState | 'off' | null;

const MEH_CHIPS: { key: MehReason; label: string; faceOnly?: boolean }[] = [
  { key: 'colors', label: 'Не мои цвета' },
  { key: 'mood', label: 'Не моё настроение' },
  { key: 'common', label: 'Как у всех' },
  { key: 'not_me', label: 'Не похожа на себя', faceOnly: true },
  { key: 'other', label: 'Другое' },
];
const REPORT_REASONS: { key: MoodReportReason; label: string }[] = [
  { key: 'not_me', label: 'Не похожа на себя, искажена фигура' },
  { key: 'indecent', label: 'Неприличное' },
  { key: 'someone_else', label: 'Чужое лицо' },
  { key: 'other', label: 'Другое' },
];

export function MoodResultScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const showToast = useToast((s) => s.show);
  const [state, setState] = useState<StyleState | null>(null);
  const [collage, setCollage] = useState<Collage>(null);
  const [shop, setShop] = useState<StyleShopRow | null>(null);
  // Свежее состояние — и экрану, и вкладке «Стиль»: вернувшись, она не покажет старое.
  const keep = (fresh: StyleState) => {
    setState(fresh);
    useStyleTab.getState().setStyle(fresh);
  };
  const [busy, setBusy] = useState(false);
  const [slot, setSlot] = useState<1 | 2 | 3>(1);
  const [own, setOwn] = useState('');
  const [ownOpen, setOwnOpen] = useState(false);
  const [meh, setMeh] = useState<MehReason[]>([]);
  const [report, setReport] = useState<MoodReportReason | null>(null);
  const [reportText, setReportText] = useState('');
  const [reportSent, setReportSent] = useState(false);
  const wordSheet = useRef<BottomSheetModal>(null);
  const mehSheet = useRef<BottomSheetModal>(null);
  const reportSheet = useRef<BottomSheetModal>(null);

  const loadCollage = useCallback(() => {
    getCollage()
      .then((c) => {
        // Сборка идёт — смотреть её, а не прежний коллаж (10в «Смотреть», пуш после «Потом»).
        if (isLive(c.collage)) nav.replace('MoodBuild', { buildId: c.collage.build_id });
        else setCollage(c);
      })
      .catch((e) => {
        if (isCollageOff(e)) setCollage('off');
      });
  }, [nav]);

  const load = useCallback(() => {
    getStyle()
      .then((s) => {
        if (s.stage !== 'built') nav.replace('Mood');
        else keep(s);
      })
      .catch(() => undefined);
    loadCollage();
    getStyleShop()
      .then(setShop)
      .catch(() => undefined);
  }, [nav, loadCollage]);
  useFocusEffect(load);

  const on = collage !== 'off' && collage != null ? collage : null;
  const c = on?.collage?.status === 'done' ? on.collage : null;
  const image = c?.image_url ?? null;
  const left = on?.gen_left ?? null;
  const nextAt = on?.gen_next_at ?? null;
  const canDraw = left == null || left > 0;

  // Просмотр готового коллажа — один раз на сборку.
  const viewed = useRef<number | null>(null);
  useEffect(() => {
    if (!c || !image || viewed.current === c.build_id) return;
    viewed.current = c.build_id;
    track('client:mood_result_view', { face: c.face });
  }, [c, image]);

  const backdrop = useCallback(
    (props: BottomSheetBackdropProps) => <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />,
    [],
  );

  const draw = async (trigger: CollageTrigger, reason: CollageReason | null = null) => {
    if (!canDraw) return;
    try {
      const res = await openCollage(
        (next) => (next.route === 'MoodBuild' ? nav.navigate('MoodBuild', next.params) : nav.navigate('MoodConsent', next.params)),
        trigger,
        reason,
      );
      if (res === 'off') showToast('Коллаж пока не рисуется. Ответы сохранены.');
    } catch {
      showToast('Не получилось. Проверь связь и попробуй ещё раз.');
    }
  };

  const like = async () => {
    haptics.commit();
    track('client:mood_reaction', { value: 'like' });
    try {
      keep(await putStyleAnswers({ reaction: 'like' }));
    } catch {
      showToast('Не получилось. Попробуй ещё раз.');
    }
  };

  const openMeh = () => {
    haptics.tick();
    setMeh([]);
    mehSheet.current?.present();
  };

  /** «Не очень»: отметка всегда; с пересборкой — новая генерация с причиной, тратит сборку. */
  const sendMeh = async (rebuild: boolean) => {
    track('client:mood_reaction', { value: 'meh' });
    if (meh.length) track('client:mood_meh', { reasons: meh.join(',') });
    try {
      keep(await putStyleAnswers({ reaction: 'meh', meh }));
    } catch {
      // отметка — не повод останавливать пересборку
    }
    mehSheet.current?.dismiss();
    if (rebuild) {
      const first = meh.find((m): m is Exclude<MehReason, 'items'> => m !== 'items') ?? null;
      void draw('meh', first);
    }
  };

  const setFace = async (want: boolean) => {
    if (!on || (on.face_consent === true) === want) return;
    haptics.tick();
    if (want) {
      // Согласие с текстом и галочкой — только на M10⁰. Рисует следующая сборка.
      nav.navigate('MoodConsent', { then: 'back' });
      return;
    }
    try {
      useProfile.getState().applyUser(await setMoodFaceConsent(false, false));
      track('client:mood_consent', { choice: 'without' });
      loadCollage();
    } catch {
      showToast('Не получилось. Попробуй ещё раз.');
    }
  };

  const restore = async () => {
    setBusy(true);
    try {
      await restoreCollage(newReqId());
      track('client:mood_restore_prev', {});
      haptics.commit();
      loadCollage();
      void useStyleTab.getState().refresh();
    } catch {
      showToast('Прежнего коллажа уже нет.');
    } finally {
      setBusy(false);
    }
  };

  const openReport = () => {
    setReport(null);
    setReportText('');
    setReportSent(false);
    reportSheet.current?.present();
  };

  const sendReport = async () => {
    if (!c || !report) return;
    try {
      await reportCollage(c.build_id, report, report === 'other' ? reportText.trim() : null);
      track('client:mood_report', { reason: report });
      setReportSent(true);
    } catch (e) {
      showToast(e instanceof ApiClientError && e.message ? e.message : 'Не получилось отправить.');
    }
  };

  const openWord = (n: 1 | 2 | 3) => {
    setSlot(n);
    setOwn('');
    setOwnOpen(false);
    wordSheet.current?.present();
  };

  const replaceWord = async (word: string, isOwn: boolean) => {
    const key = String(slot) as '1' | '2' | '3';
    const overrides = { ...(state?.answers.words_override ?? {}), [key]: word };
    try {
      keep(await putStyleAnswers({ words_override: overrides }));
      wordSheet.current?.dismiss();
      track('client:mood_word_change', { slot, own: isOwn });
    } catch (e) {
      showToast(e instanceof ApiClientError && e.message ? e.message : 'Не получилось сохранить слово.');
    }
  };

  const reset = async () => {
    const ok = await confirmDialog({
      title: 'Сбросить мудборд?',
      body: 'Ответы, профиль и коллажи сотрутся. Образы, которые уже собраны, останутся.',
      confirmLabel: 'Сбросить',
    });
    if (!ok) return;
    try {
      await resetStyle();
      void useStyleTab.getState().refresh();
      track('client:mood_reset', {});
      nav.goBack();
    } catch {
      showToast('Не получилось. Попробуй ещё раз.');
    }
  };

  if (state?.profile == null) {
    return (
      <View style={[styles.root, styles.center]}>
        <ActivityIndicator color={MOOD.muted} />
      </View>
    );
  }
  const profile = state.profile;
  const boards = profile.boards.slice(0, 3);
  const current = profile.words[slot - 1] ?? '';
  const alts = profile.alternatives?.[String(slot) as '1' | '2' | '3'] ?? [];
  const refineLeft = state.refine_deck.filter((b) => state.answers.boards?.[String(b.n)] == null).length;
  const line = rebuildsLine(left, nextAt);
  const skip = faceSkipText(c?.face_skip);
  const liked = profile.reaction === 'like';

  return (
    // Отдельная страница — шапка как у профиля: «‹» и заголовок (владелец 21.10), бумага с её палитрой фоном.
    <Screen
      title="Твой мудборд"
      onBack={() => nav.goBack()}
      background={
        <View style={styles.paper}>
          <PaletteMist palette={profile.palette.map((p) => p.hex)} />
        </View>
      }
    >
      <StatusBar style="dark" />
      <ScrollView
        contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 24 }]}
        showsVerticalScrollIndicator={false}
      >
        {c?.stale && canDraw ? (
          <View style={styles.stale}>
            <Text style={styles.staleText}>Ответы поменялись. Нарисовать заново?</Text>
            <Pressable onPress={() => void draw('rebuild')} accessibilityRole="button" style={styles.staleBtn}>
              <Text style={styles.link}>Нарисовать</Text>
            </Pressable>
          </View>
        ) : null}

        <View style={styles.collage}>
          {image ? (
            <Img uri={image} style={styles.full} contentFit="cover" accessibilityLabel="Твой коллаж, нарисован нейросетью" />
          ) : (
            <View style={styles.tiles} accessibilityLabel="Твои доски">
              {boards[0] ? (
                <Img uri={apiUrl(boards[0].img)} style={boards.length > 1 ? styles.tileBig : styles.full} contentFit="cover" />
              ) : null}
              {boards.length > 1 ? (
                <View style={styles.tileCol}>
                  {boards.slice(1).map((b) => (
                    <Img key={b.n} uri={apiUrl(b.img)} style={styles.tileSmall} contentFit="cover" />
                  ))}
                </View>
              ) : null}
            </View>
          )}
          {/* Реакция — на самом коллаже, как у плиток Нити (бриф 22.10). */}
          <View style={styles.reacts}>
            <Pressable
              onPress={() => void like()}
              accessibilityRole="button"
              accessibilityLabel="Нравится"
              accessibilityState={{ selected: liked }}
              hitSlop={6}
              style={styles.react}
            >
              <Ionicons name={liked ? 'heart' : 'heart-outline'} size={19} color={liked ? color.accentDeep : MOOD.ink} />
            </Pressable>
            <Pressable
              onPress={openMeh}
              accessibilityRole="button"
              accessibilityLabel="Не очень"
              accessibilityState={{ selected: profile.reaction === 'meh' }}
              hitSlop={6}
              style={styles.react}
            >
              <Ionicons name={profile.reaction === 'meh' ? 'thumbs-down' : 'thumbs-down-outline'} size={17} color={MOOD.ink} />
            </Pressable>
          </View>
          {busy ? (
            <View style={styles.busy}>
              <ActivityIndicator color={MOOD.ink} />
            </View>
          ) : null}
        </View>
        {/* Метку «Иллюстрация ИИ» под коллажем владелец 23.10 снял; метка на картинке шеринга остаётся. */}
        {image && skip ? <Text style={styles.ai}>{skip}</Text> : null}

        <Text style={styles.words}>
          {profile.words.map((w, i) => (
            <Text key={`${i}-${w}`} onPress={() => openWord((i + 1) as 1 | 2 | 3)} accessibilityRole="button">
              {i ? ' · ' : ''}
              {w}
            </Text>
          ))}
        </Text>

        {on ? (
          <>
            {image ? (
              <Pressable
                onPress={() => nav.navigate('MoodShare', { kind: 'mood' })}
                accessibilityRole="button"
                style={({ pressed }) => [styles.share, pressed && styles.pressed]}
              >
                <Ionicons name="share-outline" size={18} color="#ffffff" />
                <Text style={styles.shareText}>Поделиться</Text>
              </Pressable>
            ) : null}
            <Pressable
              onPress={() => void draw(image ? 'rebuild' : 'first')}
              disabled={!canDraw}
              accessibilityRole="button"
              accessibilityState={{ disabled: !canDraw }}
              style={({ pressed }) => [
                image ? styles.again : styles.share,
                !canDraw && (image ? styles.againOff : styles.shareOff),
                pressed && styles.pressed,
              ]}
            >
              <Text style={image ? [styles.againText, !canDraw && styles.offText] : styles.shareText}>
                {image ? 'Нарисовать иначе' : 'Нарисовать коллаж'}
              </Text>
              {canDraw && left != null && image ? <Text style={styles.againNote}>· ещё {left}</Text> : null}
            </Pressable>
            {!canDraw && line ? <Text style={styles.next}>{line}</Text> : null}

            <View style={styles.segment} accessibilityRole="radiogroup" accessibilityLabel="Рисовать с моим фото">
              {([true, false] as const).map((want) => {
                const sel = (on.face_consent === true) === want;
                return (
                  <Pressable
                    key={String(want)}
                    onPress={() => void setFace(want)}
                    accessibilityRole="radio"
                    accessibilityState={{ checked: sel }}
                    style={[styles.segBtn, sel && styles.segOn]}
                  >
                    <Text style={[styles.segText, sel && styles.segTextOn]}>{want ? 'С моим фото' : 'Без моего фото'}</Text>
                  </Pressable>
                );
              })}
            </View>

            {/* «Пожаловаться на коллаж» — в шторке 👎, не на странице (владелец 23.10). */}
            {image && c?.has_prev ? (
              <View style={styles.quiet}>
                <Pressable onPress={() => void restore()} disabled={busy} accessibilityRole="button" style={styles.quietBtn}>
                  <Text style={styles.link}>Вернуть прежний</Text>
                </Pressable>
              </View>
            ) : null}
          </>
        ) : null}

        <View style={styles.rule} />
        <Pressable
          onPress={() => {
            track('client:mood_shop_tap', {});
            nav.navigate('Tabs', { screen: 'Shops', params: { style: { seq: Date.now() } } });
          }}
          accessibilityRole="button"
          style={styles.shopHead}
        >
          <Text style={styles.shopTitle}>Вещи в твоём направлении · из магазинов</Text>
          <Ionicons name="chevron-forward" size={16} color={MOOD.muted} />
        </Pressable>
        <View style={styles.shopTiles}>
          {(shop?.items ?? []).slice(0, 2).map((p) => (
            <Pressable
              key={p.id}
              onPress={() => nav.navigate('ShopProduct', { id: p.id, source: 'mood', outEntry: 'mood' })}
              accessibilityRole="button"
              accessibilityLabel={p.title}
              style={styles.tile}
            >
              {p.pictures[0] ? <Img uri={p.pictures[0]} style={styles.full} contentFit="contain" /> : null}
            </Pressable>
          ))}
        </View>

        <Text style={styles.refineTitle}>Уточнить</Text>
        <Text style={styles.refineBody}>По желанию. Каждый ответ делает коллаж точнее.</Text>
        <View style={styles.refine}>
          {refineLeft > 0 ? (
            <RefineRow title={`Ещё ${refineLeft} доски`} sub="Минута свайпов" onPress={() => nav.navigate('Mood', { refine: 'boards' })} />
          ) : null}
          <RefineRow title="Растение" sub="Какое про тебя" onPress={() => nav.navigate('Mood', { refine: 'plant' })} />
          <RefineRow title="Место" sub="Где тебе хорошо" onPress={() => nav.navigate('Mood', { refine: 'place' })} />
          <RefineRow
            title="Своя фраза"
            sub="Предмет, место, запах"
            onPress={() => nav.navigate('Mood', { refine: 'phrase' })}
            last
          />
        </View>
        {on && image ? (
          <View style={styles.rebuildRow}>
            <Text style={styles.rebuildNote}>{line ?? ''}</Text>
            <Pressable onPress={() => void draw('refine')} disabled={!canDraw} accessibilityRole="button" style={styles.quietBtn}>
              <Text style={[styles.link, styles.linkBig, !canDraw && styles.offText]}>Пересобрать</Text>
            </Pressable>
          </View>
        ) : null}
        <Pressable onPress={() => void reset()} accessibilityRole="button" style={styles.resetBtn}>
          <Text style={styles.resetText}>Сбросить мудборд</Text>
        </Pressable>
      </ScrollView>

      {/* M11а «Что не так?» */}
      <BottomSheetModal
        ref={mehSheet}
        enableDynamicSizing
        backdropComponent={backdrop}
        backgroundStyle={styles.sheetBg}
        handleIndicatorStyle={styles.sheetHandle}
      >
        <BottomSheetView style={[styles.sheet, { paddingBottom: insets.bottom + 16 }]}>
          <Text style={styles.sheetTitle}>Что не так?</Text>
          <View style={styles.chips}>
            {MEH_CHIPS.filter((m) => !m.faceOnly || c?.face).map((m) => {
              const sel = meh.includes(m.key);
              return (
                <Pressable
                  key={m.key}
                  onPress={() => {
                    haptics.tick();
                    setMeh((prev) => (sel ? prev.filter((k) => k !== m.key) : [...prev, m.key]));
                  }}
                  accessibilityRole="button"
                  accessibilityState={{ selected: sel }}
                  style={[styles.chip, sel && styles.chipOn]}
                >
                  <Text style={[styles.chipText, sel && styles.chipOnText]}>{m.label}</Text>
                </Pressable>
              );
            })}
          </View>
          {on && image ? (
            <Pressable
              onPress={() => void sendMeh(true)}
              disabled={!canDraw}
              accessibilityRole="button"
              style={[styles.cta, !canDraw && styles.shareOff]}
            >
              <Text style={styles.ctaText}>Пересобрать с учётом</Text>
            </Pressable>
          ) : null}
          <View style={styles.sheetRow}>
            <Text style={styles.rebuildNote}>{on && image ? (line ?? '') : ''}</Text>
            <Pressable onPress={() => void sendMeh(false)} accessibilityRole="button" style={styles.quietBtn}>
              <Text style={[styles.link, styles.linkBig]}>Только отметить</Text>
            </Pressable>
          </View>
          {/* Жалоба обязана быть в приложении (Google Play, AI-Generated Content; гейт legal 22.10):
              со страницы она ушла сюда, к остальному «не то». */}
          {image ? (
            <Pressable
              onPress={() => {
                mehSheet.current?.dismiss();
                openReport();
              }}
              accessibilityRole="button"
              style={styles.reportLink}
            >
              <Text style={styles.quietMuted}>Пожаловаться на коллаж</Text>
            </Pressable>
          ) : null}
        </BottomSheetView>
      </BottomSheetModal>

      {/* Жалоба на коллаж (9.4): обязательна для Google Play. */}
      <BottomSheetModal
        ref={reportSheet}
        enableDynamicSizing
        backdropComponent={backdrop}
        backgroundStyle={styles.sheetBg}
        handleIndicatorStyle={styles.sheetHandle}
        keyboardBehavior="interactive"
      >
        <BottomSheetView style={[styles.sheet, { paddingBottom: insets.bottom + 16 }]}>
          {reportSent ? (
            <>
              <Text style={styles.sheetTitle}>Спасибо, разберём</Text>
              <Text style={styles.sheetBody}>Такие жалобы помогают рисовать точнее.</Text>
              <Pressable onPress={() => reportSheet.current?.dismiss()} accessibilityRole="button" style={styles.ctaLine}>
                <Text style={styles.againText}>Готово</Text>
              </Pressable>
            </>
          ) : (
            <>
              <Text style={styles.sheetTitle}>Что не так с коллажем?</Text>
              <Text style={styles.sheetBody}>Отправлю нам коллаж и причину, чтобы разобраться.</Text>
              <View accessibilityRole="radiogroup" accessibilityLabel="Причина">
                {REPORT_REASONS.map((r, i) => {
                  const sel = report === r.key;
                  return (
                    <Pressable
                      key={r.key}
                      onPress={() => {
                        haptics.tick();
                        setReport(r.key);
                      }}
                      accessibilityRole="radio"
                      accessibilityState={{ checked: sel }}
                      style={[styles.radio, i > 0 && styles.radioLine]}
                    >
                      <View style={[styles.radioDot, sel && styles.radioDotOn]} />
                      <Text style={styles.radioText}>{r.label}</Text>
                    </Pressable>
                  );
                })}
              </View>
              {report === 'other' ? (
                <>
                  <BottomSheetTextInput
                    value={reportText}
                    onChangeText={setReportText}
                    maxLength={300}
                    multiline
                    autoFocus
                    placeholder="Что именно не так"
                    placeholderTextColor={MOOD.muted}
                    style={styles.area}
                  />
                  <Text style={styles.counter}>{reportText.length} / 300</Text>
                </>
              ) : null}
              <Pressable
                onPress={() => void sendReport()}
                disabled={!report || (report === 'other' && !reportText.trim())}
                accessibilityRole="button"
                style={[styles.cta, styles.ctaReport, (!report || (report === 'other' && !reportText.trim())) && styles.shareOff]}
              >
                <Text style={styles.ctaText}>Отправить</Text>
              </Pressable>
            </>
          )}
        </BottomSheetView>
      </BottomSheetModal>

      {/* M11б «Вместо …» */}
      <BottomSheetModal
        ref={wordSheet}
        enableDynamicSizing
        backdropComponent={backdrop}
        backgroundStyle={styles.sheetBg}
        handleIndicatorStyle={styles.sheetHandle}
        keyboardBehavior="interactive"
      >
        <BottomSheetView style={[styles.sheet, { paddingBottom: insets.bottom + 16 }]}>
          <Text style={styles.sheetTitle}>Вместо «{current}»</Text>
          <Text style={styles.sheetBody}>Слова из твоих досок. Или своё.</Text>
          <View style={styles.chips}>
            <View style={[styles.chip, styles.chipOn]}>
              <Text style={[styles.chipText, styles.chipOnText]}>{current}</Text>
            </View>
            {alts.map((w) => (
              <Pressable key={w} onPress={() => void replaceWord(w, false)} accessibilityRole="button" style={styles.chip}>
                <Text style={styles.chipText}>{w}</Text>
              </Pressable>
            ))}
            <Pressable onPress={() => setOwnOpen(true)} accessibilityRole="button" style={styles.chip}>
              <Text style={styles.chipText}>Своё слово…</Text>
            </Pressable>
          </View>
          {ownOpen ? (
            <BottomSheetTextInput
              value={own}
              onChangeText={setOwn}
              maxLength={24}
              autoFocus
              placeholder="Одно-два слова"
              placeholderTextColor={MOOD.muted}
              style={styles.input}
              returnKeyType="done"
              onSubmitEditing={() => own.trim() && void replaceWord(own.trim(), true)}
            />
          ) : null}
          <Pressable
            onPress={() => (ownOpen && own.trim() ? void replaceWord(own.trim(), true) : wordSheet.current?.dismiss())}
            accessibilityRole="button"
            style={styles.cta}
          >
            <Text style={styles.ctaText}>Готово</Text>
          </Pressable>
        </BottomSheetView>
      </BottomSheetModal>
    </Screen>
  );
}

function RefineRow({ title, sub, onPress, last = false }: { title: string; sub: string; onPress: () => void; last?: boolean }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" style={[styles.refineRow, !last && styles.refineLine]}>
      <View style={styles.flex}>
        <Text style={styles.refineRowTitle}>{title}</Text>
        <Text style={styles.refineRowSub}>{sub}</Text>
      </View>
      <Ionicons name="chevron-forward" size={18} color={MOOD.muted} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: MOOD.paper, paddingHorizontal: 24 },
  center: { alignItems: 'center', justifyContent: 'center' },
  flex: { flex: 1 },
  paper: { ...StyleSheet.absoluteFill, backgroundColor: MOOD.paper },
  scroll: { paddingHorizontal: 24 },
  full: { width: '100%', height: '100%' },
  stale: {
    marginTop: 4,
    minHeight: 48,
    paddingLeft: 14,
    paddingRight: 6,
    borderRadius: 14,
    backgroundColor: MOOD.surface,
    borderWidth: 1,
    borderColor: MOOD.line,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  staleText: { flex: 1, fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: MOOD.ink },
  staleBtn: { minHeight: 44, paddingHorizontal: 8, justifyContent: 'center' },
  collage: { marginTop: 12, aspectRatio: 2 / 3, borderRadius: 20, overflow: 'hidden', backgroundColor: '#ece0e5' },
  tiles: { flex: 1, flexDirection: 'row', gap: 8, padding: 8, backgroundColor: '#f4f1ec' },
  tileBig: { flex: 1.1, borderRadius: 10 },
  tileCol: { flex: 1, gap: 8 },
  tileSmall: { flex: 1, borderRadius: 10 },
  reacts: { position: 'absolute', right: 10, top: 10, gap: 8 },
  react: {
    width: 38,
    height: 38,
    borderRadius: 19,
    backgroundColor: MOOD.surface,
    alignItems: 'center',
    justifyContent: 'center',
    shadowColor: '#2c2a26',
    shadowOpacity: 0.22,
    shadowRadius: 6,
    shadowOffset: { width: 0, height: 3 },
    elevation: 3,
  },
  busy: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(243,238,231,0.6)', alignItems: 'center', justifyContent: 'center' },
  ai: { marginTop: 8, marginHorizontal: 2, fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: MOOD.muted },
  words: { marginTop: 12, fontFamily: font.bold, fontSize: 22, lineHeight: 26, color: MOOD.ink },
  share: {
    marginTop: 16,
    height: 56,
    borderRadius: 13,
    backgroundColor: MOOD.dark,
    flexDirection: 'row',
    gap: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  shareOff: { opacity: 0.45 },
  shareText: { fontFamily: font.semibold, fontSize: 16, color: '#ffffff' },
  again: {
    marginTop: 10,
    height: 48,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: MOOD.line,
    flexDirection: 'row',
    gap: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  againOff: { borderColor: '#ece0e5' },
  againText: { fontFamily: font.semibold, fontSize: 16, color: MOOD.ink },
  againNote: { fontFamily: font.medium, fontSize: 13, color: MOOD.muted },
  offText: { color: MOOD.dim },
  next: { marginTop: 6, textAlign: 'center', fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: MOOD.muted },
  segment: {
    marginTop: 10,
    height: 44,
    padding: 3,
    borderRadius: 13,
    backgroundColor: '#ece0e5',
    flexDirection: 'row',
    gap: 2,
  },
  segBtn: { flex: 1, borderRadius: 10, alignItems: 'center', justifyContent: 'center' },
  segOn: {
    backgroundColor: MOOD.surface,
    shadowColor: '#2c2a26',
    shadowOpacity: 0.14,
    shadowRadius: 2,
    shadowOffset: { width: 0, height: 1 },
    elevation: 1,
  },
  segText: { fontFamily: font.medium, fontSize: 14, color: MOOD.muted },
  segTextOn: { fontFamily: font.semibold, color: MOOD.ink },
  quiet: { marginTop: 4, flexDirection: 'row', justifyContent: 'space-between' },
  quietBtn: { minHeight: 44, justifyContent: 'center' },
  link: { fontFamily: font.semibold, fontSize: 14, color: MOOD.rose },
  // Холст: «Пересобрать» у остатка и «Только отметить» в шторке — 15, «Вернуть прежний» — 14.
  linkBig: { fontSize: 15 },
  quietMuted: { fontFamily: font.semibold, fontSize: 14, color: MOOD.muted },
  reportLink: { alignSelf: 'center', minHeight: 44, justifyContent: 'center' },
  rule: { marginTop: 22, height: 1, backgroundColor: MOOD.line },
  shopHead: { marginTop: 12, minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  shopTitle: { flex: 1, fontFamily: font.semibold, fontSize: 14, lineHeight: 18, color: MOOD.muted },
  shopTiles: { marginTop: 2, flexDirection: 'row', gap: 10 },
  // Низ M11 плотнее волны 3 на 40 px (холст v97): плитки 88×88, строки «Уточнить» 52.
  tile: {
    width: 88,
    height: 88,
    borderRadius: 14,
    backgroundColor: MOOD.surface,
    borderWidth: 1,
    borderColor: MOOD.line,
    padding: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  refineTitle: { marginTop: 24, fontFamily: font.bold, fontSize: 18, lineHeight: 23, color: MOOD.ink },
  refineBody: { marginTop: 4, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: MOOD.muted },
  refine: { marginTop: 10, borderRadius: 16, backgroundColor: MOOD.surface, borderWidth: 1, borderColor: MOOD.line, overflow: 'hidden' },
  refineRow: { minHeight: 52, paddingHorizontal: 14, flexDirection: 'row', alignItems: 'center', gap: 10 },
  refineLine: { borderBottomWidth: 1, borderBottomColor: MOOD.line },
  refineRowTitle: { fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: MOOD.ink },
  refineRowSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 17, color: MOOD.muted },
  rebuildRow: { marginTop: 6, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  rebuildNote: { flex: 1, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: MOOD.muted },
  resetBtn: { marginTop: 8, minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  resetText: { fontFamily: font.regular, fontSize: 13, color: MOOD.muted },
  sheetBg: { backgroundColor: MOOD.surface },
  sheet: { paddingHorizontal: 24, paddingTop: 6 },
  sheetTitle: { fontFamily: font.bold, fontSize: 20, lineHeight: 26, color: MOOD.ink },
  sheetBody: { marginTop: 6, marginBottom: 6, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: MOOD.muted },
  sheetRow: { marginTop: 4, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  chips: { marginTop: 14, flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: { minHeight: 40, paddingHorizontal: 14, borderRadius: 13, borderWidth: 1, borderColor: MOOD.line, backgroundColor: MOOD.surface, justifyContent: 'center' },
  chipOn: { backgroundColor: MOOD.dark, borderColor: MOOD.dark },
  chipText: { fontFamily: font.semibold, fontSize: 14, color: MOOD.ink },
  chipOnText: { color: MOOD.surface },
  // Холст `MoodWordsSheet`, `MoodMeh`: ручка тёплая `#d8c9cf`, а не системная серая.
  sheetHandle: { width: 36, height: 4, borderRadius: 2, backgroundColor: '#d8c9cf' },
  radio: { minHeight: 52, flexDirection: 'row', alignItems: 'center', gap: 12 },
  radioLine: { borderTopWidth: 1, borderTopColor: MOOD.line },
  radioDot: { width: 22, height: 22, borderRadius: 11, borderWidth: 1.5, borderColor: '#b9aab1' },
  radioDotOn: { borderWidth: 7, borderColor: MOOD.ink, backgroundColor: MOOD.surface },
  radioText: { flex: 1, fontFamily: font.regular, fontSize: 16, lineHeight: 21, color: MOOD.ink },
  area: {
    marginTop: 4,
    minHeight: 84,
    paddingHorizontal: 14,
    paddingTop: 10,
    paddingBottom: 10,
    borderRadius: 14,
    borderWidth: 1.5,
    borderColor: MOOD.ink,
    backgroundColor: '#f4ebef',
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: MOOD.ink,
    textAlignVertical: 'top',
  },
  counter: { alignSelf: 'flex-end', marginTop: 4, fontFamily: font.regular, fontSize: 12, color: MOOD.muted },
  input: {
    marginTop: 12,
    height: 48,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: MOOD.line,
    paddingHorizontal: 14,
    fontFamily: font.regular,
    fontSize: 16,
    color: MOOD.ink,
    backgroundColor: '#ffffff',
  },
  cta: { marginTop: 16, height: 56, borderRadius: 13, backgroundColor: MOOD.dark, alignItems: 'center', justifyContent: 'center' },
  ctaReport: { marginTop: 12 },
  ctaText: { fontFamily: font.semibold, fontSize: 16, color: '#ffffff' },
  ctaLine: {
    marginTop: 18,
    height: 48,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: MOOD.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pressed: { opacity: 0.85 },
});
