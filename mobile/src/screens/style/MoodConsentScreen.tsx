/**
 * M10⁰ «Нарисовать с тобой?» (волна 5, `21-wave5-spec.md` 2.5, 6.1; холст `MoodConsent`,
 * `MoodConsentNoPhoto`). Отдельная цель согласия `mood_face`: её фото с лицом уходит в Higgsfield
 * (США). На экране — фото, которое уйдёт, «Заменить» и две кнопки одного вида: «Отправить с моим
 * фото» (заблокирована, пока фото нет) и «Отправить без фото». Текст о передаче и галочку «На фото
 * я одна» владелец 22.10 убрал с экрана в политику (отступление от условия гейта legal, риск за
 * владельцем; текст политики правится вместе с юр-доками в конце).
 *
 * `then: 'build'` (по умолчанию) — после решения сборка; `'back'` — переключатель «С моим фото» на
 * M11: решение и назад, рисует следующая сборка.
 */
import { useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { Ionicons } from '@expo/vector-icons';
import { StatusBar } from 'expo-status-bar';
import { Image } from 'expo-image';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ActivityIndicator, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeIn, ReduceMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getCollage, setMoodFaceConsent } from '../../api/style';
import { getTryOnModel } from '../../api/wardrobe';
import { MOOD } from '../../components/style/MoodParts';
import { Img } from '../../components/ui/Img';
import { ModelPhotoSheet, type ModelPhotoHandle } from '../../components/wardrobe/ModelPhotoSheet';
import { haptics } from '../../lib/haptics';
import { newReqId } from '../../lib/moodCollage';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { font } from '../../theme';

type Nav = NativeStackNavigationProp<RootStackParamList>;

/** Пример «без фото»: коллаж Qwen из eval 22.10 — девушка придумана нейросетью, не человек. */
const EXAMPLE = require('../../../assets/mood/collage-example.jpg');

export function MoodConsentScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const params = useRoute<RouteProp<RootStackParamList, 'MoodConsent'>>().params;
  const showToast = useToast((s) => s.show);
  const photoSheet = useRef<ModelPhotoHandle>(null);

  const [photo, setPhoto] = useState<string | null | undefined>(undefined);
  const [busy, setBusy] = useState<'allow' | 'without' | null>(null);

  // Её фото — и после «Заменить» / «Добавить своё фото» (`attempt` растёт).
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

  if (photo === undefined) {
    return (
      <View style={[styles.root, styles.center]}>
        <ActivityIndicator color={MOOD.muted} />
      </View>
    );
  }

  return (
    <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
      <StatusBar style="dark" />
      <View style={styles.header}>
        <Pressable onPress={() => nav.goBack()} hitSlop={8} accessibilityRole="button" accessibilityLabel="Назад" style={styles.back}>
          <Ionicons name="chevron-back" size={24} color={MOOD.ink} />
        </Pressable>
      </View>
      <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
        <Text style={styles.title} accessibilityRole="header">
          Нарисовать с тобой?
        </Text>
        <Text style={styles.lead}>С твоим фото на коллаже будешь ты. Без него нарисую девушку в твоём стиле.</Text>

        {/* Выбор и есть содержимое экрана: две равные плитки-кнопки на всю высоту, подписи-кнопки
            внизу, у большого пальца. Каждая плитка показывает, что получится. */}
        <View style={styles.choices}>
          <Choice
            index={0}
            label="С моим фото"
            a11y={photo ? 'Нарисовать с моим фото' : 'Добавить своё фото'}
            locked={!photo}
            loading={busy === 'allow'}
            disabled={busy != null}
            onPress={() => (photo ? void decide(true) : photoSheet.current?.open())}
          >
            {photo ? (
              <>
                <Img uri={photo} style={styles.fill} contentFit="cover" contentPosition="top" />
                <Pressable
                  onPress={() => photoSheet.current?.open()}
                  hitSlop={10}
                  accessibilityRole="button"
                  accessibilityLabel="Заменить фото"
                  style={styles.swap}
                >
                  <Text style={styles.swapText}>Заменить</Text>
                </Pressable>
              </>
            ) : (
              <View style={styles.empty}>
                <Ionicons name="add" size={28} color={MOOD.muted} />
                <Text style={styles.emptyTitle}>Добавить фото</Text>
                <Text style={styles.emptyNote}>Во весь рост, где ты одна</Text>
              </View>
            )}
          </Choice>
          <Choice
            index={1}
            label="Без фото"
            a11y="Нарисовать без моего фото"
            loading={busy === 'without'}
            disabled={busy != null}
            onPress={() => void decide(false)}
          >
            <Image source={EXAMPLE} style={styles.fill} contentFit="cover" accessibilityIgnoresInvertColors />
          </Choice>
        </View>
      </ScrollView>

      <Text style={styles.note}>Передумаешь, поменяешь в профиле.</Text>
      <ModelPhotoSheet ref={photoSheet} onSaved={() => setAttempt((n) => n + 1)} onBack={() => undefined} />
    </View>
  );
}

