import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';
import { useEffect, useState } from 'react';
import { Alert, Image, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { getCategories } from '../../api/categories';
import { ApiClientError } from '../../api/client';
import { createItem } from '../../api/items';
import type { PhotoFile } from '../../api/items';
import { Button } from '../../components/ui/Button';
import { Chip } from '../../components/ui/Chip';
import { Screen } from '../../components/ui/Screen';
import { conditionOptions } from '../../lib/itemText';
import type { RootStackParamList } from '../../navigation/types';
import { color, font, radius, space } from '../../theme';
import type { Category } from '../../types/category';
import type { ItemCondition } from '../../types/item';

const MAX_PHOTOS = 5; // mirrors backend Settings.max_photos
const MAX_PHOTO_BYTES = 8 * 1024 * 1024; // mirrors backend Settings.max_photo_bytes
const RESIZE_OVER = 1600; // re-encode resizes only if wider than this (backend re-caps to 1200)

export function UploadItemScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const [photos, setPhotos] = useState<PhotoFile[]>([]);
  const [title, setTitle] = useState('');
  const [cats, setCats] = useState<Category[]>([]);
  const [catId, setCatId] = useState<number | null>(null);
  // B-05: user-declared condition (no default — forces a deliberate choice, UX-1) + optional note.
  const [condition, setCondition] = useState<ItemCondition | null>(null);
  const [note, setNote] = useState('');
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
  };

  useEffect(() => {
    getCategories()
      .then(setCats)
      .catch(() => undefined);
  }, []);

  const pick = async () => {
    if (photos.length >= MAX_PHOTOS) {
      Alert.alert('Уже 5 фото', 'Можно прикрепить до 5 фото — этого достаточно.');
      return;
    }
    const res = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 1 });
    if (res.canceled) return;
    const asset = res.assets[0];
    if (!asset) return;
    if (asset.fileSize != null && asset.fileSize > MAX_PHOTO_BYTES) {
      Alert.alert('Фото слишком большое', 'Каждое фото — до 8 МБ. Выбери другое или сожми.');
      return;
    }
    try {
      // Re-encode to a clean JPEG file:// (same path as the avatar): handles iOS HEIC → JPEG and
      // guarantees a real file part for the upload. Resize down only if very large.
      const ctx = ImageManipulator.manipulate(asset.uri);
      if (asset.width && asset.width > RESIZE_OVER) ctx.resize({ width: RESIZE_OVER });
      const rendered = await ctx.renderAsync();
      const saved = await rendered.saveAsync({ compress: 0.85, format: SaveFormat.JPEG });
      const photo: PhotoFile = { uri: saved.uri, name: 'photo.jpg', type: 'image/jpeg' };
      setPhotos((prev) => [...prev, photo].slice(0, MAX_PHOTOS));
    } catch {
      Alert.alert('Не получилось открыть фото', 'Попробуй другое фото.');
    }
  };

  const submit = async () => {
    if (catId == null || condition == null) return;
    setBusy(true);
    try {
      const item = await createItem({
        categoryId: catId,
        title: title.trim(),
        declaredCondition: condition,
        conditionNote: note.trim() || undefined,
        photos,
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
      } else {
        Alert.alert('Не получилось загрузить', e instanceof Error ? e.message : 'Попробуй ещё раз.');
      }
    } finally {
      setBusy(false);
    }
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

        {/* B-05: condition right after the photo — easiest to judge while the image is fresh
            (UX-2 temporal contiguity). Always-visible criteria, no default selection. */}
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
        {/* Optional note — a sub-field of «Состояние» (its placeholder says so); sits directly under
            the criteria while the image is fresh. B-21: was an unlabeled twin of «Название». */}
        <TextInput
          style={styles.input}
          placeholder="Добавить заметку о состоянии (необязательно)"
          placeholderTextColor={color.muted}
          value={note}
          onChangeText={setNote}
          maxLength={80}
        />

        {/* B-21: «Название» was an unlabeled input adjacent to the condition note → unclear role.
            Own labelled section now, same input style, so the two fields read as distinct. */}
        <Text style={styles.label}>Название</Text>
        <TextInput
          style={styles.input}
          placeholder="Например: джинсы Zara, тёмно-синие"
          placeholderTextColor={color.muted}
          value={title}
          onChangeText={setTitle}
          maxLength={60}
        />

        <Text style={styles.label}>Категория</Text>
        <View style={styles.cats}>
          {cats.map((c) => (
            <Pressable key={c.id} onPress={() => setCatId(c.id)}>
              <Chip
                label={c.name}
                bg={catId === c.id ? color.accent : color.surfaceSunk}
                fg={catId === c.id ? color.onAccent : color.muted}
              />
            </Pressable>
          ))}
        </View>

        <Text style={styles.framing}>
          Категорию и баллы посчитает приложение по фото — оно же перепроверит состояние. Обычно
          меньше минуты.
        </Text>
        <Button label="Отдать даром" onPress={submit} disabled={!ready} loading={busy} />
      </ScrollView>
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
  framing: { fontSize: 14, fontFamily: font.regular, color: color.muted, lineHeight: 20, marginTop: 2 },
  confirm: { padding: space.gutter, gap: 12, alignItems: 'flex-start' },
  confirmTitle: { fontSize: 20, fontFamily: font.bold, color: color.ink },
  confirmActions: { alignSelf: 'stretch', gap: 10, marginTop: 8 },
  confirmBtn: { alignSelf: 'stretch' },
});
