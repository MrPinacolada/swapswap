/**
 * Экраны 3 / 3а / 4 входа 2.0 (холст `Photo`, `Check`, `PhotoReject`; `08-wave1-spec.md` §2.3):
 * фото в полный рост → проверка («Смотрю фото») → прошло: примерка входа и «Пока примеряю»;
 * не прошло: снимок с обведённым, «Переснять» / «Выбрать другое фото», со второго отказа по
 * мягкой причине — «Всё равно использовать» (только по тикету сервера).
 *
 * «Потом» — без примерки и раскрытия (§2.6): город шторкой и «Сегодня».
 */
import { Ionicons } from '@expo/vector-icons';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import type { PhotoFile } from '../../api/items';
import {
  acceptOnboardingPhoto,
  postOnboardingPhoto,
  putOnboardingState,
  startOnboardingTryon,
} from '../../api/onboarding';
import { getTryOnModel } from '../../api/wardrobe';
import { CitySheet, type CitySheetHandle } from '../../components/onboarding2/CitySheet';
import { Button } from '../../components/ui/Button';
import { pickItemPhotos, shootItemPhoto } from '../../lib/pickItemPhotos';
import { tBucket } from '../../lib/tBucket';
import { track } from '../../lib/telemetry';
import type { Onboarding2ParamList } from '../../navigation/types';
import { useAuth } from '../../store/auth';
import { confirmDialog } from '../../store/dialog';
import { useOnboarding2 } from '../../store/onboarding2';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { PhotoCheck, PhotoCheckReason } from '../../types/onboarding';
import { OnbBody, OnbHeader, OnbTitle, RunBar } from './parts';

type Props = NativeStackScreenProps<Onboarding2ParamList, 'OnbPhoto'>;

const REASON_TEXT: Record<PhotoCheckReason, string> = {
  none: 'На фото не видно человека',
  many: 'В кадре несколько людей',
  crop: 'Фигура обрезана, нужно с головы до обуви',
  cover: 'Сумка и телефон закрывают фигуру',
  dark: 'Темно, фигуру плохо видно',
  mirror: 'Снимок в зеркале под углом',
  refused: 'Это фото не получится использовать',
};

/** Обводка мешающего не рисуется там, где мешает весь кадр (§2.3 п. 4). */
const NO_BOXES: ReadonlySet<PhotoCheckReason> = new Set(['dark', 'crop', 'refused']);

const RULES = [
  'С головы до обуви',
  'Стоя прямо, руки вдоль тела',
  'Простая одежда по фигуре, без сумки',
  'Дневной свет',
];

function photoEventReason(c: PhotoCheck): string {
  if (c.ok) return 'ok';
  const r = c.reasons[0];
  return r === 'dark' || r === 'crop' || r === 'many' || r === 'none' ? r : 'other';
}

type Phase =
  | { kind: 'intro' }
  | { kind: 'checking'; photo: PhotoFile }
  | { kind: 'rejected'; photo: PhotoFile; check: PhotoCheck };

