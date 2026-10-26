/**
 * Карточка образа Шкафа 2.0 (11г `LookCard`, 11г′ `LookCardShop`; `11-wave2-spec.md` 3.1).
 *
 * Кадр на весь верх (тёмный герой, как «Сегодня»): её кадр или раскладка пэкшотами на светлой
 * плите. Тап по кадру — на весь экран с зумом и «Пожаловаться на картинку». Сверху «‹»,
 * «Поделиться» (картинкой, как на «Сегодня») и «…» → «Убрать образ». Низ кадра — «Понравился 21
 * октября» / «Собран 9 октября» и пилюля «Назвать образ». Светлая панель «В образе»: своя вещь —
 * «Твоя» → шторка вещи; магазинная — «Из магазина · где взять» → экран товара. Счёта «Надела» и
 * истории ношения нет (решения 14.10).
 */
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
  type BottomSheetBackdropProps,
} from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { useIsFocused, useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { deleteLook, getLook, renameLook } from '../../api/wardrobe';
import { Button } from '../../components/ui/Button';
import { Img } from '../../components/ui/Img';
import { PhotoViewer } from '../../components/ui/PhotoViewer';
import { LookStage } from '../../components/wardrobe/LookStage';
import { haptics } from '../../lib/haptics';
import { shareImageFile } from '../../lib/nativeSharing';
import { track } from '../../lib/telemetry';
import { reportLookImage } from '../../lib/reportImage';
import { originLine } from '../../lib/wardrobe2';
import type { RootStackParamList } from '../../navigation/types';
import { confirmDialog } from '../../store/dialog';
import { anchoredMenu } from '../../store/menu';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { Look, LookMissing, WardrobeItem } from '../../types/wardrobe';
import { isCutout } from '../today/ItemsGrid';
import { ItemCard2Sheet, type ItemCard2Handle } from './ItemCard2Sheet';

const CIRCLE = 44;
const TITLE_MAX = 60;

export function LookCard2Screen() {
  const insets = useSafeAreaInsets();
  const { height: winH } = useWindowDimensions();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const { lookId } = useRoute<RouteProp<RootStackParamList, 'LookCard2'>>().params;
  const showToast = useToast((s) => s.show);
  const [look, setLook] = useState<Look | null>(null);
  const [viewer, setViewer] = useState<string | null>(null);
  const [sharing, setSharing] = useState(false);
  const itemSheet = useRef<ItemCard2Handle>(null);
  const nameSheet = useRef<BottomSheetModal>(null);
  const draft = useRef('');
  const moreRef = useRef<View>(null);
  const focused = useIsFocused();

  const load = useCallback(() => {
    getLook(lookId)
      .then(setLook)
      .catch(() => showToast('Не загрузилось. Попробуй ещё раз.'));
  }, [lookId, showToast]);
  useEffect(load, [load]);

  // Холст: панель «В образе» встаёт на 496 из 844 — кадр занимает верхние ~59 % экрана.
  const heroH = Math.round(winH * (496 / 844)) + 24;
  const photo = look?.frame === 'tryon' ? look.tryon_result_url : null;
  const onPhoto = photo != null;
  const origin = look ? originLine(look) : null;

  const share = useCallback(async () => {
    if (!photo || sharing) return;
    setSharing(true);
    try {
      if (!(await shareImageFile(photo, 'Поделиться образом'))) showToast('Поделиться получится в новой версии.');
    } catch {
      showToast('Не получилось поделиться. Попробуй ещё раз.');
    } finally {
      setSharing(false);
    }
  }, [photo, sharing, showToast]);

  const openMore = useCallback(() => {
    moreRef.current?.measureInWindow((x, y, width, height) => {
      void anchoredMenu({
        anchor: { x, y, width, height },
        actions: [{ id: 'remove', label: 'Убрать образ', tone: 'danger', icon: 'trash-outline' }],
      }).then(async (id) => {
        if (id !== 'remove') return;
        const ok = await confirmDialog({
          title: 'Убрать образ?',
          body: 'Он пропадёт из Шкафа. Вещи останутся.',
          confirmLabel: 'Убрать',
        });
        if (!ok) return;
        try {
          await deleteLook(lookId);
          haptics.tick();
          nav.goBack();
        } catch {
          showToast('Не получилось убрать. Попробуй ещё раз.');
        }
      });
    });
  }, [lookId, nav, showToast]);

  const saveName = useCallback(async () => {
    const title = draft.current.trim().slice(0, TITLE_MAX) || null;
    nameSheet.current?.dismiss();
    try {
      setLook(await renameLook(lookId, title));
    } catch {
      showToast('Не сохранилось. Попробуй ещё раз.');
    }
  }, [lookId, showToast]);

  const openItem = useCallback(
    (it: WardrobeItem) => {
      haptics.tick();
      if (it.source_type === 'SHOP_PRODUCT' && it.shop_product_id) {
        nav.navigate('ShopProduct', { id: it.shop_product_id, from: 'wardrobe', source: 'look' });
        return;
      }
      itemSheet.current?.open(it);
    },
    [nav],
  );

  // C15 (правило §27): слота нет — лента 13к с опорой на её вещь образа, уход в магазин — `look_card`.
  const openMissing = useCallback(
    (m: LookMissing | null | undefined) => {
      if (!m) return;
      haptics.tick();
      track('client:look_missing_tap', { group: m.group_key });
      nav.navigate('Tabs', {
        screen: 'Shops',
        params: {
          query: {
            anchorId: m.anchor_id,
            groups: [m.group_key],
            title: m.query,
            reasonTitle: 'К твоему образу',
            reasonSub: 'этого не хватало',
            anchorPhoto: m.anchor_photo ?? undefined,
            seq: Date.now(),
            origin: 'look_card',
          },
        },
      });
    },
    [nav],
  );

  const ink = onPhoto ? color.white : color.ink;

  return (
    <View style={styles.screen}>
      {/* Кадр тёмный — время и батарея светлые; на раскладке (светлая плита) — тёмные. */}
      {focused ? <StatusBar style={onPhoto ? 'light' : 'dark'} /> : null}
      <View style={[styles.hero, { height: heroH }, !onPhoto && styles.heroFlat]}>
        {onPhoto ? (
          <Pressable
            style={StyleSheet.absoluteFill}
            onPress={() => setViewer(photo)}
            onLongPress={() => void reportLookImage(lookId)}
            accessibilityRole="imagebutton"
            accessibilityLabel={look?.title ?? 'Образ'}
            accessibilityHint="Открыть на весь экран"
          >
            <Img uri={photo} style={StyleSheet.absoluteFill} contentFit="cover" contentPosition="top" />
          </Pressable>
        ) : look ? (
          <View style={[styles.flatStage, { paddingTop: insets.top + 56 }]} pointerEvents="none">
            <LookStage items={look.items} compact compactScale={0.62} mannequin={false} />
          </View>
        ) : null}
        {onPhoto ? <View pointerEvents="none" style={styles.shadeTop} /> : null}
        {onPhoto ? <View pointerEvents="none" style={[styles.shadeBottom, { top: heroH - 164 }]} /> : null}

        <View style={[styles.origin, { top: heroH - 116 }]}>
          {origin ? <Text style={[styles.originText, { color: ink }, onPhoto && styles.onPhotoText]}>{origin}</Text> : null}
          <Pressable
            onPress={() => {
              draft.current = look?.title ?? '';
              nameSheet.current?.present();
            }}
            accessibilityRole="button"
            style={({ pressed }) => [styles.namePill, onPhoto ? styles.namePillPhoto : styles.namePillFlat, pressed && styles.pressed]}
          >
            <Ionicons name="pencil-outline" size={16} color={ink} />
            <Text style={[styles.nameText, { color: ink }]} numberOfLines={1}>
              {look?.title ?? 'Назвать образ'}
            </Text>
          </Pressable>
        </View>
      </View>

      <View style={[styles.topBar, { top: insets.top + 8 }]} pointerEvents="box-none">
        <Pressable onPress={() => nav.goBack()} accessibilityRole="button" accessibilityLabel="Назад" style={styles.circle}>
          <Ionicons name="chevron-back" size={22} color={color.white} />
        </Pressable>
        <View style={styles.topRight}>
          {onPhoto ? (
            <Pressable onPress={() => void share()} accessibilityRole="button" accessibilityLabel="Поделиться" style={styles.circle}>
              <Ionicons name="share-outline" size={20} color={color.white} />
            </Pressable>
          ) : null}
          <View ref={moreRef} collapsable={false}>
            <Pressable onPress={openMore} accessibilityRole="button" accessibilityLabel="Ещё: убрать образ" style={styles.circle}>
              <Ionicons name="ellipsis-horizontal" size={20} color={color.white} />
            </Pressable>
          </View>
        </View>
      </View>

      <ScrollView
        style={[styles.panel, { top: heroH - 24 }]}
        contentContainerStyle={[styles.panelContent, { paddingBottom: insets.bottom + 24 }]}
      >
        <Text style={styles.head} accessibilityRole="header">
          В образе
        </Text>
        {(look?.items ?? []).map(({ item: it }) => {
          const shop = it.source_type === 'SHOP_PRODUCT';
          return (
            <Pressable
              key={it.id}
              onPress={() => openItem(it)}
              accessibilityRole="button"
              style={({ pressed }) => [styles.row, pressed && styles.pressed]}
            >
              <View style={styles.thumb}>
                <Img uri={it.photo} style={styles.fill} contentFit={isCutout(it) ? 'contain' : 'cover'} />
              </View>
              <View style={styles.rowText}>
                <Text style={styles.rowTitle} numberOfLines={1}>
                  {it.title ?? 'Вещь'}
                </Text>
                {shop ? (
                  <View style={styles.whereRow}>
                    <Ionicons name="bag-handle-outline" size={13} color={color.primaryDeep} />
                    <Text style={styles.where}>Из магазина · где взять</Text>
                  </View>
                ) : (
                  <Text style={styles.rowSub}>{it.source_type === 'OWN' ? 'Твоя' : 'Из отмеченного'}</Text>
                )}
              </View>
              <Ionicons name="chevron-forward" size={18} color={color.muted} />
            </Pressable>
          );
        })}
        {look?.missing ? (
          <Pressable
            onPress={() => openMissing(look.missing)}
            accessibilityRole="button"
            accessibilityLabel={`${look.missing.title}, ${look.missing.where}`}
            style={({ pressed }) => [styles.row, styles.rowLast, pressed && styles.pressed]}
          >
            <View style={[styles.thumb, styles.thumbDashed]} />
            <View style={styles.rowText}>
              <Text style={styles.rowTitle} numberOfLines={1}>
                {look.missing.title}
              </Text>
              <Text style={styles.rowSub}>{look.missing.where}</Text>
            </View>
            <Ionicons name="chevron-forward" size={18} color={color.muted} />
          </Pressable>
        ) : null}
      </ScrollView>

      <ItemCard2Sheet
        ref={itemSheet}
        onChanged={load}
        onDeleted={load}
        onAskNit={(it) => nav.navigate('Stylist', { entry: 'item', context: { kind: 'item', id: it.id, label: it.title ?? it.category_word ?? 'Твоя вещь' } })}
      />
      <BottomSheetModal
        ref={nameSheet}
        enableDynamicSizing
        keyboardBehavior="interactive"
        backdropComponent={(p: BottomSheetBackdropProps) => (
          <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} />
        )}
        backgroundStyle={styles.sheetBg}
      >
        <BottomSheetView style={[styles.sheet, { paddingBottom: insets.bottom + 16 }]}>
          <Text style={styles.sheetTitle}>Название образа</Text>
          <BottomSheetTextInput
            defaultValue={look?.title ?? ''}
            onChangeText={(t) => {
              draft.current = t;
            }}
            onSubmitEditing={() => void saveName()}
            placeholder="Например, на выпускной"
            placeholderTextColor={color.muted}
            maxLength={TITLE_MAX}
            autoFocus
            returnKeyType="done"
            style={styles.input}
          />
          <Button label="Сохранить" onPress={() => void saveName()} style={styles.save} />
        </BottomSheetView>
      </BottomSheetModal>
      <PhotoViewer
        uri={viewer}
        onClose={() => setViewer(null)}
        onReport={() => {
          setViewer(null);
          void reportLookImage(lookId);
        }}
        accessibilityLabel={look?.title ?? 'Образ'}
      />
    </View>
  );
}

