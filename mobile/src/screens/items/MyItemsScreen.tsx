import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FlatList, RefreshControl, StyleSheet, Text, View } from 'react-native';

import { getCategories } from '../../api/categories';
import { ApiClientError } from '../../api/client';
import { deleteItem, getMyItems, lowerItemPrice, resubmitItem } from '../../api/items';
import { CategoryPicker } from '../../components/category/CategoryPicker';
import { KidsBackdrop, KidsWordmark } from '../../components/kids/KidsIdentity';
import { LowerPriceSheet } from '../../components/items/LowerPriceSheet';
import { MyItemCard } from '../../components/items/MyItemCard';
import { MyItemSkeleton } from '../../components/items/MyItemSkeleton';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { Segmented } from '../../components/ui/Segmented';
import type { MyItemsTab } from '../../lib/myItemGroups';
import { groupMyItems, ownerActionCount } from '../../lib/myItemGroups';
import { MAX_PHOTOS, pickItemPhotos } from '../../lib/pickItemPhotos';
import type { RootStackParamList } from '../../navigation/types';
import { useDeals } from '../../store/deals';
import { useFeedMode } from '../../store/feedMode';
import { confirmDialog } from '../../store/dialog';
import { anchoredMenu, type MenuAnchor } from '../../store/menu';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import type { Category, CategoryCatalog } from '../../types/category';
import type { Item } from '../../types/item';

