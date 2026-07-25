import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetFooter,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps, BottomSheetFooterProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getMyItems } from '../../api/items';
import { addFeedItemToWardrobe } from '../../api/wardrobe';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { Item } from '../../types/item';
import type { WardrobeItem } from '../../types/wardrobe';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';

export interface ImportMyItemsHandle {
  open: () => void;
}

interface Props {
  onAdded: (item: WardrobeItem) => void;
}

// Statuses the from-feed endpoint refuses (wardrobe_service._NOT_ADDABLE) — hide to avoid dead taps.
const NOT_ADDABLE = new Set<Item['status']>(['PENDING', 'NEEDS_REVIEW', 'REJECTED']);

/** One-time importer (wardrobe.md §5): the user's own feed items are already photographed, so pull
 * them into the wardrobe with a single tap each — closes the first few garments with zero shots.
 * A garment you already GAVE away (HANDED_OVER) can't be re-added — it's shown «Отдана» with an ×
 * to clear it from the list (it's no longer yours to keep). Tap adds, «Готово» closes. */
export const ImportMyItemsSheet = forwardRef<ImportMyItemsHandle, Props>(function ImportMyItemsSheet(
  { onAdded },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);
  const [items, setItems] = useState<Item[] | null>(null);
  const [added, setAdded] = useState<Set<number>>(new Set());
  const [dismissed, setDismissed] = useState<Set<number>>(new Set());
  const [pendingId, setPendingId] = useState<number | null>(null);

  useImperativeHandle(
    ref,
    () => ({
      open: () => {
        setItems(null);
        setAdded(new Set());
        setDismissed(new Set());
        setPendingId(null);
        sheet.current?.present();
        getMyItems()
          .then((its) => setItems(its.filter((i) => !NOT_ADDABLE.has(i.status) && i.photos.length > 0)))
          .catch(() => setItems([]));
      },
    }),
    [],
  );

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );

  const add = useCallback(
    (item: Item) => {
      if (added.has(item.id) || pendingId != null) return;
      setPendingId(item.id);
      addFeedItemToWardrobe(item.id)
        .then((wi) => {
          setAdded((prev) => new Set(prev).add(item.id));
          showToast('Добавлено в гардероб');
          onAdded(wi);
        })
        .catch((e: unknown) =>
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось добавить.'),
        )
        .finally(() => setPendingId(null));
    },
    [added, pendingId, onAdded, showToast],
  );

  const dismiss = useCallback((id: number) => {
    setDismissed((prev) => new Set(prev).add(id));
  }, []);

  const addedCount = added.size;
  const renderFooter = useCallback(
    (props: BottomSheetFooterProps) => (
      // No bottomInset — the footer sits flush at the sheet's bottom edge and its own opaque
      // background covers the safe-area strip (paddingBottom below), so no content shows through.
      <BottomSheetFooter {...props}>
        <View style={[styles.footer, { paddingBottom: insets.bottom + 12 }]}>
          <Button
            label={addedCount > 0 ? `Готово · ${addedCount}` : 'Готово'}
            onPress={() => sheet.current?.dismiss()}
          />
        </View>
      </BottomSheetFooter>
    ),
    [insets.bottom, addedCount],
  );

  const visible = items?.filter((i) => !dismissed.has(i.id)) ?? null;

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={['82%']}
      enableDynamicSizing={false}
      enablePanDownToClose
      backdropComponent={renderBackdrop}
      footerComponent={renderFooter}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetScrollView
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 96 }]}
        showsVerticalScrollIndicator={false}
      >
        <Text style={styles.title}>Из «Моя одежда»</Text>
        <Text style={styles.hint}>Они уже сфотканы — добавь в гардероб одним касанием.</Text>

        {visible == null ? (
          <View style={styles.center}>
            <ActivityIndicator color={color.primary} />
          </View>
        ) : visible.length === 0 ? (
          <View style={styles.center}>
            <Text style={styles.emptyText}>Пока нет вещей, которые можно перенести.</Text>
          </View>
        ) : (
          <View style={styles.grid}>
            {visible.map((it) => {
              const given = it.status === 'HANDED_OVER';
              const done = added.has(it.id);
              const loading = pendingId === it.id;
              return (
                <View key={it.id} style={styles.tile}>
                  <Pressable
                    style={styles.photoWrap}
                    onPress={() => add(it)}
                    disabled={given || done || loading}
                    accessibilityRole="button"
                    accessibilityLabel={given ? `${it.title} — отдана` : it.title}
                    accessibilityState={{ disabled: given || done }}
                  >
                    <Img
                      uri={it.photos[0]}
                      style={StyleSheet.absoluteFill}
                      contentFit="cover"
                      recyclingKey={`import-${it.id}`}
                    />
                    {given ? (
                      <View style={styles.gone} pointerEvents="none">
                        <View style={styles.goneBand}>
                          <Text style={styles.goneText}>Отдана</Text>
                        </View>
                      </View>
                    ) : (
                      <View style={styles.badge}>
                        <Ionicons name={done ? 'checkmark' : 'add'} size={18} color={color.white} />
                      </View>
                    )}
                    {loading ? (
                      <View style={styles.tileBusy}>
                        <ActivityIndicator color={color.white} />
                      </View>
                    ) : null}
                  </Pressable>
                  {given ? (
                    <Pressable
                      style={styles.dismiss}
                      onPress={() => dismiss(it.id)}
                      hitSlop={8}
                      accessibilityRole="button"
                      accessibilityLabel="Убрать из списка"
                    >
                      <Ionicons name="close" size={16} color={color.white} />
                    </Pressable>
                  ) : null}
                  <Text style={styles.tileTitle} numberOfLines={1}>
                    {it.title}
                  </Text>
                </View>
              );
            })}
          </View>
        )}
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 6 },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  hint: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted, marginBottom: 8 },
  center: { paddingVertical: 48, alignItems: 'center', justifyContent: 'center' },
  emptyText: { fontFamily: font.regular, fontSize: 15, color: color.muted, textAlign: 'center' },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 12 },
  tile: { width: '47%', gap: 6 },
  photoWrap: {
    width: '100%',
    aspectRatio: 0.8,
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  badge: {
    position: 'absolute',
    top: 8,
    right: 8,
    width: 30,
    height: 30,
    borderRadius: 15,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // «Отдана»: grey wash + diagonal band (mirrors WardrobeTile) — the garment stays legible.
  gone: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(39,33,40,0.42)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  goneBand: {
    backgroundColor: 'rgba(39,33,40,0.82)',
    paddingVertical: 5,
    paddingHorizontal: 18,
    borderRadius: radius.sm,
    transform: [{ rotate: '-16deg' }],
  },
  goneText: { color: color.white, fontFamily: font.semibold, fontSize: 14, letterSpacing: 0.5 },
  // × to clear a given-away garment out of the picker (local, session-only declutter).
  dismiss: {
    position: 'absolute',
    top: 8,
    right: 8,
    width: 30,
    height: 30,
    borderRadius: 15,
    backgroundColor: 'rgba(39,33,40,0.72)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  tileBusy: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(39,33,40,0.35)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  tileTitle: { fontFamily: font.medium, fontSize: 13, color: color.muted, paddingHorizontal: 2 },
  footer: {
    paddingHorizontal: space.gutter,
    paddingTop: 12,
    backgroundColor: color.bg,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: color.line,
  },
});
