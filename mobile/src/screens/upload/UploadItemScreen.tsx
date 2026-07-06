import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useEffect, useRef, useState } from 'react';
import { Alert, Image, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { getCategories } from '../../api/categories';
import { ApiClientError } from '../../api/client';
import { createItem } from '../../api/items';
import type { PhotoFile } from '../../api/items';
import { updateDistrict } from '../../api/users';
import { GeoPicker } from '../../components/feed/GeoPicker';
// Type-only import (erased at runtime → does NOT load the map module). The component itself is
// required lazily below so Expo Go never imports react-native-yamap-plus (which crashes on import).
import type { PickupPoint } from '../../components/upload/PickupLocationPicker';
import { Button } from '../../components/ui/Button';
import { Chip } from '../../components/ui/Chip';
import { Screen } from '../../components/ui/Screen';
import { cityCenter, resolveCity } from '../../lib/cityCenters';
import { conditionOptions } from '../../lib/itemText';
import { MAPS_ENABLED } from '../../lib/maps';
import { MAX_PHOTOS, pickItemPhotos } from '../../lib/pickItemPhotos';
import type { RootStackParamList } from '../../navigation/types';
import { useProfile } from '../../store/profile';
import { color, font, radius, space } from '../../theme';
import type { Category } from '../../types/category';
import type { ItemCondition } from '../../types/item';

// B-55: lazy — PickupLocationPicker statically imports react-native-yamap-plus, whose barrel
// crashes Expo Go on import. Require it only when maps are enabled (dev-client + key); null in Expo
// Go, where the «Место передачи» row is hidden anyway.
const PickupLocationPicker: typeof import('../../components/upload/PickupLocationPicker').PickupLocationPicker | null =
  MAPS_ENABLED
    ? // eslint-disable-next-line @typescript-eslint/no-require-imports
      require('../../components/upload/PickupLocationPicker').PickupLocationPicker
    : null;

export function UploadItemScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  // B-55: anchor the pickup map on the user's own city (not a hardcoded Moscow) when no pin is set.
  const district = useProfile((s) => s.district);
  const setDistrict = useProfile((s) => s.setDistrict);
  const geoRef = useRef<BottomSheetModal>(null);
  const [photos, setPhotos] = useState<PhotoFile[]>([]);
  const [title, setTitle] = useState('');
  const [cats, setCats] = useState<Category[]>([]);
  const [catId, setCatId] = useState<number | null>(null);
  // B-05: user-declared condition (no default — forces a deliberate choice, UX-1) + optional note.
  const [condition, setCondition] = useState<ItemCondition | null>(null);
  const [note, setNote] = useState('');
  // B-55: optional precise pickup point + the full-screen map picker's visibility.
  const [pin, setPin] = useState<PickupPoint | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [doneTitle, setDoneTitle] = useState<string | null>(null);

  // Reset to a blank form — supports batch decluttering («Добавить ещё вещь»), the core upload
  // journey the UX gate flagged (people empty a wardrobe in one sitting, not one item per session).
  const resetForm = () => {
    setDoneTitle(null);
    setPhotos([]);
    setTitle('');
    setCatId(null);
    setCondition(null);
    setNote('');
    setPin(null);
  };

  useEffect(() => {
    getCategories()
      .then(setCats)
      .catch(() => undefined);
  }, []);

  const pick = async () => {
    const remaining = MAX_PHOTOS - photos.length;
    if (remaining <= 0) {
      Alert.alert('Уже 5 фото', 'Можно прикрепить до 5 фото — этого достаточно.');
      return;
    }
    // B-29 multi-select + HEIC→JPEG encode live in the shared helper (reused by B-39 resubmit).
    const { photos: added, skippedBig, canceled } = await pickItemPhotos(remaining);
    if (canceled) return;
    if (added.length) setPhotos((prev) => [...prev, ...added].slice(0, MAX_PHOTOS));
    if (skippedBig) {
      Alert.alert('Некоторые фото слишком большие', 'Каждое фото — до 8 МБ, крупные пропущены.');
    } else if (!added.length) {
      Alert.alert('Не получилось открыть фото', 'Попробуй другие фото.');
    }
  };

  // The actual publish. Callable straight from «Отдать даром» (user already has a city) or right
  // after the city sheet resolves one. The form is validated by `ready` before either path fires.
  const publish = async () => {
    if (catId == null || condition == null) return;
    setBusy(true);
    try {
      const item = await createItem({
        categoryId: catId,
        title: title.trim(),
        declaredCondition: condition,
        conditionNote: note.trim() || undefined,
        photos,
        pinLat: pin?.lat,
        pinLon: pin?.lon,
      });
      setDoneTitle(item.title);
    } catch (e) {
      // Backend rejects publishing if the user never agreed to trans-border photo moderation.
      // Grant is normally given at registration; explain how to fix it if it ever fires here.
      if (e instanceof ApiClientError && e.code === 'trans_border_consent_required') {
        Alert.alert(
          'Нужно согласие на проверку фото',
          'Фото вещей проверяет автоматический сервис модерации, и данные могут обрабатываться за рубежом. Включи это согласие в настройках профиля, чтобы публиковать вещи.',
        );
      } else if (e instanceof ApiClientError && e.code === 'geo_consent_required') {
        // The pin is optional — drop it and let the user publish with a city-level location instead.
        setPin(null);
        Alert.alert(
          'Нужно согласие на геолокацию',
          'Чтобы отметить место на карте, включи согласие на геолокацию в настройках. Пока опубликуем вещь без точки — она привяжется к твоему городу.',
        );
      } else {
        Alert.alert('Не получилось загрузить', e instanceof Error ? e.message : 'Попробуй ещё раз.');
      }
    } finally {
      setBusy(false);
    }
  };

  // B-55 (owner-directed): giving needs a city — the item inherits it, and without one it lands in
  // no feed. If the user has no city yet: derive it from the map pin they dropped (its city becomes
  // theirs), else open the city sheet and publish once they pick. The feed gates on a city too.
  const submit = async () => {
    if (catId == null || condition == null) return;
    if (district == null) {
      const derived = pin ? resolveCity(pin.lat, pin.lon) : null;
      if (derived != null) {
        try {
          await updateDistrict(derived);
          setDistrict(derived);
        } catch {
          geoRef.current?.present();
          return;
        }
      } else {
        geoRef.current?.present(); // no city + no usable pin → pick one, then publish
        return;
      }
    }
    await publish();
  };

  if (doneTitle) {
    return (
      <Screen title="Готово">
        <View style={styles.confirm}>
          <Chip label="Проверяем" bg={color.surfaceSunk} fg={color.muted} />
          <Text style={styles.confirmTitle}>{doneTitle}</Text>
          <Text style={styles.framing}>Обычно меньше минуты. Статус обновится в «Мои вещи».</Text>
          <View style={styles.confirmActions}>
            {/* Primary = keep going: batch-upload momentum. «Мои вещи» drills in (push, ‹ back),
                and the tab resets underneath so coming back shows a fresh form, not stale «Готово». */}
            <Button label="Добавить ещё вещь" onPress={resetForm} style={styles.confirmBtn} />
            <Button
              label="Мои вещи"
              variant="ghost"
              onPress={() => {
                nav.navigate('MyItems');
                resetForm();
              }}
              style={styles.confirmBtn}
            />
          </View>
        </View>
      </Screen>
    );
  }

  const ready =
    photos.length > 0 && title.trim().length > 0 && catId != null && condition != null;
  return (
    <Screen title="Отдать вещь">
      <ScrollView contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
        {photos.length === 0 ? (
          <Pressable onPress={pick} style={styles.drop}>
            <View style={styles.dropPlus}>
              <View style={styles.plusH} />
              <View style={styles.plusV} />
            </View>
            <Text style={styles.dropTitle}>Добавить фото</Text>
            <Text style={styles.hint}>до 5 фото, каждое до 8 МБ</Text>
          </Pressable>
        ) : (
          <>
            <View style={styles.thumbs}>
              {photos.map((p) => (
                <Image key={p.uri} source={{ uri: p.uri }} style={styles.thumb} />
              ))}
              {photos.length < 5 ? (
                <Pressable onPress={pick} style={styles.addTile}>
                  <View style={styles.plusH} />
                  <View style={styles.plusV} />
                </Pressable>
              ) : null}
            </View>
            <Text style={styles.hint}>{photos.length} из 5 · до 8 МБ каждое</Text>
          </>
        )}

        {/* B-34: «Название» first — «назови → опиши» (ux gate). Own labelled section, kept distinct
            from the condition note below (B-21: they used to read as unlabeled twins). */}
        <Text style={styles.label}>Название</Text>
        <TextInput
          style={styles.input}
          placeholder="Например: джинсы Zara, тёмно-синие"
          placeholderTextColor={color.muted}
          value={title}
          onChangeText={setTitle}
          maxLength={60}
        />

        {/* B-05/B-34: condition after the title; the note stays glued directly under it. Photos
            remain visible above (ScrollView), so condition is still judged while the image is fresh
            (UX-2). Always-visible criteria, no default selection. */}
        <Text style={styles.label}>Состояние</Text>
        <View style={styles.conditions}>
          {conditionOptions.map((opt) => {
            const selected = condition === opt.value;
            return (
              <Pressable
                key={opt.value}
                onPress={() => setCondition(opt.value)}
                style={[styles.condRow, selected ? styles.condRowOn : null]}
                accessibilityRole="radio"
                accessibilityState={{ selected }}
              >
                <View style={[styles.radio, selected ? styles.radioOn : null]}>
                  {selected ? <View style={styles.radioDot} /> : null}
                </View>
                <View style={styles.condTextWrap}>
                  <Text style={[styles.condTitle, selected ? styles.condTitleOn : null]}>
                    {opt.title}
                  </Text>
                  <Text style={styles.condHint}>{opt.hint}</Text>
                </View>
              </Pressable>
            );
          })}
        </View>
        {/* Optional note — a sub-field of «Состояние», directly under the criteria (kept glued).
            B-28: dropped the «(необязательно)» suffix — it overflowed the input + ellipsised. */}
        <TextInput
          style={styles.input}
          placeholder="Добавить заметку о состоянии"
          placeholderTextColor={color.muted}
          value={note}
          onChangeText={setNote}
          maxLength={80}
        />

        <Text style={styles.label}>Категория</Text>
        <View style={styles.cats}>
          {cats.map((c) => (
            <Pressable key={c.id} onPress={() => setCatId(c.id)}>
              <Chip
                label={c.name}
                bg={catId === c.id ? color.primaryDeep : color.surfaceSunk}
                fg={catId === c.id ? color.onAccent : color.muted}
              />
            </Pressable>
          ))}
        </View>

        {/* B-55: optional pickup point. Hidden until the Yandex MapKit key is configured (Expo Go
            has no native map). Label is «Место передачи», never «адрес» — we never show an address. */}
        {MAPS_ENABLED ? (
          <>
            <Text style={styles.label}>Место передачи</Text>
            <Pressable
              style={styles.geoRow}
              onPress={() => setPickerOpen(true)}
              accessibilityRole="button"
            >
              <View style={styles.geoIcon}>
                <Ionicons
                  name={pin ? 'location' : 'location-outline'}
                  size={20}
                  color={color.giveDeep}
                />
              </View>
              <View style={styles.geoLabel}>
                <Text style={styles.geoTitle}>{pin ? 'Место отмечено' : 'Указать на карте'}</Text>
                <Text style={styles.geoSub}>
                  {pin
                    ? 'Другие увидят примерную зону, не адрес'
                    : 'По желанию · покажем район, не точку'}
                </Text>
              </View>
              {pin ? (
                <Pressable
                  onPress={() => setPin(null)}
                  hitSlop={10}
                  accessibilityRole="button"
                  accessibilityLabel="Убрать место передачи"
                >
                  <Ionicons name="close-circle" size={24} color={color.muted} />
                </Pressable>
              ) : (
                <Ionicons name="chevron-forward" size={20} color={color.muted} />
              )}
            </Pressable>
          </>
        ) : null}

        <Text style={styles.framing}>
          Категорию и баллы посчитает приложение по фото — оно же перепроверит состояние. Обычно
          меньше минуты.
        </Text>
        <Button label="Отдать даром" onPress={submit} disabled={!ready} loading={busy} />
      </ScrollView>
      {PickupLocationPicker ? (
        <PickupLocationPicker
          visible={pickerOpen}
          initial={pin ?? cityCenter(district)}
          onCancel={() => setPickerOpen(false)}
          onConfirm={(p) => {
            setPin(p);
            setPickerOpen(false);
          }}
        />
      ) : null}
      {/* B-55: shown only when a city-less user hits «Отдать даром» without a pin. GeoPicker persists
          the choice (updateDistrict) itself; we mirror it locally and publish immediately after. */}
      <GeoPicker
        ref={geoRef}
        onPicked={(c) => {
          setDistrict(c);
          void publish();
        }}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  scroll: { padding: space.gutter, gap: 14 },
  drop: {
    minHeight: 168,
    borderRadius: radius.lg,
    borderWidth: 2,
    borderColor: color.primarySoft,
    borderStyle: 'dashed',
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    paddingHorizontal: 24,
  },
  dropPlus: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 2,
  },
  dropTitle: { fontSize: 16, fontFamily: font.semibold, color: color.ink },
  plusH: { position: 'absolute', width: 16, height: 2.5, borderRadius: 2, backgroundColor: color.accentDeep },
  plusV: { position: 'absolute', width: 2.5, height: 16, borderRadius: 2, backgroundColor: color.accentDeep },
  thumbs: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, alignItems: 'center' },
  thumb: { width: 88, height: 88, borderRadius: radius.lg },
  addTile: {
    width: 88,
    height: 88,
    borderRadius: radius.lg,
    borderWidth: 2,
    borderColor: color.primarySoft,
    borderStyle: 'dashed',
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  hint: { fontSize: 13, fontFamily: font.regular, color: color.muted },
  input: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
    fontSize: 16,
    fontFamily: font.regular,
    letterSpacing: 0, // RN iOS: a custom fontFamily without explicit letterSpacing bloats the placeholder tracking
    color: color.ink,
  },
  label: { fontSize: 14, fontFamily: font.semibold, color: color.ink },
  conditions: { gap: 8 },
  condRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 56,
    paddingVertical: 10,
    paddingHorizontal: 14,
    borderRadius: radius.md,
    borderWidth: 1.5,
    borderColor: color.line,
    backgroundColor: color.surface,
  },
  condRowOn: { borderColor: color.accentDeep, backgroundColor: color.accentTint },
  radio: {
    width: 22,
    height: 22,
    borderRadius: 11,
    borderWidth: 2,
    borderColor: color.primarySoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  radioOn: { borderColor: color.accentDeep },
  radioDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: color.accentDeep },
  condTextWrap: { flex: 1 },
  condTitle: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  condTitleOn: { color: color.accentDeep },
  condHint: { fontFamily: font.regular, fontSize: 13, color: color.muted, marginTop: 1, lineHeight: 17 },
  cats: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  // B-55 pickup row — give-green side (part of the «отдаю» flow), mirrors the tap-through row idiom.
  geoRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 56,
    paddingVertical: 10,
    paddingHorizontal: 14,
    borderRadius: radius.md,
    backgroundColor: color.giveTint,
  },
  geoIcon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surface,
  },
  geoLabel: { flex: 1, gap: 2 },
  geoTitle: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  geoSub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  framing: { fontSize: 14, fontFamily: font.regular, color: color.muted, lineHeight: 20, marginTop: 2 },
  confirm: { padding: space.gutter, gap: 12, alignItems: 'flex-start' },
  confirmTitle: { fontSize: 20, fontFamily: font.bold, color: color.ink },
  confirmActions: { alignSelf: 'stretch', gap: 10, marginTop: 8 },
  confirmBtn: { alignSelf: 'stretch' },
});
