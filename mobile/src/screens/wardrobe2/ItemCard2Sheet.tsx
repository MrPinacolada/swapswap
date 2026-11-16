/**
 * Карточка своей вещи Шкафа 2.0 (11д `ItemCard`, `11-wave2-spec.md` 3.2): шторка почти во весь
 * экран. Пэкшот на светлой плите, название, «Категория · Свитер · верх ›» (нынешний пикер), «С чем
 * носить» — образы полки с этой вещью и «Собрать ещё», «Подобрать к ней в магазинах» → лента 13к.
 * «…» — «Без фона / Оригинал» (когда есть вырезка) и «Удалить вещь». Следов Даром нет.
 *
 * Тот же интерфейс, что у `WardrobeItemSheet` (`open(item)`): экраны 2.0 открывают эту шторку,
 * 1.x — прежнюю.
 */
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
  type BottomSheetBackdropProps,
} from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import {
  deleteWardrobeItem,
  getLooksPage,
  getWardrobeCategories,
  getWardrobeItem,
  setWardrobeCustomCategory,
  setWardrobeDisplayMode,
  setWardrobeGroup,
} from '../../api/wardrobe';
import { NitAvatar } from '../../components/stylist/StylistParts';
import { Img } from '../../components/ui/Img';
import { LookStage } from '../../components/wardrobe/LookStage';
import { WardrobeCategoryPicker } from '../../components/wardrobe/WardrobeCategoryPicker';
import { pluralRu } from '../../lib/format';
import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import { BUCKET_LABEL, bucketOf, collapseToBucket, type WardrobePickerBucket } from '../../lib/wardrobe';
import { isPackshotPending } from '../../lib/wardrobe2';
import type { RootStackParamList } from '../../navigation/types';
import { confirmDialog } from '../../store/dialog';
import { anchoredMenu } from '../../store/menu';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { Look, WardrobeCustomCategory, WardrobeItem } from '../../types/wardrobe';

export interface ItemCard2Handle {
  /** `added` — карточка открыта сразу после добавления вещи (Д7): вход в Нить считается отдельно. */
  open: (item: WardrobeItem, opts?: { added?: boolean }) => void;
}

/** `show` — сразу показать образы с вещью (кнопка Д7), иначе Нить открывается с вещью в контексте. */
export interface AskNitHow {
  show: boolean;
  added: boolean;
}

interface Props {
  onChanged: (item: WardrobeItem) => void;
  onDeleted: (id: number) => void;
  /** Волна 4 (6.4): «Спросить Нить, с чем носить» — у своей вещи. Переход делает экран колбэком:
   *  шторка живёт вне навигатора. Нет колбэка — строки нет. */
  onAskNit?: (item: WardrobeItem, how: AskNitHow) => void;
}

/** Пока пэкшот готовится, вещь переспрашивается раз в столько; дольше потолка — показываем что есть. */
const PACKSHOT_POLL_MS = 3000;
const PACKSHOT_POLL_MAX = 60;

const LOOK_W = 72;
const LOOK_H = 96;
const LOOKS_SHOWN = 3;