/** Плитка выбора: картинка 2:3 и подпись-кнопка под ней. Обе плитки одного веса — к фото не
 *  подталкиваем; «С моим фото» без снимка — бледная подпись, а тап по плитке ведёт добавить фото. */
function Choice({
  index,
  label,
  a11y,
  onPress,
  disabled,
  loading = false,
  locked = false,
  children,
}: {
  index: number;
  label: string;
  a11y: string;
  onPress: () => void;
  disabled: boolean;
  loading?: boolean;
  locked?: boolean;
  children: ReactNode;
}) {
  return (
    <Animated.View
      entering={FadeIn.delay(index * 80).duration(220).reduceMotion(ReduceMotion.System)}
      style={styles.choice}
    >
      <Pressable
        onPress={onPress}
        disabled={disabled}
        accessibilityRole="button"
        accessibilityLabel={a11y}
        accessibilityState={{ disabled, busy: loading }}
        style={({ pressed }) => [styles.choicePress, pressed && styles.pressed]}
      >
        <View style={[styles.frame, locked && styles.frameLocked]}>{children}</View>
        <View style={[styles.label, locked && styles.labelLocked]}>
          {loading ? (
            <ActivityIndicator color={MOOD.ink} />
          ) : (
            <Text style={[styles.labelText, locked && styles.labelTextLocked]}>{label}</Text>
          )}
        </View>
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: MOOD.paper, paddingHorizontal: 24 },
  center: { alignItems: 'center', justifyContent: 'center' },
  header: { minHeight: 44, flexDirection: 'row', alignItems: 'center' },
  back: { width: 44, height: 44, marginLeft: -10, alignItems: 'center', justifyContent: 'center' },
  scroll: { flexGrow: 1, paddingBottom: 14 },
  title: { fontFamily: font.display, fontSize: 26, lineHeight: 30, letterSpacing: -0.5, color: MOOD.ink },
  lead: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: MOOD.muted },
  // Плитки растут на всю свободную высоту; на низком экране — не ниже 2:3 от ширины, тогда скролл.
  choices: { flex: 1, minHeight: 300, marginTop: 22, flexDirection: 'row', gap: 12 },
  choice: { flex: 1 },
  choicePress: { flex: 1, gap: 8 },
  frame: { flex: 1, minHeight: 230, borderRadius: 16, overflow: 'hidden', backgroundColor: '#ece0e5' },
  frameLocked: {
    backgroundColor: 'transparent',
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: MOOD.dim,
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
  empty: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 12, gap: 4 },
  emptyTitle: { marginTop: 2, fontFamily: font.semibold, fontSize: 15, color: MOOD.ink, textAlign: 'center' },
  emptyNote: { fontFamily: font.regular, fontSize: 13, lineHeight: 17, color: MOOD.muted, textAlign: 'center' },
  label: {
    height: 48,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: MOOD.ink,
    backgroundColor: MOOD.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  labelLocked: { borderColor: MOOD.dim },
  labelText: { fontFamily: font.semibold, fontSize: 15, color: MOOD.ink },
  labelTextLocked: { color: MOOD.muted },
  note: { textAlign: 'center', fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: MOOD.muted },
  pressed: { opacity: 0.88, transform: [{ scale: 0.985 }] },
});
