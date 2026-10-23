/**
 * M10⁰ «Нарисовать с тобой?» (волна 5, `21-wave5-spec.md` 2.5, 6.1; холст `MoodConsent`,
 * `MoodConsentNoPhoto`). Отдельная цель согласия `mood_face`: её фото с лицом уходит в Higgsfield
 * (США). Текст о передаче и галочку «На фото я одна» владелец 22.10 убрал с экрана в политику
 * (отступление от условия гейта legal, риск за владельцем; текст политики правится вместе с
 * юр-доками в конце).
 *
 * Каркас — из приложения, своего нет (владелец 23.10): шапка `Screen` «‹ заголовок», как у профиля
 * и M11; кнопки — `Button`: основная «С моим фото» и обводка «Без фото», как «Подходит / Другое фото»
 * на фото онбординга. Над кнопками — что получится: её фото и пример коллажа без фото. Своего фото
 * нет — основная кнопка бледная, но тап не молчит: открывает добавление фото.
 *
 * `then: 'build'` (по умолчанию) — после решения сборка; `'back'` — переключатель «С моим фото» на
 * M11: решение и назад, рисует следующая сборка.
 */
import { useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { Ionicons } from '@expo/vector-icons';
import { StatusBar } from 'expo-status-bar';
import { Image } from 'expo-image';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getCollage, setMoodFaceConsent } from '../../api/style';
import { getTryOnModel } from '../../api/wardrobe';
import { MOOD, PaletteMist } from '../../components/style/MoodParts';
import { Button } from '../../components/ui/Button';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { ModelPhotoSheet, type ModelPhotoHandle } from '../../components/wardrobe/ModelPhotoSheet';
import { haptics } from '../../lib/haptics';
import { newReqId } from '../../lib/moodCollage';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { useProfile } from '../../store/profile';
import { useStyleTab } from '../../store/styleTab';
import { useToast } from '../../store/toast';
import { font, space } from '../../theme';

type Nav = NativeStackNavigationProp<RootStackParamList>;

/** Пример «без фото»: коллаж Qwen из eval 22.10 — девушка придумана нейросетью, не человек. */
const EXAMPLE = require('../../../assets/mood/collage-example.jpg');

