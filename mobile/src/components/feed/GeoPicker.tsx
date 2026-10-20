import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
  BottomSheetTextInput,
  TouchableOpacity,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getCities } from '../../api/geo';
import { updateDistrict } from '../../api/users';
import { useToast } from '../../store/toast';
import { Button } from '../ui/Button';
import { color, font, space } from '../../theme';

interface Props {
  onPicked: (city: string) => void;
  /** §4.2 (ревью 2026-08-28): шторка закрывает карточку — dwell-часы деки должны стоять.
   * present() зовёт родитель прямо на ref модалки, поэтому «открылась» ловим через onChange. */
  onVisibleChange?: (visible: boolean) => void;
  /** Подзаголовок под «Выбери город»; вход 2.0 говорит своё (холст `CityPick`). */
  subtitle?: string;
  /** Вид 2.0 (холст `CityPick`): заголовок Golos, поиск по списку и подсказка под ним. */
  v2?: boolean;
}

/** «Ёлки» и «елки» — один город; регистр не важен. */
function norm(s: string): string {
  return s.toLowerCase().replace(/ё/g, 'е').trim();
}

/** Manual city choice (D-17, top-30 RF). Imperative: the parent holds the ref and calls
 * `ref.present()` on tap. Drag-to-close + backdrop fade + scrollable list. */
export const GeoPicker = forwardRef<BottomSheetModal, Props>(function GeoPicker(
  { onPicked, onVisibleChange, subtitle = 'Покажем вещи в твоём городе.', v2 = false },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  useImperativeHandle(ref, () => sheet.current as BottomSheetModal, []);
  const [cities, setCities] = useState<string[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const showToast = useToast((s) => s.show);

  // Список городов грузится один раз на монтирование. Отдельная ветка отказа обязательна:
  // раньше он падал в `setCities([])`, и человек видел пустую шторку «Выбери город» без единого
  // города и без объяснения — неотличимо от «в приложении нет городов».
  const loadCities = useCallback(() => {
    setFailed(false);
    getCities()
      .then((list) => setCities(list))
      .catch(() => {
        setCities(null);
        setFailed(true);
      });
  }, []);

  useEffect(loadCities, [loadCities]);

  /**
   * Owner-фидбэк 2026-08-22 («выбрала Казань — крутит лоадер и ничего не происходит»): здесь
   * было два бага сразу. Первый — в `api()` не было таймаута, и на плохой сети запрос висел до
   * сдачи ОС; починен в `api/client.ts`. Второй — вот этот `catch`, который молчал: даже когда
   * запрос честно падал, шторка просто оставалась стоять, и человеку нечем было отличить
   * «не сохранилось» от «приложение думает».
   */
  const pick = async (city: string) => {
    setBusy(city);
    try {
      await updateDistrict(city);
      onPicked(city);
      sheet.current?.dismiss();
    } catch (e) {
      const offline = e instanceof ApiClientError && e.status === 0;
      showToast(
        offline
          ? 'Не получилось сохранить город: нет связи. Попробуй ещё раз.'
          : 'Не получилось сохранить город. Попробуй ещё раз.',
      );
    } finally {
      setBusy(null);
    }
  };

  const shown = (cities ?? []).filter((c) => !query || norm(c).includes(norm(query)));

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={['70%']}
      enableDynamicSizing={false}
      topInset={insets.top}
      enablePanDownToClose
      onChange={(index) => onVisibleChange?.(index >= 0)}
      onDismiss={() => {
        setQuery('');
        onVisibleChange?.(false);
      }}
      keyboardBehavior="extend"
      keyboardBlurBehavior="restore"
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={v2 ? styles.sheetBgV2 : styles.sheetBg}
    >
      {/* Pinned header — stays put while the list scrolls (pattern for all sheets). */}
      <View style={styles.header}>
        <Text style={v2 ? styles.titleV2 : styles.title}>Выбери город</Text>
        <Text style={styles.body}>{subtitle}</Text>
        {v2 ? (
          // Холст обещал «Любой город России», но бэк знает только свои 31 город (`geo.py`): поиск
          // честно фильтрует этот список, а промах ведёт к ближайшему.
          <View style={styles.search}>
            <Ionicons name="search" size={20} color={color.muted} />
            <BottomSheetTextInput
              value={query}
              onChangeText={setQuery}
              placeholder="Найти город"
              placeholderTextColor={color.muted}
              style={styles.searchInput}
              autoCorrect={false}
              returnKeyType="search"
              accessibilityLabel="Найти город"
            />
          </View>
        ) : null}
      </View>
      <BottomSheetScrollView
        style={styles.scroll}
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + space.lg }]}
      >
        {failed ? (
          <View style={styles.state}>
            <Text style={styles.stateTitle}>Не удалось загрузить города</Text>
            <Text style={styles.body}>Проверь связь и попробуй ещё раз.</Text>
            <Button label="Повторить" onPress={loadCities} style={styles.retry} />
          </View>
        ) : cities == null ? (
          <View style={styles.state}>
            <ActivityIndicator color={color.primary} />
          </View>
        ) : null}
        {shown.map((c) => (
          // gorhom touchable (not RN Pressable): taps inside BottomSheetScrollView are
          // otherwise swallowed by the sheet's gesture handler on Android → "не реагирует".
          <TouchableOpacity
            key={c}
            style={styles.row}
            onPress={() => pick(c)}
            disabled={busy != null}
            accessibilityRole="button"
          >
            <Text style={v2 ? styles.rowTextV2 : styles.rowText}>{c}</Text>
            {busy === c ? <ActivityIndicator color={color.primary} /> : null}
          </TouchableOpacity>
        ))}
        {v2 && cities ? <Text style={styles.hint}>Твоего города нет? Выбери ближайший.</Text> : null}
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  sheetBg: { backgroundColor: color.bg },
  sheetBgV2: { backgroundColor: color.surface },
  indicator: { backgroundColor: color.line, width: 40 },
  header: { paddingHorizontal: space.gutter, paddingTop: 2, paddingBottom: 10 },
  scroll: { flex: 1 },
  content: { paddingHorizontal: space.gutter },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  titleV2: { fontFamily: font.bold, fontSize: 22, lineHeight: 28, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, color: color.muted, marginTop: 2 },
  search: {
    marginTop: 16,
    height: 48,
    borderRadius: 13,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.surfaceSunk,
    paddingHorizontal: 14,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  searchInput: { flex: 1, height: '100%', fontFamily: font.regular, fontSize: 16, color: color.ink },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 16,
    borderTopWidth: 1,
    borderTopColor: color.line,
  },
  rowText: { fontFamily: font.semibold, fontSize: 17, color: color.ink },
  rowTextV2: { fontFamily: font.regular, fontSize: 16, color: color.ink },
  state: { paddingVertical: space.xl, alignItems: 'center', gap: 6 },
  stateTitle: { fontFamily: font.semibold, fontSize: 17, color: color.ink },
  hint: { marginTop: 14, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  retry: { marginTop: space.sm, alignSelf: 'center', paddingHorizontal: space.lg },
});