export function OnbPhotoScreen({ navigation, route }: Props) {
  const retake = route.params?.retake === true;
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const [phase, setPhase] = useState<Phase>({ kind: 'intro' });
  const [example, setExample] = useState<string | null>(null);
  // §2.1: у старого аккаунта своё фото уже выбрано — «Подходит / Другое фото», без новой проверки.
  const hasPhoto = useOnboarding2((st) => st.state?.has_body_photo === true);
  const [current, setCurrent] = useState<string | null>(null);
  const [usingCurrent, setUsingCurrent] = useState(false);
  const [accepting, setAccepting] = useState(false);
  const citySheet = useRef<CitySheetHandle>(null);
  // Время монтирования ставит эффект: в рендере `Date.now()` нечист (react-hooks/purity).
  const startedAt = useRef(0);
  useEffect(() => {
    startedAt.current = Date.now();
  }, []);
  const finishing = useRef(false);

  useEffect(() => {
    getTryOnModel()
      .then((m) => {
        setExample(m.photo_guide?.good_url ?? null);
        if (m.chosen_preset_id == null) setCurrent(m.chosen_url);
      })
      .catch(() => undefined);
  }, []);

  const finish = useCallback(async () => {
    if (finishing.current) return;
    finishing.current = true;
    try {
      await useOnboarding2.getState().finish();
    } catch {
      finishing.current = false;
      showToast('Нет связи. Попробуй ещё раз.');
    }
  }, [showToast]);

  /** Дальше без примерки: город (если его нет) и «Сегодня». */
  const leaveWithoutTryon = useCallback(
    async (skipped: boolean) => {
      track('client:onboarding_step', { step: 3, t: tBucket(Date.now() - startedAt.current) });
      if (!retake) {
        try {
          await putOnboardingState({ step: 'done', photo_skipped: skipped });
        } catch {
          // 409: шаг уже ушёл дальше на другом устройстве — закрываем вход как есть.
        }
      }
      if (!retake && !useProfile.getState().district) citySheet.current?.open();
      else void finish();
    },
    [finish, retake],
  );

  const afterAccepted = useCallback(async () => {
    if (retake) {
      showToast('Новое фото сохранено. Завтра образ будет на нём.');
      void finish();
      return;
    }
    try {
      const t = await startOnboardingTryon();
      if (t.look_id != null) {
        track('client:onboarding_step', { step: 3, t: tBucket(Date.now() - startedAt.current) });
        await useOnboarding2.getState().refresh();
        navigation.replace('OnbWait');
        return;
      }
      // Грант номера потрачен, собрать не из чего, выключено или суточный потолок: примерки
      // входа нет, дальше «Сегодня» по общим правилам (§2.4 п. 3).
      if (t.reason === 'grant_used') showToast('Фото сохранено. Образы будут на тебе по утрам');
      await leaveWithoutTryon(false);
    } catch (e) {
      if (e instanceof ApiClientError && e.code === 'demo_body_photo') {
        showToast(e.message);
        await leaveWithoutTryon(false);
        return;
      }
      if (e instanceof ApiClientError && e.code === 'consent_required') {
        useAuth.getState().setConsentRequired(true);
        return;
      }
      setPhase({ kind: 'intro' });
      showToast(e instanceof ApiClientError ? e.message : 'Не получилось начать примерку.');
    }
  }, [finish, leaveWithoutTryon, navigation, retake, showToast]);

  const submit = useCallback(
    async (photo: PhotoFile) => {
      setPhase({ kind: 'checking', photo });
      try {
        const check = await postOnboardingPhoto(photo);
        track('client:onboarding_photo', { ok: check.ok, reason: photoEventReason(check) });
        if (check.ok) await afterAccepted();
        else setPhase({ kind: 'rejected', photo, check });
      } catch (e) {
        setPhase({ kind: 'intro' });
        if (e instanceof ApiClientError && e.code === 'demo_body_photo') {
          // Демо-логин сторов: своё фото закрыто — дальше без примерки, без петли через согласия.
          showToast(e.message);
          await leaveWithoutTryon(false);
          return;
        }
        if (e instanceof ApiClientError && e.code === 'consent_required') {
          useAuth.getState().setConsentRequired(true);
          return;
        }
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось отправить фото.');
      }
    },
    [afterAccepted, leaveWithoutTryon, showToast],
  );

  const fromGallery = useCallback(async () => {
    const res = await pickItemPhotos(1);
    if (res.skippedBig) {
      showToast('Фото слишком тяжёлое. Выбери другое.');
      return;
    }
    const photo = res.photos[0];
    if (!photo) {
      if (!res.canceled) showToast('Не получилось открыть фото. Выбери другое.');
      return;
    }
    void submit(photo);
  }, [showToast, submit]);

  const shoot = useCallback(async () => {
    const shot = await shootItemPhoto();
    if (shot.denied) {
      const toGallery = await confirmDialog({
        title: 'Нужен доступ к камере',
        body: 'Без него снять фото не получится. Можно выбрать готовое из галереи.',
        confirmLabel: 'Выбрать из галереи',
        cancelLabel: 'Не сейчас',
        danger: false,
      });
      if (toGallery) void fromGallery();
      return;
    }
    if (shot.failed) {
      showToast('Камера не открылась. Можно выбрать фото из галереи.');
      return;
    }
    if (shot.tooBig) {
      showToast('Кадр слишком тяжёлый. Попробуй ещё раз.');
      return;
    }
    if (shot.photo) void submit(shot.photo);
  }, [fromGallery, submit, showToast]);

  const acceptAnyway = useCallback(
    async (checkId: string) => {
      if (accepting) return;
      setAccepting(true);
      try {
        await acceptOnboardingPhoto(checkId);
        await afterAccepted();
      } catch (e) {
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Загрузи фото ещё раз.');
        setPhase({ kind: 'intro' });
      } finally {
        setAccepting(false);
      }
    },
    [accepting, afterAccepted, showToast],
  );

  const pad = { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 16 };

  if (phase.kind === 'checking') {
    return (
      <View style={[styles.root, styles.checkRoot, pad]} accessibilityLiveRegion="polite">
        <View style={{ flex: 1 }} />
        <Image source={{ uri: phase.photo.uri }} style={styles.checkPhoto} accessibilityLabel="Твоё фото в полный рост" />
        <Text style={styles.checkTitle}>Смотрю фото</Text>
        <Text style={styles.checkBody}>Проверяю, что видно с головы до обуви</Text>
        <View style={styles.checkBar}>
          <RunBar width={120} label="Проверка фото" />
        </View>
        <View style={{ flex: 1.4 }} />
      </View>
    );
  }

  if (hasPhoto && current && !retake && phase.kind === 'intro') {
    return (
      <View style={[styles.root, pad]}>
        <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
          <OnbHeader onLater={() => void leaveWithoutTryon(true)} />
          <OnbTitle>Покажу тебя в образе</OnbTitle>
          <OnbBody>Твоё фото уже есть. Примерю образ на нём?</OnbBody>
          <Image source={{ uri: current }} style={styles.currentPhoto} accessibilityLabel="Твоё фото" />
        </ScrollView>
        <View style={styles.actions}>
          <Button
            label="Подходит"
            loading={usingCurrent}
            onPress={() => {
              setUsingCurrent(true);
              void afterAccepted().finally(() => setUsingCurrent(false));
            }}
            style={styles.primary}
          />
          <Button
            label="Другое фото"
            variant="ghost"
            onPress={() => setCurrent(null)}
            style={styles.ghost}
          />
        </View>
        <CitySheet ref={citySheet} onDone={() => void finish()} />
      </View>
    );
  }

  const rejected = phase.kind === 'rejected' ? phase : null;
  const showBoxes = rejected != null && !rejected.check.reasons.some((r) => NO_BOXES.has(r));

  return (
    <View style={[styles.root, pad]}>
      <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
        <OnbHeader onLater={() => void leaveWithoutTryon(true)} />
        {rejected ? (
          <>
            <OnbTitle>Это фото не подойдёт</OnbTitle>
            <OnbBody>На нём примерка выйдет неровной. Лучше переснять, это пара секунд.</OnbBody>
          </>
        ) : (
          <>
            <OnbTitle>Покажу тебя в образе</OnbTitle>
            <OnbBody>
              Одно фото в полный рост, и увидишь себя в образе из того, что отметила.
            </OnbBody>
          </>
        )}

        <View style={styles.card}>
          <View style={[styles.sample, rejected && styles.sampleShort]}>
            {rejected ? (
              <Image source={{ uri: rejected.photo.uri }} style={StyleSheet.absoluteFill} />
            ) : example ? (
              <Image
                source={{ uri: example }}
                style={StyleSheet.absoluteFill}
                accessibilityLabel="Пример: девушка в полный рост на светлом фоне"
              />
            ) : (
              <View style={[StyleSheet.absoluteFill, styles.samplePh]}>
                <Ionicons name="body-outline" size={44} color={color.muted} />
              </View>
            )}
            {rejected && showBoxes
              ? rejected.check.boxes.map((b, i) => (
                  <View
                    key={i}
                    pointerEvents="none"
                    style={[
                      styles.box,
                      {
                        left: `${b.x * 100}%`,
                        top: `${b.y * 100}%`,
                        width: `${b.w * 100}%`,
                        height: `${b.h * 100}%`,
                      },
                    ]}
                  />
                ))
              : null}
            <View style={styles.tag}>
              <Ionicons
                name={rejected ? 'close' : 'checkmark'}
                size={13}
                color={rejected ? color.accentDeep : color.ink}
              />
              <Text style={styles.tagText}>{rejected ? 'Не так' : 'Так'}</Text>
            </View>
          </View>
          <View style={styles.rules}>
            {rejected ? (
              <>
                <Text style={styles.rulesHead}>Что мешает</Text>
                {rejected.check.reasons.map((r) => (
                  <View key={r} style={styles.rule}>
                    <Ionicons name="alert-circle-outline" size={18} color={color.accentDeep} />
                    <Text style={styles.ruleText}>{REASON_TEXT[r]}</Text>
                  </View>
                ))}
              </>
            ) : (
              RULES.map((r) => (
                <View key={r} style={styles.rule}>
                  <Ionicons name="checkmark-circle-outline" size={18} color={color.primaryDeep} />
                  <Text style={styles.ruleText}>{r}</Text>
                </View>
              ))
            )}
          </View>
        </View>

        {rejected ? (
          <View style={styles.tip}>
            <Text style={styles.tipHead}>Как будет хорошо</Text>
            <Text style={styles.tipText}>
              Встань прямо, руки вдоль тела, сумку отложи. Пусть кто-то снимет тебя или поставь
              телефон на полку.
            </Text>
          </View>
        ) : (
          <Text style={styles.note}>
            Фото нужно только для примерки: для неё оно передаётся сервису примерки и не
            показывается другим людям. Без фото образ не соберу, но вернуться к нему можно в любой
            момент.
          </Text>
        )}
      </ScrollView>

      <View style={styles.actions}>
        <Button
          label={rejected ? 'Переснять' : 'Сфотографироваться'}
          onPress={() => void shoot()}
          style={styles.primary}
        />
        <Button
          label={rejected ? 'Выбрать другое фото' : 'Выбрать из галереи'}
          variant="ghost"
          onPress={() => void fromGallery()}
          style={styles.ghost}
        />
        {rejected?.check.allow_anyway && rejected.check.check_id ? (
          <Pressable
            onPress={() => void acceptAnyway(rejected.check.check_id as string)}
            disabled={accepting}
            accessibilityRole="button"
            style={styles.anyway}
            hitSlop={6}
          >
            <Text style={styles.anywayText}>Всё равно использовать</Text>
          </Pressable>
        ) : null}
      </View>

      <CitySheet ref={citySheet} onDone={() => void finish()} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg, paddingHorizontal: 24 },
  scroll: { paddingBottom: 16 },
  card: {
    flexDirection: 'row',
    gap: 16,
    marginTop: 22,
    padding: 14,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 20,
  },
  sample: { width: 128, height: 192, borderRadius: 14, overflow: 'hidden' },
  sampleShort: { height: 170 },
  samplePh: { backgroundColor: color.surfaceSunk, alignItems: 'center', justifyContent: 'center' },
  box: {
    position: 'absolute',
    borderWidth: 2,
    borderColor: color.accentDeep,
    borderRadius: 10,
  },
  tag: {
    position: 'absolute',
    left: 8,
    bottom: 8,
    height: 24,
    paddingHorizontal: 8,
    borderRadius: 999,
    backgroundColor: 'rgba(255,255,255,0.92)',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
  },
  tagText: { fontFamily: font.semibold, fontSize: 12, color: color.ink },
  rules: { flex: 1, gap: 12 },
  rulesHead: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  rule: { flexDirection: 'row', gap: 8 },
  ruleText: { flex: 1, fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: color.ink },
  note: { marginTop: 14, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  tip: { marginTop: 14, padding: 14, paddingVertical: 12, backgroundColor: color.surfaceSunk, borderRadius: 16 },
  tipHead: { fontFamily: font.bold, fontSize: 14, lineHeight: 19, color: color.ink },
  tipText: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.ink },
  actions: { paddingTop: 8 },
  primary: { minHeight: 56 },
  ghost: { marginTop: 8, minHeight: 48 },
  anyway: { marginTop: 4, minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  anywayText: { fontFamily: font.semibold, fontSize: 14, color: color.muted },
  checkRoot: { alignItems: 'stretch' },
  currentPhoto: {
    marginTop: 22,
    alignSelf: 'center',
    width: 200,
    height: 300,
    borderRadius: 20,
    backgroundColor: color.surfaceSunk,
  },
  checkPhoto: {
    alignSelf: 'center',
    width: 240,
    height: 360,
    borderRadius: 20,
    backgroundColor: color.surfaceSunk,
  },
  checkTitle: {
    marginTop: 24,
    textAlign: 'center',
    fontFamily: font.semibold,
    fontSize: 17,
    lineHeight: 22,
    color: color.ink,
  },
  checkBody: {
    marginTop: 6,
    textAlign: 'center',
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.muted,
  },
  checkBar: { alignSelf: 'center', marginTop: 18 },
});
