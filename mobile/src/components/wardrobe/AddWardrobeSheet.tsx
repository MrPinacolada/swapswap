import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { ActivityIndicator, Alert, Image, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import type { PhotoFile } from '../../api/items';
import { detectVision } from '../../api/vision';
import { addOwnWardrobeItem } from '../../api/wardrobe';
import { pickItemPhotos } from '../../lib/pickItemPhotos';
import {
  BUCKET_LABEL,
  WARDROBE_BUCKETS,
  collapseToBucket,
  type WardrobeBucket,
} from '../../lib/wardrobe';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { WardrobeItem } from '../../types/wardrobe';
import { Button } from '../ui/Button';

export interface AddWardrobeHandle {
  open: () => void;
}

interface Props {
  /** Called with each freshly-added garment so the grid can prepend it (batch-friendly). */
  onAdded: (item: WardrobeItem) => void;
  /** Optional «Из „Мои вещи"» switch: dismisses this sheet and hands over to the import flow.
   * Rendered only until a photo is picked (owner 2026-07-23: ONE entry button, both paths inside). */
  onImportPress?: () => void;
}

/**
 * Quick-add an OWN garment (wardrobe.md §5): photo → 4-bucket tag → title, with «Добавить и ещё»
 * for the batch loop. D-67 auto-detect (flow='wardrobe') prefills the EMPTY untouched title and
 * pre-highlights a chip; the stored group_key keeps the fine 10-value when auto-detect is confident
 * (a dress keeps its identity) — a manual chip tap overrides down to the coarse bucket.
 */
export const AddWardrobeSheet = forwardRef<AddWardrobeHandle, Props>(function AddWardrobeSheet(
  { onAdded, onImportPress },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);

  const [photo, setPhoto] = useState<PhotoFile | null>(null);
  const [title, setTitle] = useState('');
  const [detected, setDetected] = useState<string | null>(null); // fine D-67 group (10-value)
  const [override, setOverride] = useState<WardrobeBucket | null>(null); // manual chip tap
  const [detecting, setDetecting] = useState(false);
  const [busy, setBusy] = useState(false);
  const titleTouched = useRef(false);
  const detectSeq = useRef(0);
  const detectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const selected = override ?? collapseToBucket(detected);

  const reset = useCallback(() => {
    setPhoto(null);
    setTitle('');
    setDetected(null);
    setOverride(null);
    setDetecting(false);
    setBusy(false);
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
    const { photos, skippedBig, canceled } = await pickItemPhotos(1);
    if (canceled) return;
    const first = photos[0];
    if (first) {
      setPhoto(first);
      runDetect(first); // D-67 on the picked photo
    } else if (skippedBig) {
      Alert.alert('Фото слишком большое', 'Нужно фото до 8 МБ.');
    } else {
      Alert.alert('Не получилось открыть фото', 'Попробуй другое.');
    }
  }, [runDetect]);

  const submit = useCallback(
    async (keepOpen: boolean) => {
      if (!photo || selected == null || busy) return;
      setBusy(true);
      try {
        // Store the fine D-67 group when the user accepted the auto-detect; a manual chip tap
        // overrides down to the coarse bucket.
        const groupKey = override ?? detected ?? selected;
        const created = await addOwnWardrobeItem(photo, {
          groupKey,
          title: title.trim() || null,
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
    [photo, selected, busy, override, detected, title, onAdded, reset, showToast, dismiss],
  );

  const canSubmit = photo != null && selected != null && !busy;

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
        <Text style={styles.title}>Добавить вещь</Text>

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
            <Text style={styles.photoHint}>
              {photo ? 'Фон уберём автоматически.' : 'Сфотографируй или выбери из галереи.'}
            </Text>
            {photo ? (
              <Pressable onPress={pick} hitSlop={6} accessibilityRole="button">
                <Text style={styles.replace}>Заменить фото</Text>
              </Pressable>
            ) : null}
          </View>
        </View>

        {photo == null && onImportPress != null ? (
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

        {detecting ? (
          <View style={styles.detectRow}>
            <ActivityIndicator size="small" color={color.primary} />
            <Text style={styles.hint}>Определяем категорию и название…</Text>
          </View>
        ) : null}

        <Text style={styles.label}>Категория</Text>
        <View style={styles.chips}>
          {WARDROBE_BUCKETS.map((b) => {
            const on = selected === b;
            return (
              <Pressable
                key={b}
                // Tapping the chip that auto-detect already pre-highlighted = «confirm» → keep the
                // FINE detected group (clear override), so a dress stays DRESSES not OTHER. Tapping
                // a DIFFERENT chip is a real override → store that coarse bucket.
                onPress={() =>
                  setOverride(detected && collapseToBucket(detected) === b ? null : b)
                }
                style={[styles.chip, on ? styles.chipOn : null]}
                accessibilityRole="button"
                accessibilityState={{ selected: on }}
              >
                <Text style={[styles.chipText, on ? styles.chipTextOn : null]}>
                  {BUCKET_LABEL[b]}
                </Text>
              </Pressable>
            );
          })}
        </View>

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
      </BottomSheetView>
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
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    minHeight: 44,
    justifyContent: 'center',
    paddingVertical: 9,
    paddingHorizontal: 16,
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
  },
  chipOn: { backgroundColor: color.primaryDeep, borderColor: color.primaryDeep },
  chipText: { fontFamily: font.medium, fontSize: 14, color: color.ink },
  chipTextOn: { fontFamily: font.semibold, color: color.onAccent },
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