function cap(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export const ItemCard2Sheet = forwardRef<ItemCard2Handle, Props>(function ItemCard2Sheet(
  { onChanged, onDeleted, onAskNit },
  ref,
) {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const sheet = useRef<BottomSheetModal>(null);
  const added = useRef(false);
  const [looksLoaded, setLooksLoaded] = useState(false);
  const moreRef = useRef<View>(null);
  const showToast = useToast((s) => s.show);
  const [item, setItem] = useState<WardrobeItem | null>(null);
  const [looks, setLooks] = useState<Look[]>([]);
  const [customs, setCustoms] = useState<WardrobeCustomCategory[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [isOpen, setIsOpen] = useState(false);
  const [pollsLeft, setPollsLeft] = useState(0);

  // Пэкшот ещё делается (владелец 29.10): оригинал на плите выглядит криво — вместо него лоадер,
  // а вещь переспрашивается, пока шторка открыта. FAILED и «Оригинал» показывают снимок как есть.
  const packing = item != null && isPackshotPending(item) && pollsLeft > 0;
  const itemId = item?.id;
  useEffect(() => {
    if (!isOpen || !packing || itemId == null) return;
    const t = setTimeout(() => {
      getWardrobeItem(itemId)
        .then((fresh) => {
          setItem((cur) => (cur?.id === fresh.id ? fresh : cur));
          if (fresh.bg_status !== 'PENDING') onChanged(fresh);
        })
        .catch(() => undefined)
        .finally(() => setPollsLeft((n) => n - 1));
    }, PACKSHOT_POLL_MS);
    return () => clearTimeout(t);
  }, [isOpen, packing, itemId, pollsLeft, onChanged]);

  useImperativeHandle(ref, () => ({
    open: (next, opts) => {
      added.current = opts?.added === true;
      setLooksLoaded(false);
      setItem(next);
      setIsOpen(true);
      setPollsLeft(PACKSHOT_POLL_MAX);
      setLooks([]);
      sheet.current?.present();
      // «С чем носить» — образы полки с этой вещью (полка до 100 образов — одним запросом).
      getLooksPage()
        .then((all) => setLooks(all.filter((l) => l.items.some((li) => li.item.id === next.id))))
        .catch(() => undefined)
        .finally(() => setLooksLoaded(true));
      getWardrobeCategories()
        .then(setCustoms)
        .catch(() => undefined);
    },
  }));

  const dismiss = useCallback(() => sheet.current?.dismiss(), []);
  // Д7: вещь ещё ни в одном образе — вместо пустого ряда главная кнопка «Показать, с чем носить».
  const askFirst = onAskNit != null && item?.source_type === 'OWN' && looksLoaded && looks.length === 0;

  const run = useCallback(
    async (optimistic: WardrobeItem, call: () => Promise<WardrobeItem>) => {
      setItem(optimistic);
      try {
        const fresh = await call();
        setItem(fresh);
        onChanged(fresh);
      } catch (e) {
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
      }
    },
    [onChanged, showToast],
  );

  const openMore = useCallback(() => {
    if (!item) return;
    const cutout = item.has_cutout && item.bg_status === 'DONE';
    moreRef.current?.measureInWindow((x, y, width, height) => {
      void anchoredMenu({
        anchor: { x, y, width, height },
        actions: [
          ...(cutout
            ? [
                item.display_mode === 'AUTO'
                  ? { id: 'original', label: 'Оригинал', icon: 'image-outline' }
                  : { id: 'cutout', label: 'Без фона', icon: 'cut-outline' },
              ]
            : []),
          { id: 'delete', label: 'Удалить вещь', tone: 'danger' as const, icon: 'trash-outline' },
        ],
      }).then(async (id) => {
        if (id === 'original' || id === 'cutout') {
          const mode = id === 'original' ? 'ORIGINAL' : 'AUTO';
          void run({ ...item, display_mode: mode }, () => setWardrobeDisplayMode(item.id, mode));
          return;
        }
        if (id !== 'delete') return;
        const yes = await confirmDialog({
          title: 'Удалить вещь?',
          body: 'Фото будет удалено. Это не отменить.',
          confirmLabel: 'Удалить',
        });
        if (!yes) return;
        try {
          await deleteWardrobeItem(item.id);
          onDeleted(item.id);
          dismiss();
        } catch (e) {
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось удалить.');
        }
      });
    });
  }, [item, run, onDeleted, dismiss, showToast]);

  const onPickBucket = useCallback(
    (b: WardrobePickerBucket) => {
      setPickerOpen(false);
      if (!item) return;
      // Как у 1.x: «свой» бакет не загрубляет тонкую группу (OUTERWEAR под «Верх» остаётся).
      const kept = item.group_key != null && collapseToBucket(item.group_key) === b ? item.group_key : b;
      if (item.custom_category_id == null && kept === item.group_key) return;
      void run({ ...item, group_key: kept, custom_category_id: null }, () => setWardrobeGroup(item.id, kept));
    },
    [item, run],
  );
  const onPickCustom = useCallback(
    (id: number) => {
      setPickerOpen(false);
      if (!item || item.custom_category_id === id) return;
      void run({ ...item, custom_category_id: id }, () => setWardrobeCustomCategory(item.id, id));
    },
    [item, run],
  );

  const compose = useCallback(() => {
    if (!item) return;
    haptics.tick();
    dismiss();
    track('client:wardrobe_compose_start', { from: 'item' });
    nav.navigate('LookComposer', { prefillItemId: item.id });
  }, [item, dismiss, nav]);

  const pairUp = useCallback(() => {
    if (!item?.pair) return;
    haptics.tick();
    dismiss();
    nav.navigate('Tabs', {
      screen: 'Shops',
      params: {
        query: {
          anchorId: item.id,
          groups: item.pair.groups,
          title: item.pair.title,
          reasonTitle: item.pair.reason,
          anchorPhoto: item.photo,
          seq: Date.now(),
        },
      },
    });
  }, [item, dismiss, nav]);

  const bucket = item ? bucketOf(item) : null;
  const category = item
    ? [item.category_word ? cap(item.category_word) : null, bucket ? BUCKET_LABEL[bucket].toLowerCase() : null]
        .filter(Boolean)
        .join(' · ')
    : '';
  const shown = looks.slice(0, LOOKS_SHOWN);

  return (
    <>
      <BottomSheetModal
        ref={sheet}
        snapPoints={['82%']}
        enableDynamicSizing={false}
        backdropComponent={(p: BottomSheetBackdropProps) => (
          <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.42} />
        )}
        handleIndicatorStyle={styles.handle}
        backgroundStyle={styles.bg}
        onDismiss={() => setIsOpen(false)}
      >
        <BottomSheetScrollView contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 34 }]}>
          <View style={styles.topRow}>
            <View ref={moreRef} collapsable={false}>
              <Pressable onPress={openMore} accessibilityRole="button" accessibilityLabel="Ещё: убрать из Шкафа" style={styles.more}>
                <Ionicons name="ellipsis-horizontal" size={22} color={color.ink} />
              </Pressable>
            </View>
          </View>
          <View style={styles.plate}>
            {/* Целиком и без вырезки (владелец 26.10): плита горизонтальная, а снимок вещи обычно
                вертикальный — `cover` срезал голову и подол, пока вырезка ещё готовилась. */}
            {packing ? (
              <View style={styles.packing} accessible accessibilityRole="progressbar" accessibilityLabel="Готовлю фото вещи">
                <ActivityIndicator color={color.primaryDeep} />
                <Text style={styles.packingText}>Готовлю фото вещи</Text>
              </View>
            ) : (
              <Img uri={item?.photo} style={styles.fill} contentFit="contain" />
            )}
          </View>
          <Text style={styles.title}>{item?.title ?? 'Вещь'}</Text>
          <Pressable
            onPress={() => setPickerOpen(true)}
            accessibilityRole="button"
            style={({ pressed }) => [styles.catRow, pressed && styles.pressed]}
          >
            <Text style={styles.catLabel}>Категория</Text>
            <View style={styles.catValue}>
              <Text style={styles.catText}>{category}</Text>
              <Ionicons name="chevron-forward" size={16} color={color.muted} />
            </View>
          </Pressable>

          <Text style={styles.h3}>С чем носить</Text>
          {looks.length > 0 ? (
            <Text style={styles.sub}>{`Была в ${looks.length} ${pluralRu(looks.length, 'образе', 'образах', 'образах')}`}</Text>
          ) : askFirst ? (
            <Text style={styles.sub}>Пока ни в одном образе</Text>
          ) : null}
          {askFirst ? (
            <Pressable
              onPress={() => {
                const it = item;
                dismiss();
                onAskNit(it, { show: true, added: added.current });
              }}
              accessibilityRole="button"
              style={({ pressed }) => [styles.askBtn, pressed && styles.pressed]}
            >
              <NitAvatar size={28} />
              <Text style={styles.askBtnText}>Показать, с чем носить</Text>
            </Pressable>
          ) : null}
          <View style={[styles.looks, askFirst && styles.hidden]}>
            {shown.map((l) => (
              <Pressable
                key={l.id}
                onPress={() => {
                  dismiss();
                  nav.navigate('LookCard2', { lookId: l.id });
                }}
                accessibilityRole="button"
                accessibilityLabel={l.title ?? 'Образ'}
                style={[styles.look, l.tryon_result_url ? styles.lookDark : styles.lookFlat]}
              >
                {l.tryon_result_url ? (
                  <Img uri={l.tryon_result_url} style={styles.fill} contentFit="cover" contentPosition="top" />
                ) : (
                  <View style={styles.lookStage} pointerEvents="none">
                    <LookStage items={l.items} compact width={LOOK_W - 8} mannequin={false} />
                  </View>
                )}
              </Pressable>
            ))}
            <Pressable
              onPress={compose}
              accessibilityRole="button"
              style={({ pressed }) => [styles.look, styles.lookAdd, looks.length === 0 && styles.lookAddWide, pressed && styles.pressed]}
            >
              <Text style={styles.lookAddText}>{looks.length === 0 ? 'Собрать образ\nс ней' : 'Собрать\nещё'}</Text>
            </Pressable>
          </View>

          {item?.pair ? (
            <Pressable onPress={pairUp} accessibilityRole="button" style={({ pressed }) => [styles.pairRow, pressed && styles.pressed]}>
              <View style={styles.pairText}>
                <Text style={styles.pairTitle}>Подобрать к ней в магазинах</Text>
                <Text style={styles.sub}>{item.pair.line}</Text>
              </View>
              <Ionicons name="chevron-forward" size={18} color={color.muted} />
            </Pressable>
          ) : null}
          {onAskNit && item?.source_type === 'OWN' && !askFirst ? (
            <Pressable
              onPress={() => {
                const it = item;
                dismiss();
                onAskNit(it, { show: false, added: added.current });
              }}
              accessibilityRole="button"
              style={({ pressed }) => [styles.pairRow, pressed && styles.pressed]}
            >
              <NitAvatar size={32} />
              <View style={styles.pairText}>
                <Text style={styles.pairTitle}>Спросить Нить, с чем носить</Text>
                <Text style={styles.pairSub}>Соберу образы с этой вещью</Text>
              </View>
              <Ionicons name="chevron-forward" size={18} color={color.muted} />
            </Pressable>
          ) : null}
        </BottomSheetScrollView>
      </BottomSheetModal>
      <WardrobeCategoryPicker
        visible={pickerOpen}
        customs={customs}
        selectedBucket={item?.custom_category_id == null && bucket && bucket !== 'OTHER' ? bucket : null}
        selectedCustomId={item?.custom_category_id ?? null}
        onSelectBucket={onPickBucket}
        onSelectCustom={onPickCustom}
        onCreated={(cat) => {
          setCustoms((prev) => (prev.some((c) => c.id === cat.id) ? prev : [...prev, cat]));
          onPickCustom(cat.id);
        }}
        onClose={() => setPickerOpen(false)}
      />
    </>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.surface, borderTopLeftRadius: 24, borderTopRightRadius: 24 },
  handle: { width: 36, height: 4, backgroundColor: '#d9c6ce' },
  content: { paddingHorizontal: 24 },
  pressed: { opacity: 0.75 },
  fill: { width: '100%', height: '100%' },
  topRow: { flexDirection: 'row', justifyContent: 'flex-end', marginRight: -10 },
  more: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  plate: { height: 240, padding: 16, borderRadius: 16, backgroundColor: color.bg, overflow: 'hidden' },
  packing: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 10 },
  packingText: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  title: { marginTop: 14, fontFamily: font.bold, fontSize: 22, lineHeight: 28, color: color.ink },
  catRow: {
    marginTop: 6,
    minHeight: 48,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  catLabel: { fontFamily: font.regular, fontSize: 15, lineHeight: 20, color: color.ink },
  catValue: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  catText: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  hidden: { display: 'none' },
  askBtn: {
    marginTop: 12,
    height: 56,
    borderRadius: 13,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 10,
    backgroundColor: color.btnBg,
  },
  askBtnText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  h3: { marginTop: 16, fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: color.ink },
  sub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  looks: { flexDirection: 'row', gap: 8, marginTop: 10 },
  look: { width: LOOK_W, height: LOOK_H, borderRadius: 12, overflow: 'hidden' },
  lookDark: { backgroundColor: '#141113' },
  lookFlat: { backgroundColor: color.bg, borderWidth: 1, borderColor: color.line },
  lookStage: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  lookAdd: {
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: color.muted,
    alignItems: 'center',
    justifyContent: 'center',
  },
  lookAddWide: { width: LOOK_W * 2 + 8 },
  lookAddText: { fontFamily: font.semibold, fontSize: 12, lineHeight: 15, color: color.ink, textAlign: 'center' },
  pairRow: {
    marginTop: 14,
    minHeight: 52,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    borderTopWidth: 1,
    borderTopColor: color.line,
  },
  pairText: { flex: 1 },
  pairTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  pairSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
});
