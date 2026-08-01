import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Alert, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import {
  deleteWardrobeItem,
  retryWardrobeBgRemoval,
  setWardrobeDisplayMode,
  setWardrobeGroup,
} from '../../api/wardrobe';
import {
  BUCKET_LABEL,
  WARDROBE_BUCKETS,
  collapseToBucket,
  type WardrobeBucket,
} from '../../lib/wardrobe';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { WardrobeDisplayMode, WardrobeItem } from '../../types/wardrobe';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';
import { Segmented } from './Segmented';

export interface WardrobeItemHandle {
  open: (item: WardrobeItem) => void;
}

interface Props {
  onChanged: (item: WardrobeItem) => void;
  onDeleted: (id: number) => void;
}

/** Item detail (wardrobe.md §5): the «Без фона / Оригинал» toggle (only when a real cutout exists),
 * a 4-bucket re-tag, retry when bg-removal failed, and delete. Every mutation returns the fresh row
 * so the grid stays in sync. */
export const WardrobeItemSheet = forwardRef<WardrobeItemHandle, Props>(function WardrobeItemSheet(
  { onChanged, onDeleted },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);
  const [item, setItem] = useState<WardrobeItem | null>(null);
  const [busy, setBusy] = useState(false);

  useImperativeHandle(
    ref,
    () => ({
      open: (next) => {
        setItem(next);
        setBusy(false);
        sheet.current?.present();
      },
    }),
    [],
  );

  const dismiss = useCallback(() => sheet.current?.dismiss(), []);
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );

  // Optimistic-then-confirm: swap the local row immediately, roll back on failure.
  const run = useCallback(
    async (optimistic: WardrobeItem, call: () => Promise<WardrobeItem>) => {
      const prev = item;
      setItem(optimistic);
      onChanged(optimistic);
      setBusy(true);
      try {
        const fresh = await call();
        setItem(fresh);
        onChanged(fresh);
      } catch (e) {
        if (prev) {
          setItem(prev);
          onChanged(prev);
        }
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
      } finally {
        setBusy(false);
      }
    },
    [item, onChanged, showToast],
  );

  const onToggleDisplay = useCallback(
    (mode: WardrobeDisplayMode) => {
      if (!item || item.display_mode === mode) return;
      void run({ ...item, display_mode: mode }, () => setWardrobeDisplayMode(item.id, mode));
    },
    [item, run],
  );

  const onRetag = useCallback(
    (bucket: WardrobeBucket) => {
      if (!item) return;
      // Tapping the already-highlighted chip is a no-op — keep the current (possibly fine) group_key
      // rather than downgrading it to the coarse bucket. Only a DIFFERENT bucket is a real re-tag.
      if (collapseToBucket(item.group_key) === bucket) return;
      void run({ ...item, group_key: bucket }, () => setWardrobeGroup(item.id, bucket));
    },
    [item, run],
  );

  const onRetry = useCallback(() => {
    if (!item) return;
    void run({ ...item, bg_status: 'PENDING' }, () => retryWardrobeBgRemoval(item.id));
  }, [item, run]);

  const onDelete = useCallback(() => {
    if (!item) return;
    Alert.alert('Убрать вещь из гардероба?', 'Фото будет удалено. Это не отменить.', [
      { text: 'Отмена', style: 'cancel' },
      {
        text: 'Убрать',
        style: 'destructive',
        onPress: () => {
          const id = item.id;
          setBusy(true);
          deleteWardrobeItem(id)
            .then(() => {
              onDeleted(id);
              dismiss();
            })
            .catch((e: unknown) =>
              showToast(e instanceof ApiClientError ? e.message : 'Не получилось убрать.'),
            )
            .finally(() => setBusy(false));
        },
      },
    ]);
  }, [item, onDeleted, dismiss, showToast]);

  const showingCutout =
    item != null && item.has_cutout && item.display_mode === 'AUTO' && item.bg_status === 'DONE';
  const selectedBucket = item != null ? (collapseToBucket(item.group_key) ?? null) : null;

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={['82%']}
      enableDynamicSizing={false}
      enablePanDownToClose
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetScrollView
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + space.lg }]}
        showsVerticalScrollIndicator={false}
      >
        {item == null ? null : (
          <>
            <View style={styles.hero}>
              <Img
                uri={item.photo}
                style={StyleSheet.absoluteFill}
                // Only the cutout floats (contain); «Оригинал» fills the hero like the tile (cover).
                contentFit={showingCutout ? 'contain' : 'cover'}
                recyclingKey={`sheet-${item.id}-${item.photo}`}
              />
            </View>

            {item.title ? <Text style={styles.title}>{item.title}</Text> : null}

            {item.given_away ? (
              <Text style={styles.goneNote}>
                Эту вещь ты отдала — она осталась в гардеробе как референс для образов.
              </Text>
            ) : null}

            {item.has_cutout ? (
              <Segmented<WardrobeDisplayMode>
                options={[
                  { value: 'AUTO', label: 'Без фона' },
                  { value: 'ORIGINAL', label: 'Оригинал' },
                ]}
                value={item.display_mode}
                onChange={onToggleDisplay}
              />
            ) : item.bg_status === 'FAILED' ? (
              <View style={styles.failRow}>
                <Text style={styles.failText}>Фон убрать не вышло — показываем оригинал.</Text>
                <Pressable onPress={onRetry} hitSlop={6} disabled={busy} accessibilityRole="button">
                  <Text style={styles.retry}>Попробовать ещё раз</Text>
                </Pressable>
              </View>
            ) : null}

            <Text style={styles.label}>Категория</Text>
            <View style={styles.chips}>
              {WARDROBE_BUCKETS.map((b) => {
                const on = selectedBucket === b;
                return (
                  <Pressable
                    key={b}
                    onPress={() => onRetag(b)}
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

            <View style={styles.actions}>
              <Button label="Убрать из гардероба" variant="ghost" onPress={onDelete} disabled={busy} />
            </View>
          </>
        )}
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 14 },
  hero: {
    width: '100%',
    aspectRatio: 1,
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  goneNote: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  failRow: { gap: 4 },
  failText: { fontFamily: font.regular, fontSize: 14, color: color.muted },
  retry: { fontFamily: font.semibold, fontSize: 15, color: color.primaryDeep },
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
  actions: { marginTop: 4 },
});
