import { Ionicons } from '@expo/vector-icons';
import type { RouteProp } from '@react-navigation/native';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import Animated, { Easing, FadeIn, ReduceMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import {
  createLook,
  deleteLook,
  getLook,
  getWardrobe,
  removeLookItem,
  renameLook,
  setLookItem,
} from '../../api/wardrobe';
import type { AddWardrobeHandle } from '../../components/wardrobe/AddWardrobeSheet';
import { AddWardrobeSheet } from '../../components/wardrobe/AddWardrobeSheet';
import { LookStage } from '../../components/wardrobe/LookStage';
import type { LookTryOnHandle } from '../../components/wardrobe/LookTryOnSheet';
import { LookTryOnSheet } from '../../components/wardrobe/LookTryOnSheet';
import { SlotReel } from '../../components/wardrobe/SlotReel';
import { Button } from '../../components/ui/Button';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { Segmented } from '../../components/wardrobe/Segmented';
import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import { bucketOf, type WardrobeBucket } from '../../lib/wardrobe';
import type { RootStackParamList } from '../../navigation/types';
import { useToast } from '../../store/toast';
import { color, easeOut, font, radius, shadow, space } from '../../theme';
import type { Look, LookItem, LookSlot, WardrobeItem } from '../../types/wardrobe';

const EASING_FN = Easing.bezierFn(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);

type BodyMode = 'separate' | 'dress';

/** Локальная композиция — что стоит в слотах ДО сохранения. Сервер трогает только «Сохранить»
 * (owner 2026-07-23: автосейв выпилен, выбор = позиция рулетки). */
interface Composition {
  top: WardrobeItem | null;
  bottom: WardrobeItem | null;
  dress: WardrobeItem | null;
  footwear: WardrobeItem | null;
  accessories: WardrobeItem[];
}

const EMPTY_COMP: Composition = {
  top: null,
  bottom: null,
  dress: null,
  footwear: null,
  accessories: [],
};

function compFromLook(items: LookItem[]): Composition {
  const one = (s: LookSlot) => items.find((li) => li.slot === s)?.item ?? null;
  return {
    top: one('TOP') ?? one('OUTERWEAR'),
    bottom: one('BOTTOM'),
    dress: one('DRESS'),
    footwear: one('FOOTWEAR'),
    accessories: items
      .filter((li) => li.slot === 'ACCESSORY' || li.slot === 'BAG')
      .map((li) => li.item),
  };
}

/** Effective slot map for save/stage: the hidden side of the mode toggle counts as empty. */
function effectiveSlots(c: Composition, mode: BodyMode): Map<number, { slot: LookSlot; item: WardrobeItem }> {
  const m = new Map<number, { slot: LookSlot; item: WardrobeItem }>();
  if (mode === 'dress') {
    if (c.dress) m.set(c.dress.id, { slot: 'DRESS', item: c.dress });
  } else {
    if (c.top) m.set(c.top.id, { slot: 'TOP', item: c.top });
    if (c.bottom) m.set(c.bottom.id, { slot: 'BOTTOM', item: c.bottom });
  }
  if (c.footwear) m.set(c.footwear.id, { slot: 'FOOTWEAR', item: c.footwear });
  for (const a of c.accessories) if (!m.has(a.id)) m.set(a.id, { slot: 'ACCESSORY', item: a });
  return m;
}

export function LookComposerScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const { lookId: routeLookId } = useRoute<RouteProp<RootStackParamList, 'LookComposer'>>().params;
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);

  const lookIdRef = useRef<number | null>(routeLookId ?? null);
  const createPromise = useRef<Promise<Look> | null>(null);

  const [comp, setComp] = useState<Composition | null>(routeLookId == null ? EMPTY_COMP : null);
  // Server truth for diffing on save (id → slot) + last saved title. State (не ref) — dirty-флаг
  // читает его в рендере.
  const [serverState, setServerState] = useState<{ slots: Map<number, LookSlot>; title: string }>({
    slots: new Map(),
    title: '',
  });
  const [wardrobe, setWardrobe] = useState<WardrobeItem[] | null>(null);
  // §4.1: персистентный результат прошлой примерки из LookRead — шторка откроется сразу с ним,
  // когда её сессионный кэш пуст (например, после рестарта приложения).
  const [serverTryOn, setServerTryOn] = useState<{
    url: string;
    failedSlot: LookSlot | null;
  } | null>(null);
  const [title, setTitle] = useState('');
  const [mode, setMode] = useState<BodyMode>('separate');
  const [saving, setSaving] = useState(false);
  const [stampVisible, setStampVisible] = useState(false);
  const stampShown = useRef(false);
  const addRef = useRef<AddWardrobeHandle>(null);

  // Единая загрузка с ретраем: любой фейл → честный error-стейт с «Повторить» (critique P1) —
  // ни фальшивого «пустого гардероба», ни вечного скелетона.
  const [loadError, setLoadError] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    const pLook = routeLookId != null ? getLook(routeLookId) : Promise.resolve(null);
    void Promise.all([getWardrobe(), pLook])
      .then(([w, l]) => {
        if (!alive) return;
        setWardrobe(w);
        if (l != null) {
          setServerState({
            slots: new Map(l.items.map((li) => [li.item.id, li.slot])),
            title: l.title ?? '',
          });
          if (l.tryon_result_url != null)
            setServerTryOn({ url: l.tryon_result_url, failedSlot: l.tryon_failed_slot });
          setComp(compFromLook(l.items));
          setTitle(l.title ?? '');
          if (l.items.some((li) => li.slot === 'DRESS')) setMode('dress');
          if (l.items.some((li) => ['DRESS', 'TOP', 'BOTTOM'].includes(li.slot)))
            stampShown.current = true;
        }
      })
      .catch(() => {
        if (alive) setLoadError(true);
      });
    return () => {
      alive = false;
    };
  }, [routeLookId, loadAttempt]);

  const itemsByBucket = useMemo(() => {
    const map: Record<WardrobeBucket, WardrobeItem[]> = {
      TOPS: [],
      BOTTOMS: [],
      DRESSES: [],
      FOOTWEAR: [],
      OTHER: [],
    };
    for (const it of wardrobe ?? []) map[bucketOf(it)].push(it);
    return map;
  }, [wardrobe]);

  // Stage renders the LIVE local composition — spins with the reels.
  const stageItems: LookItem[] = useMemo(() => {
    if (comp == null) return [];
    return [...effectiveSlots(comp, mode).values()].map(({ slot, item }) => ({ slot, item }));
  }, [comp, mode]);

  const wearable =
    comp != null &&
    (mode === 'dress' ? comp.dress != null : comp.top != null && comp.bottom != null);
  useEffect(() => {
    if (wearable && !stampShown.current) {
      stampShown.current = true;
      setStampVisible(true);
      haptics.arrive();
    }
  }, [wearable]);

  const dirty = useMemo(() => {
    if (comp == null) return false;
    const desired = effectiveSlots(comp, mode);
    if (desired.size !== serverState.slots.size) return true;
    for (const [id, { slot }] of desired) {
      const cur = serverState.slots.get(id);
      // OUTERWEAR в слоте «Верх» не считаем расхождением — суперсет-модель альфы.
      if (cur == null || (cur !== slot && !(slot === 'TOP' && cur === 'OUTERWEAR') &&
        !(slot === 'ACCESSORY' && cur === 'BAG'))) return true;
    }
    return title.trim() !== serverState.title;
  }, [comp, mode, title, serverState]);

  const ensureLookId = useCallback(async (): Promise<number> => {
    if (lookIdRef.current != null) return lookIdRef.current;
    if (createPromise.current == null) createPromise.current = createLook(title.trim() || null);
    try {
      const l = await createPromise.current;
      lookIdRef.current = l.id;
      setServerState((p) => ({ ...p, title: l.title ?? '' }));
      return l.id;
    } catch (e) {
      createPromise.current = null;
      throw e;
    }
  }, [title]);

  /** The explicit save: diff local composition vs server, removes first (frees DRESS⟂TOP/BOTTOM),
   * then sets, then the title. Partial failure keeps the reconciled server state so retry only
   * re-applies the rest. `stay` — тихий сейв без ухода с экрана (путь «Примерить»: бэк строит
   * план по СЕРВЕРНОМУ луку, поэтому перед примеркой несохранённое обязано доехать). */
  const save = useCallback(async (opts?: { stay?: boolean }): Promise<boolean> => {
    if (comp == null || saving) return false;
    setSaving(true);
    // Локальные копии на время батча: каждый ответ сервера реконсилирует их, а в state они
    // уезжают одним куском в конце (и при частичном фейле — чтобы retry доприменял остаток).
    let slots = new Map(serverState.slots);
    let sTitle = serverState.title;
    try {
      const id = await ensureLookId();
      const desired = effectiveSlots(comp, mode);
      // removes: на сервере есть, в композиции нет
      for (const itemId of [...slots.keys()]) {
        if (!desired.has(itemId)) {
          const updated = await removeLookItem(id, itemId);
          slots = new Map(updated.items.map((li) => [li.item.id, li.slot]));
        }
      }
      // sets: новое или сменившее слот (суперсет-эквивалентности пропускаем)
      for (const [itemId, { slot }] of desired) {
        const cur = slots.get(itemId);
        const equivalent =
          cur === slot ||
          (slot === 'TOP' && cur === 'OUTERWEAR') ||
          (slot === 'ACCESSORY' && cur === 'BAG');
        if (!equivalent) {
          const updated = await setLookItem(id, itemId, slot);
          slots = new Map(updated.items.map((li) => [li.item.id, li.slot]));
        }
      }
      const t = title.trim();
      if (t !== sTitle) {
        await renameLook(id, t || null);
        sTitle = t;
      }
      setServerState({ slots, title: sTitle });
      haptics.commit();
      showToast('Образ сохранён');
      if (!opts?.stay) {
        allowLeave.current = true; // сейв разрешает выход мимо beforeRemove-гарда
        nav.goBack();
      }
      return true;
    } catch (e) {
      setServerState({ slots, title: sTitle }); // частичный прогресс — не терять
      haptics.oops();
      showToast(e instanceof ApiClientError ? e.message : 'Не получилось сохранить. Попробуй ещё раз.');
      return false;
    } finally {
      setSaving(false);
    }
  }, [comp, saving, mode, title, serverState, ensureLookId, showToast, nav]);

  // Зеркала для listener'ов/колбэков (мутация — строго ДО хуков, которые их читают:
  // react-hooks/immutability). dirty читают beforeRemove-гард и openTryOn.
  const dirtyRef = useRef(false);
  useEffect(() => {
    dirtyRef.current = dirty;
  }, [dirty]);

  // §4.1: надеваемые слоты текущей композиции в порядке цепочки (низ → верх/платье → обувь).
  // Это и превью шагов в шторке примерки, и условие показа пилюли «Примерить» (план непуст).
  const previewSlots = useMemo<LookSlot[]>(() => {
    if (comp == null) return [];
    const s: LookSlot[] = [];
    if (mode === 'dress') {
      if (comp.dress) s.push('DRESS');
    } else {
      if (comp.bottom) s.push('BOTTOM');
      if (comp.top) s.push('TOP');
    }
    if (s.length > 0 && comp.footwear) s.push('FOOTWEAR'); // обувь без одежды — нечего надевать
    return s;
  }, [comp, mode]);

  const tryOnRef = useRef<LookTryOnHandle>(null);
  const openTryOn = useCallback(async () => {
    track('client:tap', { target: 'look_tryon_open' });
    if (dirtyRef.current || lookIdRef.current == null) {
      // Тихий сейв перед примеркой — бэк строит план по серверному луку, не по локальным рулеткам.
      const ok = await save({ stay: true });
      if (!ok) return; // сейв уже показал тост с ошибкой
    }
    const id = lookIdRef.current;
    if (id != null) tryOnRef.current?.open(id, previewSlots, serverTryOn);
  }, [save, previewSlots, serverTryOn]);

  // Гард выхода живёт в beforeRemove (critique P1): ловит И хедер-кнопку, И iOS edge-свайп, И
  // Android hardware back — раньше жест молча уносил несохранённый образ мимо Alert'а.
  const serverRef = useRef(serverState);
  useEffect(() => {
    serverRef.current = serverState;
  }, [serverState]);
  const allowLeave = useRef(false);

  const cleanupCorpse = useCallback(() => {
    // Сохранённый лук, опустевший и безымянный — удаляем на любом пути выхода.
    const id = lookIdRef.current;
    if (id != null && serverRef.current.slots.size === 0 && serverRef.current.title === '') {
      void deleteLook(id).catch(() => undefined);
    }
  }, []);

  useEffect(() => {
    return nav.addListener('beforeRemove', (e) => {
      if (allowLeave.current) return; // сейв/удаление уже разрешили выход
      if (tryOnRef.current?.isBusy()) {
        // Уход размонтирует шторку примерки — результат цепочки придёт в никуда, а бесплатная
        // попытка при полном успехе всё равно спишется. Предупреждаем честно.
        e.preventDefault();
        const busyAction = e.data.action;
        Alert.alert('Примерка ещё идёт', 'Если уйти, результат пропадёт — а попытка может потратиться.', [
          { text: 'Остаться', style: 'cancel' },
          {
            text: 'Уйти',
            style: 'destructive',
            onPress: () => {
              cleanupCorpse();
              allowLeave.current = true;
              nav.dispatch(busyAction);
            },
          },
        ]);
        return;
      }
      if (!dirtyRef.current) {
        cleanupCorpse();
        return; // чисто — выпускаем
      }
      e.preventDefault();
      const action = e.data.action;
      Alert.alert('Сохранить образ?', 'Есть несохранённые изменения.', [
        {
          text: 'Не сохранять',
          style: 'destructive',
          onPress: () => {
            cleanupCorpse();
            allowLeave.current = true;
            nav.dispatch(action);
          },
        },
        { text: 'Сохранить', onPress: () => void save() },
        { text: 'Отмена', style: 'cancel' },
      ]);
    });
  }, [nav, save, cleanupCorpse]);

  const confirmDelete = useCallback(() => {
    if (lookIdRef.current == null) {
      // Явный отказ от драфта — без вопросов про сохранение. Мутация ref'а в отложенном колбэке:
      // прямую в теле useCallback запрещает react-compiler (react-hooks/refs).
      requestAnimationFrame(() => {
        allowLeave.current = true;
        nav.goBack();
      });
      return;
    }
    const id = lookIdRef.current;
    Alert.alert('Удалить образ?', 'Вещи в гардеробе останутся.', [
      { text: 'Отмена', style: 'cancel' },
      {
        text: 'Удалить',
        style: 'destructive',
        onPress: () => {
          deleteLook(id)
            .then(() => {
              allowLeave.current = true;
              nav.goBack();
            })
            .catch(() => showToast('Не получилось удалить.'));
        },
      },
    ]);
  }, [nav, showToast]);

  const onAddedFromSheet = useCallback((wi: WardrobeItem) => {
    setWardrobe((prev) => [wi, ...(prev ?? []).filter((i) => i.id !== wi.id)]);
  }, []);
  const openAdd = useCallback(() => addRef.current?.open(), []);

  const toggleAccessory = useCallback((it: WardrobeItem) => {
    haptics.tick();
    setComp((prev) => {
      if (prev == null) return prev;
      const has = prev.accessories.some((a) => a.id === it.id);
      return {
        ...prev,
        accessories: has
          ? prev.accessories.filter((a) => a.id !== it.id)
          : [...prev.accessories, it],
      };
    });
  }, []);

  const noGarments = wardrobe != null && wardrobe.length === 0;
  const loading = comp == null || wardrobe == null;

  return (
    <Screen
      title="Образ"
      onBack={() => nav.goBack()} // beforeRemove-гард перехватит, если есть несохранённое
      headerRight={
        <Pressable
          onPress={confirmDelete}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel="Удалить образ"
        >
          <Ionicons name="ellipsis-horizontal" size={22} color={color.ink} />
        </Pressable>
      }
    >
      {loadError ? (
        <View style={styles.errorWrap}>
          <Text style={styles.errorTitle}>Не получилось открыть образ</Text>
          <Text style={styles.errorBody}>Проверь связь и попробуй ещё раз.</Text>
          <View style={styles.errorAction}>
            <Button
              label="Повторить"
              onPress={() => {
                setLoadError(false); // сброс тут, не в эффекте (react-hooks/set-state-in-effect)
                setLoadAttempt((a) => a + 1);
              }}
            />
          </View>
        </View>
      ) : loading ? (
        <View style={styles.loading}>
          <Skeleton height={300} rounded={radius.block} />
          <Skeleton height={128} rounded={radius.md} />
          <Skeleton height={128} rounded={radius.md} />
        </View>
      ) : (
        <>
          <ScrollView
            contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 120 }]}
            showsVerticalScrollIndicator={false}
            keyboardShouldPersistTaps="handled"
          >
            <View style={styles.stageWrap}>
              <LookStage items={stageItems} stampVisible={stampVisible} />
            </View>

            <TextInput
              style={styles.titleInput}
              value={title}
              onChangeText={setTitle}
              placeholder="Назови образ"
              placeholderTextColor={color.muted}
              maxLength={120}
              returnKeyType="done"
              accessibilityLabel="Название образа"
            />

            {noGarments ? (
              <View style={styles.emptyWrap}>
                <Text style={styles.emptyText}>
                  В гардеробе пока пусто. Добавь вещи — и собери из них образ.
                </Text>
              </View>
            ) : (
              <>
                <View style={styles.modeRow}>
                  <Segmented<BodyMode>
                    options={[
                      { value: 'separate', label: 'Раздельно' },
                      { value: 'dress', label: 'Платье' },
                    ]}
                    value={mode}
                    onChange={(m) => {
                      if (m !== mode) haptics.tick();
                      setMode(m);
                    }}
                  />
                </View>

                <Animated.View
                  key={mode}
                  style={styles.reels}
                  entering={FadeIn.duration(320).easing(EASING_FN).reduceMotion(ReduceMotion.System)}
                >
                  {mode === 'separate' ? (
                    <>
                      <SlotReel
                        label="Верх"
                        items={itemsByBucket.TOPS}
                        selectedId={comp.top?.id ?? null}
                        emptyAction={{ label: '+ Добавить', onPress: openAdd }}
                        onSelect={(it) => setComp((p) => (p ? { ...p, top: it } : p))}
                      />
                      <SlotReel
                        label="Низ"
                        items={itemsByBucket.BOTTOMS}
                        selectedId={comp.bottom?.id ?? null}
                        emptyAction={{ label: '+ Добавить', onPress: openAdd }}
                        onSelect={(it) => setComp((p) => (p ? { ...p, bottom: it } : p))}
                      />
                    </>
                  ) : (
                    <SlotReel
                      label="Платье"
                      items={itemsByBucket.DRESSES}
                      selectedId={comp.dress?.id ?? null}
                      emptyAction={{ label: '+ Добавить', onPress: openAdd }}
                      onSelect={(it) => setComp((p) => (p ? { ...p, dress: it } : p))}
                    />
                  )}
                </Animated.View>

                <SlotReel
                  label="Обувь"
                  items={itemsByBucket.FOOTWEAR}
                  selectedId={comp.footwear?.id ?? null}
                  emptyAction={{ label: '+ Добавить', onPress: openAdd }}
                  onSelect={(it) => setComp((p) => (p ? { ...p, footwear: it } : p))}
                />

                <View style={styles.accBlock}>
                  <Text style={styles.accLabel}>
                    Аксессуары{comp.accessories.length ? ` · ${comp.accessories.length}` : ''}
                  </Text>
                  {itemsByBucket.OTHER.length === 0 ? (
                    <Text style={styles.accHint}>Нет вещей в этой категории</Text>
                  ) : (
                    <ScrollView
                      horizontal
                      showsHorizontalScrollIndicator={false}
                      contentContainerStyle={styles.accRow}
                    >
                      {itemsByBucket.OTHER.map((it, i) => {
                        const on = comp.accessories.some((a) => a.id === it.id);
                        return (
                          <Pressable
                            key={it.id}
                            onPress={() => toggleAccessory(it)}
                            style={[
                              styles.accChip,
                              on ? styles.accChipOn : null,
                              { transform: [{ rotate: `${on ? -2 : i % 2 ? 1 : -1}deg` }] },
                            ]}
                            accessibilityRole="button"
                            accessibilityState={{ selected: on }}
                            accessibilityLabel={it.title ?? 'Аксессуар'}
                          >
                            <Img
                              uri={it.photo}
                              style={styles.accImg}
                              contentFit={it.has_cutout ? 'contain' : 'cover'}
                              recyclingKey={`acc-${it.id}`}
                            />
                          </Pressable>
                        );
                      })}
                    </ScrollView>
                  )}
                </View>
              </>
            )}
          </ScrollView>

          {/* Явное сохранение (owner): графит-пилюля; активна только при несохранённых изменениях.
              Рядом — «Примерить» (§4.1): светлая вторичная, видна когда в композиции есть что надеть. */}
          <View
            style={[styles.saveWrap, { paddingBottom: Math.max(insets.bottom, space.md) }]}
            pointerEvents="box-none"
          >
            <View style={styles.pillRow} pointerEvents="box-none">
              {previewSlots.length > 0 ? (
                <Pressable
                  onPress={() => void openTryOn()}
                  disabled={saving}
                  style={({ pressed }) => [
                    styles.tryPill,
                    pressed ? styles.tryPillPressed : null,
                    saving ? styles.savePillDisabled : null,
                  ]}
                  accessibilityRole="button"
                  accessibilityLabel="Примерить образ на себе"
                >
                  <Ionicons name="sparkles" size={15} color={color.accentDeep} />
                  <Text style={styles.tryPillText}>Примерить</Text>
                </Pressable>
              ) : null}
              <Pressable
                onPress={() => void save()}
                disabled={!dirty || saving}
                style={({ pressed }) => [
                  styles.savePill,
                  pressed && dirty ? styles.savePillPressed : null,
                  !dirty || saving ? styles.savePillDisabled : null,
                ]}
                accessibilityRole="button"
                accessibilityLabel="Сохранить образ"
              >
                <Text style={styles.savePillText}>{saving ? 'Сохраняю…' : 'Сохранить образ'}</Text>
              </Pressable>
            </View>
          </View>
        </>
      )}

      <AddWardrobeSheet ref={addRef} onAdded={onAddedFromSheet} />
      <LookTryOnSheet ref={tryOnRef} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  loading: { paddingHorizontal: space.gutter, paddingTop: 8, gap: 14 },
  errorWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: 10,
  },
  errorTitle: { fontFamily: font.semibold, fontSize: 17, color: color.ink, textAlign: 'center' },
  errorBody: { fontFamily: font.regular, fontSize: 14, color: color.muted, textAlign: 'center' },
  errorAction: { alignSelf: 'stretch', marginTop: 12 },
  content: { paddingTop: 4, gap: 16 },
  stageWrap: { paddingHorizontal: space.gutter },
  titleInput: {
    marginHorizontal: space.gutter,
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
    fontSize: 16,
    fontFamily: font.regular,
    color: color.ink,
  },
  modeRow: { paddingHorizontal: space.gutter },
  reels: { gap: 16 },
  accBlock: { gap: 8 },
  accLabel: {
    fontFamily: font.semibold,
    fontSize: 15,
    color: color.ink,
    paddingHorizontal: space.gutter,
  },
  accHint: {
    fontFamily: font.regular,
    fontSize: 14,
    color: color.muted,
    paddingHorizontal: space.gutter,
  },
  accRow: { paddingHorizontal: space.gutter, gap: 10 },
  accChip: {
    width: 56,
    height: 56,
    borderRadius: radius.md,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
    borderWidth: 1.5,
    borderColor: 'transparent',
  },
  accChipOn: { borderColor: color.accentDeep },
  accImg: { width: '100%', height: '100%' },
  emptyWrap: { paddingHorizontal: space.gutter, paddingVertical: 24 },
  emptyText: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
  },
  saveWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
  },
  pillRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  tryPill: {
    minHeight: 52,
    paddingHorizontal: 20,
    borderRadius: radius.pill,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    ...shadow.card,
  },
  tryPillPressed: { backgroundColor: color.surfaceSunk },
  tryPillText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  savePill: {
    minHeight: 52,
    paddingHorizontal: 32,
    borderRadius: radius.pill,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
    ...shadow.float,
  },
  savePillPressed: { backgroundColor: color.btnBgHover },
  savePillDisabled: { opacity: 0.4 },
  savePillText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
});