export function MoodConsentScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const params = useRoute<RouteProp<RootStackParamList, 'MoodConsent'>>().params;
  const showToast = useToast((s) => s.show);
  const photoSheet = useRef<ModelPhotoHandle>(null);
  const style = useStyleTab((s) => s.style);
  const palette = (style?.profile?.palette ?? []).map((c) => c.hex);

  const [photo, setPhoto] = useState<string | null | undefined>(undefined);
  const [busy, setBusy] = useState<'allow' | 'without' | null>(null);

  // Её фото — и после «Заменить» / «Добавить фото» (`attempt` растёт).
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    Promise.all([getCollage(), getTryOnModel()])
      .then(([st, model]) => {
        if (alive) setPhoto(st.has_body_photo && model.chosen_preset_id == null ? model.chosen_url : null);
      })
      .catch(() => {
        if (alive) setPhoto(null);
      });
    return () => {
      alive = false;
    };
  }, [attempt]);

  const shown = useRef(false);
  useEffect(() => {
    if (photo === undefined || shown.current) return;
    shown.current = true;
    track('client:mood_consent_shown', { body_ready: photo != null });
  }, [photo]);

  const proceed = () => {
    if (params?.then === 'back') {
      nav.goBack();
      return;
    }
    nav.replace('MoodBuild', {
      trigger: params?.trigger ?? 'first',
      reason: params?.reason ?? null,
      reqId: newReqId(),
    });
  };

  const decide = async (granted: boolean) => {
    setBusy(granted ? 'allow' : 'without');
    haptics.commit();
    try {
      // Свежий профиль — переключателю «Моё фото в коллаже» в настройках.
      useProfile.getState().applyUser(await setMoodFaceConsent(granted, granted, Platform.OS));
      track('client:mood_consent', { choice: granted ? 'allow' : 'without' });
      proceed();
    } catch (e) {
      if (e instanceof ApiClientError && e.code === 'mood_face_demo') {
        // Демо-аккаунт сторов: коллаж рисуется без фото, решение не нужно.
        showToast(e.message);
        proceed();
      } else {
        showToast(e instanceof ApiClientError && e.message ? e.message : 'Не получилось сохранить. Попробуй ещё раз.');
      }
    } finally {
      setBusy(null);
    }
  };

  const addPhoto = () => photoSheet.current?.open();

  return (
    <Screen
      title="Нарисовать с тобой?"
      onBack={() => nav.goBack()}
      background={
        <View style={styles.paper}>
          <PaletteMist palette={palette} />
        </View>
      }
    >
      <StatusBar style="dark" />
      {photo === undefined ? (
        <View style={styles.center}>
          <ActivityIndicator color={MOOD.muted} />
        </View>
      ) : (
        <ScrollView
          contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 16 }]}
          showsVerticalScrollIndicator={false}
        >
          <Text style={styles.lead}>С твоим фото на коллаже будешь ты. Без него нарисую девушку в твоём стиле.</Text>

          {/* Что получится: слева её фото, справа пример без фото. Кнопки — ниже, у большого пальца. */}
          <View style={styles.tiles}>
            <View style={styles.tile}>
              {photo ? (
                <View style={styles.frame}>
                  <Img uri={photo} style={styles.fill} contentFit="cover" contentPosition="top" />
                  <Pressable
                    onPress={addPhoto}
                    hitSlop={10}
                    accessibilityRole="button"
                    accessibilityLabel="Заменить фото"
                    style={styles.swap}
                  >
                    <Text style={styles.swapText}>Заменить</Text>
                  </Pressable>
                </View>
              ) : (
                <Pressable
                  onPress={addPhoto}
                  accessibilityRole="button"
                  accessibilityLabel="Добавить своё фото"
                  style={({ pressed }) => [styles.frame, styles.frameEmpty, pressed && styles.pressed]}
                >
                  <Ionicons name="add" size={28} color={MOOD.muted} />
                  <Text style={styles.emptyTitle}>Добавить фото</Text>
                  <Text style={styles.emptyNote}>Во весь рост, где ты одна</Text>
                </Pressable>
              )}
              <Text style={styles.caption}>Твоё фото</Text>
            </View>
            <View style={styles.tile}>
              <View style={styles.frame}>
                <Image source={EXAMPLE} style={styles.fill} contentFit="cover" accessibilityIgnoresInvertColors />
              </View>
              <Text style={styles.caption}>Пример без фото</Text>
            </View>
          </View>

          <View style={styles.actions}>
            <Button
              label="С моим фото"
              onPress={() => (photo ? void decide(true) : addPhoto())}
              looksDisabled={!photo}
              loading={busy === 'allow'}
              disabled={busy != null}
              accessibilityRole="button"
              accessibilityLabel={photo ? 'Нарисовать с моим фото' : 'С моим фото: сначала добавь фото'}
            />
            <Button
              label="Без фото"
              variant="ghost"
              onPress={() => void decide(false)}
              loading={busy === 'without'}
              disabled={busy != null}
              accessibilityRole="button"
              accessibilityLabel="Нарисовать без моего фото"
            />
          </View>
          <Text style={styles.note}>Передумаешь, поменяешь в профиле.</Text>
        </ScrollView>
      )}
      <ModelPhotoSheet ref={photoSheet} onSaved={() => setAttempt((n) => n + 1)} onBack={() => undefined} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  paper: { ...StyleSheet.absoluteFill, backgroundColor: MOOD.paper },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  scroll: { flexGrow: 1, paddingHorizontal: space.gutter },
  lead: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: MOOD.muted },
  // Плитки растут на свободную высоту; на низком экране — не ниже 230, тогда скролл.
  tiles: { flex: 1, minHeight: 260, marginTop: 18, flexDirection: 'row', gap: 12 },
  tile: { flex: 1, gap: 6 },
  frame: { flex: 1, minHeight: 230, borderRadius: 16, overflow: 'hidden', backgroundColor: '#ece0e5' },
  frameEmpty: {
    backgroundColor: 'transparent',
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: MOOD.dim,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
    gap: 4,
  },
  fill: { width: '100%', height: '100%' },
  swap: {
    position: 'absolute',
    left: 8,
    bottom: 8,
    height: 30,
    paddingHorizontal: 12,
    borderRadius: 15,
    backgroundColor: 'rgba(253,247,249,0.92)',
    justifyContent: 'center',
  },
  swapText: { fontFamily: font.semibold, fontSize: 13, color: MOOD.rose },
  emptyTitle: { marginTop: 2, fontFamily: font.semibold, fontSize: 15, color: MOOD.ink, textAlign: 'center' },
  emptyNote: { fontFamily: font.regular, fontSize: 13, lineHeight: 17, color: MOOD.muted, textAlign: 'center' },
  caption: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: MOOD.muted, textAlign: 'center' },
  actions: { marginTop: 20, gap: 10 },
  note: { marginTop: 12, textAlign: 'center', fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: MOOD.muted },
  pressed: { opacity: 0.88 },
});
