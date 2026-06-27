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
import { color, font, radius, space } from '../../theme';
import type { Category } from '../../types/category';

const MAX_PHOTOS = 5; // mirrors backend Settings.max_photos
const MAX_PHOTO_BYTES = 8 * 1024 * 1024; // mirrors backend Settings.max_photo_bytes
const OK_PHOTO_TYPES = ['image/jpeg', 'image/png']; // backend decodes via Pillow; fail fast on the client

export function UploadItemScreen() {
  const [photos, setPhotos] = useState<PhotoFile[]>([]);
  const [title, setTitle] = useState('');
  const [cats, setCats] = useState<Category[]>([]);
  const [catId, setCatId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [doneTitle, setDoneTitle] = useState<string | null>(null);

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
    const res = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.9 });
    if (res.canceled) return;
    const asset = res.assets[0];
    if (!asset) return;
    const type = asset.mimeType ?? 'image/jpeg';
    if (asset.fileSize != null && asset.fileSize > MAX_PHOTO_BYTES) {
      Alert.alert('Фото слишком большое', 'Каждое фото — до 8 МБ. Выбери другое или сожми.');
      return;
    }
    if (!OK_PHOTO_TYPES.includes(type)) {
      Alert.alert('Не тот формат', 'Подойдут JPG или PNG.');
      return;
    }
    const photo: PhotoFile = { uri: asset.uri, name: asset.fileName ?? 'photo.jpg', type };
    setPhotos((prev) => [...prev, photo].slice(0, MAX_PHOTOS));
  };

  const submit = async () => {
    if (catId == null) return;
    setBusy(true);
    try {
      const item = await createItem({ categoryId: catId, title: title.trim(), photos });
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
          <Button
            label="Добавить ещё"
            variant="ghost"
            onPress={() => {
              setDoneTitle(null);
              setPhotos([]);
              setTitle('');
              setCatId(null);
            }}
          />
        </View>
      </Screen>
    );
  }

  const ready = photos.length > 0 && title.trim().length > 0 && catId != null;
  return (
    <Screen title="Загрузить">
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
          Категорию и баллы определит приложение по фото. Обычно занимает меньше минуты.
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
  cats: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  framing: { fontSize: 14, fontFamily: font.regular, color: color.muted, lineHeight: 20 },
  confirm: { padding: space.gutter, gap: 12, alignItems: 'flex-start' },
  confirmTitle: { fontSize: 20, fontFamily: font.bold, color: color.ink },
});