export function MyItemsScreen() {
  // B-12: a pushed root screen (from Профиль / the upload done-state), not a tab.
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const [items, setItems] = useState<Item[] | null>(null);
  const [busy, setBusy] = useState(false);
  // B-53: per-card busy — the clarify CTA shows a spinner on ITS card only (and double-taps
  // can't burn a second non-refundable resubmit attempt).
  const [busyItemId, setBusyItemId] = useState<number | null>(null);
  const showToast = useToast((s) => s.show);
  // D-150: снижение цены своей вещи — шторка по пункту меню «Снизить баллы».
  const priceRef = useRef<BottomSheetModal>(null);
  const [priceFor, setPriceFor] = useState<Item | null>(null);
  const [priceBusy, setPriceBusy] = useState(false);
  // D-83 §5.2: айдентика слоя. Список вещей ОБЩИЙ — детское и взрослое лежат вместе, слой красит
  // только хром (§5.4: спрятанная вещь = потерянная вещь).
  const kids = useFeedMode((s) => s.kids);
  // D-44: category catalog (for the picker + resolving the suggested-group label), the open picker
  // target, and the per-item pending pick (select-then-commit — the CTA on the card sends it).
  const [catalog, setCatalog] = useState<CategoryCatalog | null>(null);
  const [catPicker, setCatPicker] = useState<{ item: Item; group: string | null } | null>(null);
  const [pickedCat, setPickedCat] = useState<Record<number, Category>>({});

  const [refreshing, setRefreshing] = useState(false);
  // Владелец 2026-08-03: «все в кучу — отданное, не пройденное модерацией и все такое».
  // Два сегмента, внутри «В работе» — заголовки-группы (см. lib/myItemGroups).
  const [tab, setTab] = useState<MyItemsTab>('work');

  /** Первая загрузка не удалась — честная ошибка, а не «Пока нет вещей». Показать человеку,
   * что его вещей нет, когда они просто не доехали, — самая обидная из всех ложных пустот. */
  const [loadFailed, setLoadFailed] = useState(false);
  const load = useCallback(() => {
    getMyItems()
      .then((list) => {
        setLoadFailed(false);
        setItems(list);
      })
      .catch(() => setItems((prev) => (prev == null ? (setLoadFailed(true), null) : prev)));
  }, []);
  useEffect(load, [load]);

  // #25: pull-to-refresh — statuses change out-of-band (moderation verdict, a deal progressing),
  // so a manual pull is the expected reassurance gesture. Keeps the prior list on a transient fail.
  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      setItems(await getMyItems());
    } catch {
      // keep the current list — a failed refresh shouldn't blank the screen
    } finally {
      setRefreshing(false);
    }
  }, []);
  useEffect(() => {
    getCategories()
      .then(setCatalog)
      .catch(() => undefined);
  }, []);
  // Refresh on focus (statuses change as deals progress).
  useFocusEffect(load);

  // B-39: «Исправить и отправить снова» / «Пересними» → pick fresh photos → resubmit (→ PENDING).
  const onResubmit = useCallback(
    async (item: Item) => {
      const { photos, skippedBig, canceled } = await pickItemPhotos(MAX_PHOTOS);
      if (canceled) return;
      if (!photos.length) {
        showToast(skippedBig ? 'Фото больше 8 МБ, выбери полегче.' : 'Не получилось открыть фото.');
        return;
      }
      setBusyItemId(item.id);
      try {
        await resubmitItem(item.id, { photos });
        showToast('Отправили на повторную проверку.');
        load();
      } catch {
        showToast('Не получилось. Попробуй ещё раз.');
      } finally {
        setBusyItemId(null);
      }
    },
    [showToast, load],
  );

  // B-53: clarify tap-chip / «Другая вещь…» → text-only resubmit (photos untouched); the backend
  // re-runs moderation focused on the named item. Server 422s carry friendly copy (bad label /
  // attempts limit) — surface them as-is.
  const onClarify = useCallback(
    async (item: Item, label: string) => {
      setBusyItemId(item.id);
      try {
        await resubmitItem(item.id, { clarifyLabel: label });
        showToast('Отправили на проверку. Обычно меньше минуты.');
        load();
      } catch (e) {
        showToast(
          e instanceof ApiClientError && e.message ? e.message : 'Не получилось. Попробуй ещё раз.',
        );
      } finally {
        setBusyItemId(null);
      }
    },
    [showToast, load],
  );

  // PR-3: resolve the moderator-suggested ATOMIC (suggested_category_key) against the catalog —
  // powers the one-tap accept («Похоже, это Шорты») + the picker pre-select.
  const suggestedCat = useCallback(
    (item: Item) =>
      item.suggested_category_key
        ? (catalog?.categories.find((c) => c.key === item.suggested_category_key) ?? null)
        : null,
    [catalog],
  );

  // D-44: category-mismatch recovery. «Сменить категорию» opens the shared picker (pre-scrolled to
  // the moderator-suggested group); a pick stages a pending category; the card's CTA commits it.
  // PR-3: with an atomic suggestion the picker pre-scopes to ITS group (suggested_group may be
  // null on the atomic-kind reject) and pre-selects it.
  const onOpenCategoryPicker = useCallback(
    (item: Item) => {
      setCatPicker({ item, group: item.suggested_group ?? suggestedCat(item)?.group_key ?? null });
    },
    [suggestedCat],
  );

  const onCommitCategory = useCallback(
    async (item: Item) => {
      // PR-3 one-tap accept: no explicit pick → commit the moderator-suggested atomic as-is.
      const cat = pickedCat[item.id] ?? suggestedCat(item);
      if (!cat) return;
      setBusyItemId(item.id);
      try {
        await resubmitItem(item.id, { categoryId: cat.id });
        setPickedCat((prev) => {
          const next = { ...prev };
          delete next[item.id];
          return next;
        });
        showToast('Отправили на проверку. Обычно меньше минуты.');
        load();
      } catch (e) {
        showToast(
          e instanceof ApiClientError && e.message ? e.message : 'Не получилось. Попробуй ещё раз.',
        );
      } finally {
        setBusyItemId(null);
      }
    },
    [pickedCat, suggestedCat, showToast, load],
  );

  const groupName = useCallback(
    (key: string | null) => catalog?.groups.find((g) => g.key === key)?.name ?? null,
    [catalog],
  );

  // D-114: «•••» → меню у самой кнопки. Раньше кебаб УДАЛЯЛ одним тапом, хотя иконка обещает
  // выбор — владелец 2026-08-21: «должно вылезать две опции».
  //
  // «Редактировать» не показываем, пока вещь на проверке: бэкенд правку в PENDING отклоняет
  // (вердикт уже считается по этим снимкам), и пункт был бы кнопкой, ведущей в ошибку.
  const onMenu = useCallback(
    async (item: Item, anchor: MenuAnchor) => {
      if (busy) return; // удаление уже в полёте — второе меню поверх него ничего не даст
      const actions = [
        ...(item.status === 'PENDING'
          ? []
          : [{ id: 'edit', label: 'Редактировать', icon: 'create-outline' }]),
        // D-150: цену снижают, только пока вещь в ленте и на неё нет заявок (бэк держит то же
        // правило и ответит 409, если заявка успела прийти). Ниже одного балла нельзя: у вещи за
        // 1 балл пункт не показываем.
        ...(item.status === 'ACTIVE' && (item.price_points ?? 0) > 1
          ? [{ id: 'price', label: 'Снизить баллы', icon: 'pricetag-outline' }]
          : []),
        { id: 'delete', label: 'Убрать вещь', tone: 'danger' as const, icon: 'trash-outline' },
      ];
      const picked = await anchoredMenu({ anchor, actions });
      if (picked === 'edit') {
        nav.navigate('EditItem', { itemId: item.id });
        return;
      }
      if (picked === 'price') {
        setPriceFor(item);
        requestAnimationFrame(() => priceRef.current?.present());
        return;
      }
      if (picked !== 'delete') return;
      const yes = await confirmDialog({
        title: 'Убрать вещь?',
        body: 'Она пропадёт из ленты, и вернуть её будет нельзя. Если кто-то уже просил её, заявка отменится и баллы вернутся.',
        confirmLabel: 'Да, убрать',
      });
      if (!yes) return;
      setBusy(true);
      try {
        await deleteItem(item.id);
        setItems((cur) => (cur ?? []).filter((it) => it.id !== item.id));
        showToast('Вещь убрана.');
      } catch {
        showToast('Не получилось убрать. Попробуй ещё раз.');
      } finally {
        setBusy(false);
      }
    },
    [nav, showToast, busy],
  );

  // B-39: a card already in a deal funnels to «Сделки» (no destructive action here — the deal-cancel
  // flow owns that). Jump the «Избранное» segment (B-35 pattern) + navigate to the tab.
  const onOpenDeals = useCallback(() => {
    useDeals.getState().setFavTab('deals');
    nav.navigate('Tabs', { screen: 'Favorites' });
  }, [nav]);

  // Тот же приём с сентинелом-заголовком, что на «Сделках»: пустые группы не рендерятся, при
  // одной группе заголовков нет вовсе — иначе подпись висела бы над единственным списком.
  const rows = useMemo<(Item | { header: string })[]>(() => {
    const groups = groupMyItems(items ?? [], tab);
    if (groups.length < 2) return groups[0]?.rows ?? [];
    return groups.flatMap((g) => [{ header: g.title }, ...g.rows]);
  }, [items, tab]);

  const segments = useMemo(
    () => [
      { key: 'work' as const, label: 'В работе', badge: ownerActionCount(items ?? []) },
      { key: 'history' as const, label: 'История' },
    ],
    [items],
  );

  const renderItem = useCallback(
    ({ item, index }: { item: Item | { header: string }; index: number }) =>
      'header' in item ? (
        <Text style={[styles.groupHeader, index > 0 && styles.groupHeaderNext]}>{item.header}</Text>
      ) : (
      <MyItemCard
        item={item}
        busy={busyItemId === item.id}
        onResubmit={onResubmit}
        onClarify={onClarify}
        onMenu={onMenu}
        onOpenDeals={onOpenDeals}
        onOpenCategoryPicker={onOpenCategoryPicker}
        onCommitCategory={onCommitCategory}
        pickedCategoryName={pickedCat[item.id]?.name ?? null}
        suggestedGroupName={groupName(item.suggested_group)}
        suggestedCategoryName={suggestedCat(item)?.name ?? null}
      />
    ),
    [
      busyItemId,
      onResubmit,
      onClarify,
      onMenu,
      onOpenDeals,
      onOpenCategoryPicker,
      onCommitCategory,
      pickedCat,
      groupName,
      suggestedCat,
    ],
  );

  return (
    <Screen
      title="Моя одежда"
      onBack={() => nav.goBack()}
      background={<KidsBackdrop active={kids} strength={0.4} />}
      titleAccessory={kids ? <KidsWordmark size={16} /> : null}
    >
      {items === null && loadFailed ? (
        <EmptyState
          title="Не получилось загрузить"
          body="Проверь связь и попробуй ещё раз."
          cta="Повторить"
          onCta={() => {
            setLoadFailed(false); // сброс тут, а не в load(): load зовётся из эффекта
            load();
          }}
        />
      ) : items === null ? (
        <View style={styles.list}>
          <MyItemSkeleton />
          <MyItemSkeleton />
          <MyItemSkeleton />
        </View>
      ) : items.length === 0 ? (
        <EmptyState
          title="Пока нет вещей"
          body="Добавь первую, это быстро. Кто-то рядом скажет спасибо."
          cta="Добавить вещь"
          // B-12: pops back to the tabs and selects «Отдать» (the upload tab).
          onCta={() => nav.navigate('Tabs', { screen: 'Give' })}
        />
      ) : (
        <>
        <View style={styles.segmentWrap}>
          <Segmented options={segments} value={tab} onChange={setTab} />
        </View>
        <FlatList
          data={rows}
          keyExtractor={(it) => ('header' in it ? `h:${it.header}` : String(it.id))}
          renderItem={renderItem}
          ListEmptyComponent={
            <EmptyState
              title={tab === 'history' ? 'Здесь пока пусто' : 'Все вещи в истории'}
              body={
                tab === 'history'
                  ? 'Сюда попадут вещи, которые нашли нового хозяина.'
                  : 'Сейчас ни одна вещь не ждёт твоего участия.'
              }
            />
          }
          contentContainerStyle={styles.list}
          // iOS: инпут уточнения внутри карточки (MyItemCard) не должен нырять под клавиатуру
          automaticallyAdjustKeyboardInsets
          refreshControl={
            <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={color.primary} />
          }
        />
        </>
      )}

      <LowerPriceSheet
        key={priceFor?.id ?? 'none'}
        ref={priceRef}
        item={priceFor}
        busy={priceBusy}
        onSubmit={async (item, price) => {
          setPriceBusy(true);
          try {
            const updated = await lowerItemPrice(item.id, price);
            setItems((cur) => (cur ?? []).map((it) => (it.id === updated.id ? updated : it)));
            priceRef.current?.dismiss();
            showToast('Цена обновлена.');
          } catch (e) {
            showToast(
              e instanceof ApiClientError ? e.message : 'Не получилось сохранить. Попробуй ещё раз.',
            );
            // Заявка могла прийти, пока шторка была открыта: подтягиваем актуальный статус.
            if (e instanceof ApiClientError && e.status === 409) {
              priceRef.current?.dismiss();
              load();
            }
          } finally {
            setPriceBusy(false);
          }
        }}
      />

      <CategoryPicker
        visible={catPicker != null}
        catalog={catalog}
        selectedId={
          catPicker
            ? (pickedCat[catPicker.item.id]?.id ?? suggestedCat(catPicker.item)?.id ?? null)
            : null
        }
        scrollToGroup={catPicker?.group ?? null}
        onSelect={(c) => {
          if (catPicker) setPickedCat((prev) => ({ ...prev, [catPicker.item.id]: c }));
        }}
        onClose={() => setCatPicker(null)}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { padding: space.gutter, gap: 12 },
  segmentWrap: { paddingHorizontal: space.gutter, paddingTop: 4, paddingBottom: 12 },
  // Тонкая подпись группы, а не «бэнд»: тот же вес, что у заголовков на «Сделках».
  groupHeader: { fontFamily: font.medium, fontSize: 13, color: color.muted, paddingBottom: 2 },
  groupHeaderNext: { paddingTop: 10 },
});
