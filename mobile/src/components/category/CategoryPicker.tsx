import { Ionicons } from '@expo/vector-icons';
import { useMemo, useState } from 'react';
import {
  ActivityIndicator,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, radius, space } from '../../theme';
import type { Category, CategoryCatalog } from '../../types/category';

interface Props {
  visible: boolean;
  catalog: CategoryCatalog | null;
  selectedId?: number | null;
  /** D-44: open straight into this type-group on show (category-mismatch recovery). */
  scrollToGroup?: string | null;
  /** D-83: ДОМАШНЯЯ группа слоя. Отличается от `scrollToGroup` поведением «назад»: из неё назад
   * НЕКУДА — пикер закрывается (✕), а не вываливает список всех групп. Список групп в этом
   * режиме недостижим намеренно (owner 2026-08-06): слой так слой. Категория из другого слоя
   * всё ещё находится поиском — он ищет по всему каталогу. */
  rootGroup?: string | null;
  onSelect: (category: Category) => void;
  onClose: () => void;
}

const norm = (s: string) => s.trim().toLowerCase();

/**
 * D-44 category picker — TWO-STEP, editorial/lookbook treatment (owner-chosen). A full-screen
 * browser over the ~40 atomic categories in 10 type-groups. Screen 1 = the 10 groups set as LARGE
 * display-type rows (no icons, no tiles — typography carries it); tap a group → screen 2 = that
 * group's atomics (short, no endless scroll). The search field always short-circuits to a flat
 * cross-group result. Full-screen Modal (not a bottom sheet — avoids the B-13/B-55 gesture-bug
 * class). Tapping any item selects + closes (the commit is publish/resubmit).
 */
