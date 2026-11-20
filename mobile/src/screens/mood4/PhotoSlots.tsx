/**
 * Три слота фото для мудбордов (холст Mb4Photo, Mb4PhotoFilled): лицо прямо, лицо в повороте, в
 * полный рост. Тап по слоту — галерея или камера (у заполненного — ещё «Удалить»). Загрузка сразу:
 * в слоте своё фото с индикатором, ошибка — словами, без «Нет связи» на всё.
 */
import { useCallback, useState } from 'react';
import { ActivityIndicator, Linking, Pressable, StyleSheet, Text, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { deleteMood4Photo, putMood4Photo } from '../../api/style';
import { Img } from '../../components/ui/Img';
import { haptics } from '../../lib/haptics';
import { type MoodPick, pickMoodPhoto, shootMoodPhoto } from '../../lib/mood4Photo';
import { notifyDialog, showDialog } from '../../store/dialog';
import { useMood4 } from '../../store/mood4';
import { color, font } from '../../theme';
import type { Mood4Slot } from '../../types/style';

const SLOTS: { slot: Mood4Slot; label: string }[] = [
  { slot: 'face1', label: 'Лицо прямо' },
  { slot: 'face2', label: 'Лицо в повороте' },
  { slot: 'body', label: 'В полный рост' },
];
const STROKE = '#b9a5ad';
/** Один и тот же пустой объект: селектор стора с новым `{}` на каждом вызове зациклил бы отрисовку. */
const NO_PHOTOS: Partial<Record<Mood4Slot, string>> = {};

/** Пунктирный силуэт пустого слота (как на холсте): голова с плечами или фигура в рост. */
function SlotIcon({ slot }: { slot: Mood4Slot }) {
  if (slot === 'body') {
    return (
      <View style={styles.icon} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
        <View style={styles.bodyHead} />
        <View style={styles.bodyTorso} />
      </View>
    );
  }
  return (
    <View style={styles.icon} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      <View style={[styles.faceHead, slot === 'face2' && styles.faceTurned]} />
      <View style={styles.faceShoulders} />
    </View>
  );
}

/** Что сказать на отказ загрузки — по коду сервера, иначе честно про сеть. */
function uploadError(e: unknown): { title: string; body: string } {
  if (e instanceof ApiClientError) {
    if (e.code === 'consent_required') {
      return {
        title: 'Фото в мудбордах выключено',
        body: 'Включи «Моё фото в мудбордах» в Профиле, в разделе «Данные и приватность».',
      };
    }
    if (e.code === 'demo_body_photo') return { title: 'В демо-режиме без фото', body: 'Мудборды нарисую по ответам.' };
    if (e.status === 429) return { title: 'Слишком часто', body: 'Попробуй через несколько минут.' };
    if (e.status === 413 || e.status === 422 || e.status === 415) {
      return { title: 'Это фото не загрузится', body: 'Выбери другое: обычный снимок JPEG или PNG.' };
    }
  }
  return { title: 'Фото не дошло', body: 'Интернет медленный или пропал. Попробуй ещё раз.' };
}

async function pickFailed(r: MoodPick): Promise<void> {
  if (r.kind === 'denied') {
    if (r.blocked) {
      const go = await showDialog({
        title: 'Нет доступа к камере',
        body: 'Разреши камеру в настройках телефона или выбери фото из галереи.',
        actions: [
          { id: 'settings', label: 'Открыть настройки' },
          { id: 'cancel', label: 'Отмена', tone: 'cancel' },
        ],
      });
      if (go === 'settings') void Linking.openSettings();
    }
    return;
  }
  if (r.kind === 'too_big') await notifyDialog({ title: 'Фото слишком большое', body: 'Выбери другое.' });
  if (r.kind === 'failed') await notifyDialog({ title: 'Не получилось открыть фото', body: 'Попробуй ещё раз или выбери другое.' });
}

export function PhotoSlots({ height = 140 }: { height?: number }) {
  const photos = useMood4((s) => s.state?.photos ?? NO_PHOTOS);
  const setState = useMood4((s) => s.setState);
  // Своё только что выбранное — сразу в слоте, пока летит и пока ссылка сервера не загрузилась.
  const [local, setLocal] = useState<Partial<Record<Mood4Slot, string>>>({});
  const [busy, setBusy] = useState<Partial<Record<Mood4Slot, boolean>>>({});

  const upload = useCallback(
    async (slot: Mood4Slot, how: 'gallery' | 'camera') => {
      const r = how === 'gallery' ? await pickMoodPhoto() : await shootMoodPhoto();
      if (r.kind !== 'ok') {
        if (r.kind !== 'canceled') await pickFailed(r);
        return;
      }
      setLocal((m) => ({ ...m, [slot]: r.photo.file.uri }));
      setBusy((m) => ({ ...m, [slot]: true }));
      try {
        setState(await putMood4Photo(slot, r.photo.file, r.photo.timeoutMs));
        haptics.arrive();
      } catch (e) {
        setLocal((m) => ({ ...m, [slot]: undefined }));
        haptics.oops();
        await notifyDialog(uploadError(e));
      } finally {
        setBusy((m) => ({ ...m, [slot]: false }));
      }
    },
    [setState],
  );

  const remove = useCallback(
    async (slot: Mood4Slot) => {
      setBusy((m) => ({ ...m, [slot]: true }));
      try {
        setState(await deleteMood4Photo(slot));
        setLocal((m) => ({ ...m, [slot]: undefined }));
      } catch {
        await notifyDialog({ title: 'Не получилось удалить', body: 'Проверь интернет и попробуй ещё раз.' });
      } finally {
        setBusy((m) => ({ ...m, [slot]: false }));
      }
    },
    [setState],
  );

  const open = useCallback(
    async (slot: Mood4Slot, filled: boolean) => {
      const label = SLOTS.find((s) => s.slot === slot)?.label ?? '';
      const id = await showDialog({
        title: label,
        actions: [
          { id: 'gallery', label: 'Выбрать из галереи' },
          { id: 'camera', label: 'Снять камерой', tone: 'cancel' },
          ...(filled ? [{ id: 'remove', label: 'Удалить', tone: 'danger' as const }] : []),
        ],
      });
      if (id === 'gallery' || id === 'camera') await upload(slot, id);
      if (id === 'remove') await remove(slot);
    },
    [remove, upload],
  );

  return (
    <View style={styles.row}>
      {SLOTS.map(({ slot, label }) => {
        const uri = local[slot] ?? photos[slot] ?? null;
        const loading = busy[slot] === true;
        return (
          <Pressable
            key={slot}
            onPress={() => void open(slot, uri != null)}
            disabled={loading}
            accessibilityRole="button"
            accessibilityLabel={`${label}. ${uri ? 'Фото добавлено, заменить или удалить' : 'Добавить фото'}`}
            style={({ pressed }) => [styles.slot, pressed && styles.pressed]}
          >
            <View style={[styles.pic, { height }]}>
              {uri ? (
                <Img uri={uri} style={styles.fill} contentFit="cover" contentPosition="top" />
              ) : (
                <SlotIcon slot={slot} />
              )}
              {loading ? (
                <View style={styles.veil}>
                  <ActivityIndicator color={color.white} />
                </View>
              ) : uri ? (
                <View style={styles.done}>
                  <Text style={styles.doneText}>✓</Text>
                </View>
              ) : (
                <View style={styles.plus}>
                  <Text style={styles.plusText}>+</Text>
                </View>
              )}
            </View>
            <Text style={styles.label}>{label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

/** Сколько слотов заполнено: для «Нарисовать с моими фото». */
export function usePhotoCount(): number {
  const photos = useMood4((s) => s.state?.photos ?? NO_PHOTOS);
  return SLOTS.filter(({ slot }) => photos[slot]).length;
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', gap: 10, marginTop: 18 },
  slot: { flex: 1, gap: 6 },
  pressed: { opacity: 0.7 },
  pic: {
    borderRadius: 16,
    overflow: 'hidden',
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  fill: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  veil: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(39,33,40,0.35)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  done: {
    position: 'absolute',
    right: 6,
    top: 6,
    width: 22,
    height: 22,
    borderRadius: 11,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  doneText: { color: color.white, fontSize: 13, lineHeight: 16 },
  plus: {
    position: 'absolute',
    right: 8,
    bottom: 8,
    width: 26,
    height: 26,
    borderRadius: 13,
    backgroundColor: color.ink,
    alignItems: 'center',
    justifyContent: 'center',
  },
  plusText: { color: color.white, fontSize: 18, lineHeight: 22 },
  label: { fontFamily: font.semibold, fontSize: 13, lineHeight: 17, color: color.ink, textAlign: 'center' },
  icon: { alignItems: 'center' },
  faceHead: { width: 30, height: 38, borderRadius: 15, borderWidth: 2, borderStyle: 'dashed', borderColor: STROKE },
  faceTurned: { width: 26, marginLeft: 6 },
  faceShoulders: {
    width: 44,
    height: 18,
    marginTop: 4,
    borderTopLeftRadius: 22,
    borderTopRightRadius: 22,
    borderWidth: 2,
    borderBottomWidth: 0,
    borderStyle: 'dashed',
    borderColor: STROKE,
  },
  bodyHead: { width: 14, height: 14, borderRadius: 7, borderWidth: 2, borderStyle: 'dashed', borderColor: STROKE },
  bodyTorso: {
    width: 26,
    height: 70,
    marginTop: 3,
    borderTopLeftRadius: 12,
    borderTopRightRadius: 12,
    borderBottomLeftRadius: 6,
    borderBottomRightRadius: 6,
    borderWidth: 2,
    borderStyle: 'dashed',
    borderColor: STROKE,
  },
});
