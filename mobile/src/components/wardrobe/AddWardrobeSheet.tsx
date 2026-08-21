import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { ActivityIndicator, Image, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import type { PhotoFile } from '../../api/items';
import { detectVision } from '../../api/vision';
import { addOwnWardrobeItem, getWardrobeCategories } from '../../api/wardrobe';
import { pickItemPhotos } from '../../lib/pickItemPhotos';
import {
  BUCKET_LABEL,
  collapseToBucket,
  type WardrobePickerBucket,
} from '../../lib/wardrobe';
import { notifyDialog } from '../../store/dialog';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { WardrobeCustomCategory, WardrobeItem } from '../../types/wardrobe';
import { Button } from '../ui/Button';
import { WardrobeCategoryPicker } from './WardrobeCategoryPicker';

export interface AddWardrobeHandle {
  open: () => void;
}

/** Заглушка партии: локальное фото уже на руках — сетка показывает его сразу, не дожидаясь
 *  сервера (owner 2026-08-14: «сразу показывать гардероб со stub-карточками»). */
export interface BatchStub {
  key: string;
  uri: string;
}

interface Props {
  /** Called with each freshly-added garment so the grid can prepend it (batch-friendly). */
  onAdded: (item: WardrobeItem) => void;
  /** Батч §3.1: партия стартовала — сетка НЕМЕДЛЕННО показывает заглушки с локальными фото.
   * Одним обновлением: первая версия батча копила всё до конца, и на пустом шкафу человек
   * смотрел на empty-state с тостом «Добавляем: 8…» — «не прикольно» (owner). */
  onBatchStart: (stubs: BatchStub[]) => void;
  /** Вещь партии создана — её заглушка превращается в настоящую плитку НА СВОЁМ МЕСТЕ.
   * Позиции стабильны (заглушки расходуются с головы), сетка не перестраивается — рябь
   * первой версии шла именно от восьми prepend'ов подряд. */
  onBatchProgress: (key: string, item: WardrobeItem) => void;
  /** Вещь партии не создалась — заглушка тихо уходит, итог скажет тост. */
  onBatchFail: (key: string) => void;
  /** Партия завершена: экран переливает вещи из слотов в основной список одним обновлением.
   * До этого момента ключи ячеек НЕ меняются — грид не перестраивается между стадиями
   * «запрос к детекту» и «вырезка фона» (owner 2026-08-14: «начал грид перестраиваться»). */
  onBatchEnd: () => void;
  /** Optional «Из „Мои вещи"» switch: dismisses this sheet and hands over to the import flow.
   * Rendered only until a photo is picked (owner 2026-07-23: ONE entry button, both paths inside). */
  onImportPress?: () => void;
  /** D-94: полка создана из пикера этой шторки — экран дописывает её в свой фильтр-бар. */
  onCategoryCreated?: (cat: WardrobeCustomCategory) => void;
}

/** Потолок одного захода мультивыбора. Не лимит шкафа (его держит сервер), а размер партии:
 *  больше десяти вещей за проход — это уже очередь детект-вызовов на минуту с лишним. */
const BATCH_CAP = 10;

/** Коды, на которых партию надо ОБОРВАТЬ, а не доедать: следующие кадры упрутся в то же самое.
 *  Каждая лишняя итерация — это ещё и vision-вызов из дневной квоты детекта ради вещи, которую
 *  сервер всё равно не примет (security review 2026-08-19). Текст причины берём серверный: он
 *  знает фактические числа («уже 50 своих вещей») и формулировку, согласованную с бэком. */
const BATCH_STOP_CODES: ReadonlySet<string> = new Set([
  'wardrobe_full', // шкаф уже полон — место посреди партии не появится
  'account_banned', // D-22: временный бан закрывает ручку загрузки целиком (403)
  'wardrobe_upload_quota_exceeded', // дневной кап загрузок в гардероб исчерпан (429)
  // Аккаунт удалён (403). Клиент на этом коде и так разлогинивает глобально (api/client.ts), но
  // без остановки цикл успевал добить оставшиеся кадры в уже мёртвую сессию (ревью 2026-08-20).
  'account_deleted',
]);

/**
 * Quick-add an OWN garment (wardrobe.md §5): photo → 4-bucket tag → title, with «Добавить и ещё»
 * for the batch loop. D-67 auto-detect (flow='wardrobe') prefills the EMPTY untouched title and
 * pre-highlights a chip; the stored group_key keeps the fine 10-value when auto-detect is confident
 * (a dress keeps its identity) — a manual chip tap overrides down to the coarse bucket.
 *
 * §3.1 ядра (гейты 2026-08-14): пикер отдаёт до BATCH_CAP кадров. Один кадр — прежний одиночный
 * флоу с чипами и названием. Несколько — БАТЧ: грид-превью и одна кнопка «Добавить все», после
 * которой шторка закрывается, а вещи по одной приземляются на сетку гардероба со своей
 * PENDING-церемонией вырезки фона — никакого блокирующего экрана. Категорию и название каждой
 * пытается угадать детект; промах падает в «Другое», поправить можно чипом в карточке вещи.
 */
export const AddWardrobeSheet = forwardRef<AddWardrobeHandle, Props>(function AddWardrobeSheet(
  { onAdded, onBatchStart, onBatchProgress, onBatchFail, onBatchEnd, onImportPress, onCategoryCreated },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);

  const [photo, setPhoto] = useState<PhotoFile | null>(null);
  // Батч §3.1: два и больше кадров из одного захода пикера. Взаимоисключим с `photo`.
  const [batch, setBatch] = useState<PhotoFile[]>([]);
  const [title, setTitle] = useState('');
  const [detected, setDetected] = useState<string | null>(null); // fine D-67 group (10-value)
  // D-94: полка, которую предложил детект (Haiku сматчил по смыслу).
  const [detectedCustom, setDetectedCustom] = useState<number | null>(null);
  // Ручной выбор в пикере: бакет ИЛИ полка. null = верим детекту.
  const [override, setOverride] = useState<
    { bucket: WardrobePickerBucket } | { customId: number } | null
  >(null);
  const [detecting, setDetecting] = useState(false);
  const [busy, setBusy] = useState(false);
  // D-94: полки юзера — для пикера и подписи селекта; рефетч на каждое открытие шторки.
  const [customs, setCustoms] = useState<WardrobeCustomCategory[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  const titleTouched = useRef(false);
  const detectSeq = useRef(0);
  const detectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Эффективная категория: ручной выбор > полка от детекта > бакет от детекта. Бакет может быть
  // и sentinel-OTHER (промах детекта, напр. сумка без полки) — выбрать его руками нельзя, но
  // добавить вещь с ним можно, как раньше.
  const selCustomId =
    override != null
      ? 'customId' in override
        ? override.customId
        : null
      : detectedCustom;
  const selBucket =
    override != null
      ? 'bucket' in override
        ? override.bucket
        : null
      : detectedCustom != null
        ? null
        : collapseToBucket(detected);
  const selLabel =
    selCustomId != null
      ? (customs.find((c) => c.id === selCustomId)?.name ?? null)
      : selBucket != null
        ? BUCKET_LABEL[selBucket]
        : null;

  const reset = useCallback(() => {
    setPhoto(null);
    setBatch([]);
    setTitle('');
    setDetected(null);
    setDetectedCustom(null);
    setOverride(null);
    setDetecting(false);
    setBusy(false);
    setPickerOpen(false);
    titleTouched.current = false;
    detectSeq.current += 1;
    if (detectTimer.current) clearTimeout(detectTimer.current);
  }, []);

  useImperativeHandle(
    ref,
    () => ({
      open: () => {
        reset();
        sheet.current?.present();
        getWardrobeCategories()
          .then(setCustoms)
          .catch(() => undefined);
      },
    }),
    [reset],
  );

  const dismiss = useCallback(() => sheet.current?.dismiss(), []);

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );

  const runDetect = useCallback((p: PhotoFile) => {
    const seq = (detectSeq.current += 1);
    setDetecting(true);
    if (detectTimer.current) clearTimeout(detectTimer.current);
    detectTimer.current = setTimeout(() => {
      if (detectSeq.current === seq) setDetecting(false);
    }, 6000);
    detectVision(p, 'wardrobe')
      .then((res) => {
        if (detectSeq.current !== seq) return;
        if (res.group_key) setDetected(res.group_key);
        if (res.custom_category_id != null) setDetectedCustom(res.custom_category_id);
        const suggested = res.title;
        if (suggested) {
          setTitle((prev) => (!titleTouched.current && prev.trim() === '' ? suggested : prev));
        }
      })
      .catch(() => undefined) // best-effort: server fails-to-empty, user fills manually
      .finally(() => {
        if (detectSeq.current === seq) setDetecting(false);
      });
  }, []);

  const pick = useCallback(async () => {
    const { photos, skippedBig, canceled } = await pickItemPhotos(BATCH_CAP);
    if (canceled) return;
    if (photos.length === 0) {
      void notifyDialog({
        title: skippedBig ? 'Фото слишком большие' : 'Не получилось открыть фото',
        body: skippedBig ? 'Нужны фото до 8 МБ.' : 'Попробуй другие.',
      });
      return;
    }
    if (skippedBig) showToast('Кадры больше 8 МБ пропущены');
    const single = photos.length === 1 ? photos[0] : null;
    if (single) {
      // Одиночный флоу: селект категории, название, детект на выбранном кадре. «Заменить фото»
      // сбрасывает подсказки ПРОШЛОГО кадра (ревью: детект нового мог fail-to-empty, и старая
      // категория/название прилипали к чужому фото); руками введённое название сохраняем.
      setBatch([]);
      setPhoto(single);
      setDetected(null);
      setDetectedCustom(null);
      setOverride(null);
      if (!titleTouched.current) setTitle('');
      runDetect(single); // D-67 on the picked photo
    } else {
      setPhoto(null);
      setBatch(photos);
    }
  }, [runDetect, showToast]);

  /**
   * Батч: шторка закрывается СРАЗУ, вещи приземляются на сетку по одной (PENDING-церемония
   * вырезки фона у каждой), никакого блокирующего прогресс-экрана. Детект бежит по каждому кадру:
   * в гардеробе каждый кадр — ОТДЕЛЬНАЯ вещь, так что норма D-67 «триггер на первом фото вещи»
   * по смыслу сохраняется (амендмент D-67 в DECISIONS); промах детекта падает в «Другое», иначе
   * вещь без бакета не пройдёт создание.
   *
   * Уход с экрана посреди партии обрывает хвост (компонент размонтируется) — уже добавленное
   * остаётся; для альфы принято, отметка в DECISIONS.
   */
  const submitBatch = useCallback(async () => {
    const photos = batch;
    if (photos.length === 0 || busy) return;
    setBusy(true);
    dismiss();
    // Заглушки на сетку немедленно: локальные фото уже на руках, ждать сервер незачем.
    const stubs = photos.map((p, i) => ({ key: `stub-${Date.now()}-${i}`, uri: p.uri }));
    onBatchStart(stubs);
    let ok = 0;
    // Причина остановки партии (см. BATCH_STOP_CODES) — дословный текст сервера. Без него цикл
    // молча доедал все кадры и показывал «Добавлено 0 из 10 — остальные не получилось»: человек
    // не понимал ни что случилось, ни что делать — ждать завтра, чистить шкаф или писать в
    // поддержку. Причина в тосте и есть ответ на этот вопрос.
    let stopReason: string | null = null;
    for (let i = 0; i < photos.length; i++) {
      const p = photos[i];
      const stub = stubs[i];
      if (!p || !stub) continue;
      try {
        // Детект с потолком ожидания: медленный ответ не должен стопорить всю партию — вещь
        // уезжает в «Другое» без названия, а не висит.
        const hint = await Promise.race([
          detectVision(p, 'wardrobe').catch(() => null),
          new Promise<null>((resolve) => setTimeout(() => resolve(null), 6000)),
        ]);
        const created = await addOwnWardrobeItem(p, {
          groupKey: hint?.group_key ?? 'OTHER',
          title: hint?.title ?? null,
          // D-94: Haiku мог положить вещь сразу на полку юзера.
          customCategoryId: hint?.custom_category_id ?? null,
        });
        onBatchProgress(stub.key, created);
        ok += 1;
      } catch (e) {
        onBatchFail(stub.key); // одна сорвавшаяся вещь не роняет партию — итог скажет тост
        if (e instanceof ApiClientError && BATCH_STOP_CODES.has(e.code)) {
          stopReason = e.message;
          for (const rest of stubs.slice(i + 1)) onBatchFail(rest.key);
          break;
        }
      }
    }
    onBatchEnd();
    setBusy(false);
    reset();
    // Формулировка обрыва нейтральная: причин теперь три (полный шкаф, бан, дневной кап), и
    // прежнее «дальше не поместилось» верно только для первой. Что успело загрузиться — уже на
    // сетке и никуда не откатывается (onBatchEnd переливает готовые слоты), поэтому счётчик
    // называем как есть.
    showToast(
      stopReason != null
        ? ok > 0
          ? `Добавлено ${ok} из ${photos.length}. ${stopReason}`
          : stopReason
        : ok === photos.length
          ? `Добавлено вещей: ${ok}`
          : `Добавлено ${ok} из ${photos.length} — остальные не получилось`,
    );
  }, [batch, busy, dismiss, onBatchStart, onBatchProgress, onBatchFail, onBatchEnd, reset, showToast]);

  const submit = useCallback(
    async (keepOpen: boolean) => {
      if (!photo || (selCustomId == null && selBucket == null) || busy) return;
      setBusy(true);
      try {
        // group_key ВСЕГДА пишется (гейт BA 2026-08-15: вещь без группы выпадает из слотов
        // примерки): явный бакет → он; иначе тонкая группа детекта; полка без детекта → OTHER.
        const groupKey =
          override != null && 'bucket' in override
            ? override.bucket
            : (detected ?? selBucket ?? 'OTHER');
        const created = await addOwnWardrobeItem(photo, {
          groupKey,
          title: title.trim() || null,
          customCategoryId: selCustomId,
        });
        onAdded(created);
        if (keepOpen) {
          reset();
          showToast('Вещь добавлена');
        } else {
          dismiss();
        }
      } catch (e) {
        showToast(
          e instanceof ApiClientError ? e.message : 'Не получилось добавить. Попробуй ещё раз.',
        );
      } finally {
        setBusy(false);
      }
    },
    [photo, selCustomId, selBucket, busy, override, detected, title, onAdded, reset, showToast, dismiss],
  );

  const canSubmit = photo != null && (selCustomId != null || selBucket != null) && !busy;

  // Пикер: явный бакет чистит полку-подсказку детекта (юзер сказал своё слово); тап по бакету,
  // который детект и так предлагал, = подтверждение → тонкая группа детекта сохраняется.
  const onPickBucket = useCallback(
    (b: WardrobePickerBucket) => {
      setPickerOpen(false);
      setDetectedCustom(null);
      setOverride(detected != null && collapseToBucket(detected) === b ? null : { bucket: b });
    },
    [detected],
  );
  const onPickCustom = useCallback((id: number) => {
    setPickerOpen(false);
    setOverride({ customId: id });
  }, []);
  const onCreatedCategory = useCallback(
    (cat: WardrobeCustomCategory) => {
      setCustoms((prev) => (prev.some((c) => c.id === cat.id) ? prev : [...prev, cat]));
      onCategoryCreated?.(cat); // бирка в фильтр-баре экрана — сразу, не после рефетча
      setPickerOpen(false);
      setOverride({ customId: cat.id });
    },
    [onCategoryCreated],
  );

  return (
    <BottomSheetModal
      ref={sheet}
      enableDynamicSizing
      keyboardBehavior="interactive"
      keyboardBlurBehavior="restore"
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        <Text style={styles.title}>{batch.length > 1 ? 'Добавить вещи' : 'Добавить вещь'}</Text>

        {batch.length > 1 ? (
          // §3.1 батч: лёгкий грид-превью + одна кнопка. Ни чипов, ни названий по каждой вещи —
          // категории угадает детект, поправить можно потом в карточке.
          <>
            <View style={styles.batchGrid}>
              {batch.map((p) => (
                <Image key={p.uri} source={{ uri: p.uri }} style={styles.batchThumb} />
              ))}
            </View>
            <Text style={styles.photoHint}>
              Категории и названия определим сами, фон уберём. Поправить можно в карточке вещи.
            </Text>
            <View style={styles.actions}>
              <Button
                label={`Добавить все (${batch.length})`}
                onPress={() => void submitBatch()}
                disabled={busy}
                loading={busy}
              />
              <Button label="Выбрать заново" variant="ghost" onPress={() => void pick()} disabled={busy} />
            </View>
          </>
        ) : (
          <View style={styles.photoRow}>
            {photo ? (
              <Image source={{ uri: photo.uri }} style={styles.thumb} />
            ) : (
              <Pressable style={styles.drop} onPress={pick} accessibilityRole="button">
                <View style={styles.plusH} />
                <View style={styles.plusV} />
              </Pressable>
            )}
            <View style={styles.photoMeta}>
              {/* Честная подпись (гейты §8): пикер открывает ГАЛЕРЕЮ, камеры в гардеробе нет —
                  «сфотографируй» обещал не то, что происходит. */}
              <Text style={styles.photoHint}>
                {photo ? 'Фон уберём автоматически.' : 'Выбери из галереи — можно сразу несколько.'}
              </Text>
              {photo ? (
                <Pressable onPress={pick} hitSlop={6} accessibilityRole="button">
                  <Text style={styles.replace}>Заменить фото</Text>
                </Pressable>
              ) : null}
            </View>
          </View>
        )}

        {photo == null && batch.length === 0 && onImportPress != null ? (
          <Pressable
            onPress={() => {
              dismiss();
              onImportPress();
            }}
            style={styles.importRow}
            accessibilityRole="button"
            accessibilityLabel="Добавить из понравившегося"
          >
            {/* Источник сменён с «Моя одежда» на лайки (owner 2026-08-01): выложенное на отдачу
                в гардеробе не место — вещь уходит другому человеку. */}
            <Text style={styles.importRowText}>Из понравившегося в ленте</Text>
          </Pressable>
        ) : null}

        {batch.length > 1 ? null : (
          <>
        {detecting ? (
          <View style={styles.detectRow}>
            <ActivityIndicator size="small" color={color.primary} />
            <Text style={styles.hint}>Определяем категорию и название…</Text>
          </View>
        ) : null}

        {/* D-94: селект вместо чипов (owner 2026-08-15) — 4 бакета + свои полки в пикере. */}
        <Text style={styles.label}>Шкаф</Text>
        <Pressable
          style={styles.catField}
          onPress={() => setPickerOpen(true)}
          disabled={busy}
          accessibilityRole="button"
          accessibilityLabel="Выбрать шкаф"
        >
          <Text
            style={[styles.catFieldText, selLabel == null ? styles.catFieldPlaceholder : null]}
            numberOfLines={1}
          >
            {selLabel ?? 'Выбери шкаф'}
          </Text>
          <Ionicons name="chevron-forward" size={20} color={color.muted} />
        </Pressable>

        <Text style={styles.label}>Название</Text>
        <BottomSheetTextInput
          style={styles.input}
          placeholder="Например: синие джинсы"
          placeholderTextColor={color.muted}
          value={title}
          onChangeText={(t) => {
            titleTouched.current = true; // user edited → a later suggestion must not overwrite
            setTitle(t);
          }}
          maxLength={60}
        />

        <View style={styles.actions}>
          <Button label="Добавить" onPress={() => void submit(false)} disabled={!canSubmit} loading={busy} />
          <Button
            label="Добавить и ещё"
            variant="ghost"
            onPress={() => void submit(true)}
            disabled={!canSubmit}
          />
        </View>
          </>
        )}
      </BottomSheetView>
      <WardrobeCategoryPicker
        visible={pickerOpen}
        customs={customs}
        selectedBucket={selBucket !== 'OTHER' ? selBucket : null}
        selectedCustomId={selCustomId}
        onSelectBucket={onPickBucket}
        onSelectCustom={onPickCustom}
        onCreated={onCreatedCategory}
        onClose={() => setPickerOpen(false)}
      />
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, gap: 12 },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  photoRow: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  thumb: { width: 96, height: 120, borderRadius: radius.md, backgroundColor: color.surfaceSunk },
  drop: {
    width: 96,
    height: 120,
    borderRadius: radius.md,
    borderWidth: 2,
    borderColor: color.primarySoft,
    borderStyle: 'dashed',
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  plusH: { position: 'absolute', width: 16, height: 2.5, borderRadius: 2, backgroundColor: color.accentDeep },
  plusV: { position: 'absolute', width: 2.5, height: 16, borderRadius: 2, backgroundColor: color.accentDeep },
  photoMeta: { flex: 1, gap: 6 },
  // §3.1 батч-превью: плитки в поток, пять в ряд при десяти кадрах — этого достаточно, превью
  // здесь подтверждение «выбралось то», а не редактор.
  batchGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  batchThumb: {
    width: 56,
    height: 70,
    borderRadius: radius.sm,
    backgroundColor: color.surfaceSunk,
  },
  importRow: {
    paddingVertical: 10,
    paddingHorizontal: 14,
    borderRadius: radius.md,
    backgroundColor: color.surfaceSunk,
    alignItems: 'center',
  },
  importRowText: { fontFamily: font.semibold, fontSize: 14, color: color.primaryDeep },
  photoHint: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  replace: { fontFamily: font.semibold, fontSize: 14, color: color.primaryDeep },
  detectRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  hint: { fontSize: 13, fontFamily: font.regular, color: color.muted },
  label: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  // Зеркало catField с аплоада — селект-строка «значение + шеврон» (та же, что в шторке вещи).
  catField: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    minHeight: 52,
    paddingHorizontal: 16,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  catFieldText: { flex: 1, fontFamily: font.medium, fontSize: 16, color: color.ink },
  catFieldPlaceholder: { fontFamily: font.regular, color: color.muted },
  input: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
    fontSize: 16,
    fontFamily: font.regular,
    letterSpacing: 0,
    color: color.ink,
  },
  actions: { gap: 10, marginTop: 4 },
});