export function CategoryPicker({
  visible,
  catalog,
  selectedId,
  scrollToGroup,
  rootGroup,
  onSelect,
  onClose,
}: Props) {
  const insets = useSafeAreaInsets();
  const [query, setQuery] = useState('');
  // `undefined` = пользователь ещё не переключал группу сам → показываем вычисленную.
  const [picked, setPicked] = useState<string | null | undefined>(undefined);
  // Сброс при ОТКРЫТИИ считается на рендере, а не в `onShow`. Раньше был `onShow`, и он
  // прилетал уже ПОСЛЕ первого кадра: пикер успевал показать список всех групп и только потом
  // прыгал в нужную — то самое «моргнул на взрослых и переключился на детские».
  const [wasVisible, setWasVisible] = useState(visible);
  if (visible !== wasVisible) {
    setWasVisible(visible);
    if (visible) {
      setQuery('');
      setPicked(undefined);
    }
  }

  const byGroup = useMemo(() => {
    const map = new Map<string, Category[]>();
    for (const c of catalog?.categories ?? []) {
      const arr = map.get(c.group_key);
      if (arr) arr.push(c);
      else map.set(c.group_key, [c]);
    }
    return map; // categories arrive pre-sorted by sort_order
  }, [catalog]);

  const q = norm(query);
  const searchResults = useMemo(() => {
    if (!q || !catalog) return [];
    const groupName = new Map(catalog.groups.map((g) => [g.key, g.name]));
    return catalog.categories.filter(
      (c) => norm(c.name).includes(q) || norm(groupName.get(c.group_key) ?? '').includes(q),
    );
  }, [q, catalog]);

  // Куда открыться: явная подсказка D-44 → группа уже выбранной категории (чтобы галочка была
  // видна) → домашняя группа слоя. Считается на рендере, поэтому первый же кадр правильный.
  const selectedGroup =
    selectedId != null
      ? (catalog?.categories.find((c) => c.id === selectedId)?.group_key ?? null)
      : null;
  const activeGroup =
    picked !== undefined ? picked : (scrollToGroup ?? selectedGroup ?? rootGroup ?? null);

  const groupLabel = catalog?.groups.find((g) => g.key === activeGroup)?.name ?? 'Категория';
  const inGroup = activeGroup != null && q.length === 0;
  const searching = q.length > 0;
  const kidsCopy = rootGroup === 'KIDS';
  // Из домашней группы слоя назад НЕКУДА: она и есть корень, кнопка слева — закрытие (✕).
  // Раньше «назад» отсюда высыпал список всех групп, и слой выглядел дырявым. Обычная группа
  // (без `rootGroup`) ведёт себя как прежде: ‹ возвращает к списку групп.
  const atLayerRoot = rootGroup != null && activeGroup === rootGroup;
  const leftIsBack = inGroup && !atLayerRoot;
  const onLeft = () => (leftIsBack ? setPicked(null) : onClose());

  const select = (c: Category) => {
    onSelect(c);
    onClose();
  };

  // Atomic row (step 2 + search): clean text + hairline divider, no boxes/icons.
  const renderRow = (c: Category) => {
    const on = c.id === selectedId;
    return (
      <Pressable
        key={c.id}
        onPress={() => select(c)}
        style={({ pressed }) => [styles.row, pressed ? styles.pressed : null]}
        accessibilityRole="button"
        accessibilityState={{ selected: on }}
        accessibilityLabel={c.name}
      >
        <Text style={[styles.rowText, on ? styles.rowTextOn : null]}>{c.name}</Text>
        {on ? <Ionicons name="checkmark" size={20} color={color.accentDeep} /> : null}
      </Pressable>
    );
  };

  return (
    <Modal
      visible={visible}
      animationType="slide"
      presentationStyle="fullScreen"
      onRequestClose={onClose}
    >
      <View style={styles.root}>
        <View style={[styles.topBar, { paddingTop: insets.top + space.sm }]}>
          <Pressable
            onPress={onLeft}
            hitSlop={10}
            style={styles.iconBtn}
            accessibilityRole="button"
            accessibilityLabel={leftIsBack ? 'Назад' : 'Закрыть'}
          >
            <Ionicons name={leftIsBack ? 'chevron-back' : 'close'} size={22} color={color.ink} />
          </Pressable>
          <Text style={styles.title} numberOfLines={1}>
            {inGroup ? groupLabel : 'Категория'}
          </Text>
          <View style={styles.iconBtn} />
        </View>

        <View style={styles.searchWrap}>
          <Ionicons name="search" size={18} color={color.muted} />
          <TextInput
            style={styles.search}
            value={query}
            onChangeText={setQuery}
            placeholder={kidsCopy ? 'Найди: комбинезон, конструктор…' : 'Найди: джинсы, платье…'}
            placeholderTextColor={color.muted}
            autoCorrect={false}
            returnKeyType="search"
            accessibilityLabel="Поиск категории"
          />
          {query.length > 0 ? (
            <Pressable onPress={() => setQuery('')} hitSlop={10} accessibilityLabel="Очистить">
              <Ionicons name="close-circle" size={18} color={color.muted} />
            </Pressable>
          ) : null}
        </View>

        {catalog == null ? (
          <View style={styles.center}>
            <ActivityIndicator color={color.primary} />
          </View>
        ) : searching ? (
          searchResults.length === 0 ? (
            <View style={styles.center}>
              <Text style={styles.emptyTitle}>Ничего не нашлось</Text>
              <Text style={styles.emptyBody}>
                {kidsCopy
                  ? 'Попробуй другое слово — например «кофта» или «кубики».'
                  : 'Попробуй другое слово — например «куртка» или «сумка».'}
              </Text>
            </View>
          ) : (
            <ScrollView
              contentContainerStyle={{ paddingBottom: insets.bottom + space.lg }}
              keyboardShouldPersistTaps="handled"
              automaticallyAdjustKeyboardInsets
            >
              {searchResults.map(renderRow)}
            </ScrollView>
          )
        ) : inGroup ? (
          <ScrollView
            contentContainerStyle={{ paddingBottom: insets.bottom + space.lg }}
            keyboardShouldPersistTaps="handled"
            automaticallyAdjustKeyboardInsets
          >
            {(byGroup.get(activeGroup) ?? []).map(renderRow)}
          </ScrollView>
        ) : (
          <ScrollView
            contentContainerStyle={{ paddingBottom: insets.bottom + space.xl }}
            keyboardShouldPersistTaps="handled"
            automaticallyAdjustKeyboardInsets
          >
            {catalog.groups.map((g) => (
              <Pressable
                key={g.key}
                onPress={() => setPicked(g.key)}
                style={({ pressed }) => [styles.groupRow, pressed ? styles.pressed : null]}
                accessibilityRole="button"
                accessibilityLabel={g.name}
              >
                <Text style={styles.groupName} numberOfLines={1} adjustsFontSizeToFit>
                  {g.name}
                </Text>
                <Ionicons name="arrow-forward" size={20} color={color.muted} />
              </Pressable>
            ))}
          </ScrollView>
        )}
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: space.gutter,
    paddingBottom: space.sm,
  },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  title: { flex: 1, textAlign: 'center', fontFamily: font.semibold, fontSize: 17, color: color.ink },
  searchWrap: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    marginHorizontal: space.gutter,
    marginBottom: space.sm,
    paddingHorizontal: 14,
    height: 46,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  search: { flex: 1, fontFamily: font.regular, fontSize: 16, color: color.ink, padding: 0 },
  center: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: 8,
  },
  emptyTitle: { fontFamily: font.semibold, fontSize: 17, color: color.ink },
  emptyBody: {
    fontFamily: font.regular,
    fontSize: 14,
    lineHeight: 20,
    color: color.muted,
    textAlign: 'center',
  },
  pressed: { opacity: 0.55 },
  // The 10 groups — large display type, hairline divider, plenty of air (lookbook).
  groupRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
    marginHorizontal: space.gutter,
    paddingVertical: 20,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  groupName: {
    flex: 1,
    fontFamily: font.display,
    fontSize: 22,
    letterSpacing: -0.6,
    color: color.ink,
  },
  // Atomic rows (step 2 + search) — text-forward, hairline divider, no boxes.
  row: {
    minHeight: 54,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
    marginHorizontal: space.gutter,
    paddingVertical: 15,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  rowText: { flex: 1, fontFamily: font.medium, fontSize: 17, color: color.ink },
  rowTextOn: { fontFamily: font.semibold, color: color.accentDeep },
});