const SHADE = 'rgba(20,17,19,';

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#141113' },
  pressed: { opacity: 0.75 },
  fill: { width: '100%', height: '100%' },
  hero: { position: 'absolute', left: 0, right: 0, top: 0, overflow: 'hidden', backgroundColor: '#141113' },
  heroFlat: { backgroundColor: color.surface },
  flatStage: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingBottom: 140 },
  shadeTop: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 0,
    height: 150,
    experimental_backgroundImage: `linear-gradient(${SHADE}0.6), ${SHADE}0))`,
  },
  shadeBottom: {
    position: 'absolute',
    left: 0,
    right: 0,
    height: 140,
    experimental_backgroundImage: `linear-gradient(${SHADE}0), ${SHADE}0.6))`,
  },
  topBar: { position: 'absolute', left: 12, right: 12, flexDirection: 'row', justifyContent: 'space-between' },
  topRight: { flexDirection: 'row', gap: 8 },
  circle: {
    width: CIRCLE,
    height: CIRCLE,
    borderRadius: CIRCLE / 2,
    backgroundColor: 'rgba(20,17,19,0.45)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  origin: { position: 'absolute', left: 24, right: 24, gap: 8, alignItems: 'flex-start' },
  originText: { fontFamily: font.semibold, fontSize: 14, lineHeight: 20 },
  onPhotoText: { textShadowColor: 'rgba(0,0,0,0.35)', textShadowRadius: 8, textShadowOffset: { width: 0, height: 1 } },
  namePill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    height: 44,
    paddingLeft: 12,
    paddingRight: 16,
    borderRadius: 22,
    maxWidth: '100%',
  },
  namePillPhoto: {
    backgroundColor: 'rgba(255,255,255,0.14)',
    borderWidth: 1.5,
    borderColor: 'rgba(255,255,255,0.32)',
  },
  namePillFlat: { backgroundColor: color.bg, borderWidth: 1.5, borderColor: color.line },
  nameText: { fontFamily: font.semibold, fontSize: 14, flexShrink: 1 },
  panel: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: color.bg,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
  },
  panelContent: { paddingTop: 18, paddingHorizontal: 24 },
  head: { fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: color.ink, marginBottom: 4 },
  row: {
    minHeight: 60,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  thumb: { width: 40, height: 48, padding: 3, borderRadius: 8, backgroundColor: color.bg, overflow: 'hidden' },
  // Холст 11г: пустое место пунктиром 1.5 цвета подписи.
  thumbDashed: { backgroundColor: 'transparent', borderWidth: 1.5, borderStyle: 'dashed', borderColor: color.muted },
  rowLast: { borderBottomWidth: 0 },
  rowText: { flex: 1, minWidth: 0 },
  rowTitle: { fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: color.ink },
  rowSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  whereRow: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  where: { fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.primaryDeep },
  sheetBg: { backgroundColor: color.surface },
  sheet: { paddingHorizontal: 24, paddingTop: 4, gap: 14 },
  sheetTitle: { fontFamily: font.bold, fontSize: 18, lineHeight: 23, color: color.ink },
  input: {
    minHeight: 52,
    paddingHorizontal: 14,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: color.line,
    backgroundColor: color.bg,
    fontFamily: font.regular,
    fontSize: 16,
    color: color.ink,
  },
  save: { minHeight: 52 },
});
