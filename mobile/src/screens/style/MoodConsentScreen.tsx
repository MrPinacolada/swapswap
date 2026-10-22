/**
 * M10⁰ «Нарисовать с тобой?» (волна 5, `21-wave5-spec.md` 2.5, 6.1; холст v97 `MoodConsent`,
 * `MoodConsentNoPhoto`). Отдельная цель согласия `mood_face`: её фото с лицом уходит в Higgsfield
 * (США). Гейт legal 22.10: показываем фото, которое уйдёт, даём заменить; галочка «На фото я
 * одна»; две равнозначные кнопки одного вида. Текст согласия окончательно правит владелец вместе с
 * юр-доками.
 *
 * `then: 'build'` (по умолчанию) — после решения сборка; `'back'` — переключатель «С моим фото» на
 * M11: решение и назад, рисует следующая сборка.
 */
import { useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { Ionicons } from '@expo/vector-icons';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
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

const CONSENT_TEXT =
  'Чтобы нарисовать коллаж с тобой, мы отправим это фото (с лицом) и ответы анкеты без имени и телефона ' +
  'компании Higgsfield Inc. (США). В США нет уровня защиты данных, признанного в РФ. Higgsfield может хранить ' +
  'фото и результат и использовать их для улучшения своих моделей, и мы не можем гарантировать удаление у них. ' +
  'Согласие можно отозвать в профиле.';

export function MoodConsentScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const params = useRoute<RouteProp<RootStackParamList, 'MoodConsent'>>().params;
  const showToast = useToast((s) => s.show);
  const photoSheet = useRef<ModelPhotoHandle>(null);

  const [photo, setPhoto] = useState<string | null | undefined>(undefined);
  const [onlyMe, setOnlyMe] = useState(false);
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
      useProfile.getState().applyUser(await setMoodFaceConsent(granted, granted && onlyMe, Platform.OS));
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
        <Text style={styles.lead}>Тогда на коллаже будешь ты, а не придуманная девушка.</Text>

        {photo ? (
          <>
            <View style={styles.photoRow}>
              <Img uri={photo} style={styles.photo} contentFit="cover" contentPosition="top" />
              <View>
                <Text style={styles.photoNote}>Уйдёт это фото</Text>
                <Pressable onPress={() => photoSheet.current?.open()} accessibilityRole="button" style={styles.link}>
                  <Text style={styles.linkText}>Заменить</Text>
                </Pressable>
              </View>
            </View>
            <Text style={styles.consent}>{CONSENT_TEXT}</Text>
            <Pressable
              onPress={() => {
                haptics.tick();
                setOnlyMe((v) => !v);
              }}
              accessibilityRole="checkbox"
              accessibilityState={{ checked: onlyMe }}
              style={styles.check}
            >
              <View style={[styles.box, onlyMe && styles.boxOn]}>
                {onlyMe ? <Ionicons name="checkmark" size={16} color={MOOD.surface} /> : null}
              </View>
              <Text style={styles.checkText}>На фото я одна</Text>
            </Pressable>
          </>
        ) : (
          <View style={styles.photoRow}>
            <View style={styles.empty}>
              <Ionicons name="add" size={26} color={MOOD.muted} />
            </View>
            <View style={styles.flex}>
              <Text style={styles.emptyTitle}>Своего фото пока нет</Text>
              <Text style={styles.photoNote}>
                Нужно фото во весь рост, где ты одна. Перед отправкой покажу его и спрошу ещё раз.
              </Text>
            </View>
          </View>
        )}
      </ScrollView>

      {/* Две равнозначные кнопки одного вида (гейт legal 22.10): не подталкиваем к фото. */}
      <View style={styles.buttons}>
        {photo ? (
          <EqualButton
            label="Разрешить"
            disabled={!onlyMe || busy != null}
            loading={busy === 'allow'}
            onPress={() => void decide(true)}
          />
        ) : (
          <EqualButton label="Добавить своё фото" disabled={busy != null} onPress={() => photoSheet.current?.open()} />
        )}
        <EqualButton
          label="Нарисовать без моего фото"
          disabled={busy != null}
          loading={busy === 'without'}
          onPress={() => void decide(false)}
        />
      </View>

      <ModelPhotoSheet ref={photoSheet} onSaved={() => setAttempt((n) => n + 1)} onBack={() => undefined} />
    </View>
  );
}

function EqualButton({
  label,
  onPress,
  disabled,
  loading = false,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
  loading?: boolean;
}) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityState={{ disabled: !!disabled, busy: loading }}
      style={({ pressed }) => [styles.equal, disabled && !loading && styles.equalOff, pressed && styles.pressed]}
    >
      {loading ? <ActivityIndicator color={MOOD.ink} /> : <Text style={styles.equalText}>{label}</Text>}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: MOOD.paper, paddingHorizontal: 24 },
  center: { alignItems: 'center', justifyContent: 'center' },
  flex: { flex: 1 },
  header: { minHeight: 44, flexDirection: 'row', alignItems: 'center' },
  back: { width: 44, height: 44, marginLeft: -10, alignItems: 'center', justifyContent: 'center' },
  scroll: { paddingBottom: 16 },
  title: { fontFamily: font.display, fontSize: 26, lineHeight: 30, letterSpacing: -0.5, color: MOOD.ink },
  lead: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: MOOD.muted },
  photoRow: { marginTop: 16, flexDirection: 'row', alignItems: 'flex-end', gap: 14 },
  photo: { width: 96, height: 128, borderRadius: 14 },
  photoNote: { fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: MOOD.muted },
  link: { minHeight: 44, justifyContent: 'center' },
  linkText: { fontFamily: font.semibold, fontSize: 15, color: MOOD.rose },
  empty: {
    width: 96,
    height: 128,
    borderRadius: 14,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: MOOD.dim,
    alignItems: 'center',
    justifyContent: 'center',
  },
  emptyTitle: { marginBottom: 4, fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: MOOD.ink },
  consent: { marginTop: 16, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: MOOD.muted },
  check: { marginTop: 8, minHeight: 48, flexDirection: 'row', alignItems: 'center', gap: 12 },
  box: {
    width: 24,
    height: 24,
    borderRadius: 7,
    borderWidth: 1.5,
    borderColor: MOOD.ink,
    alignItems: 'center',
    justifyContent: 'center',
  },
  boxOn: { backgroundColor: MOOD.ink },
  checkText: { fontFamily: font.semibold, fontSize: 16, color: MOOD.ink },
  buttons: { gap: 10, paddingTop: 12 },
  equal: {
    height: 56,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: MOOD.ink,
    backgroundColor: MOOD.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  equalOff: { borderColor: MOOD.dim },
  equalText: { fontFamily: font.semibold, fontSize: 16, color: MOOD.ink },
  pressed: { opacity: 0.85 },
});
