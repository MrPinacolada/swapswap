/**
 * Вход 3, «Твоё фото» (SPEC-3, шаг 13; холст В4, В4′, В4″; юр-гейт 17.11). Сначала фото: своё в
 * полный рост или готовая фигура, на равных. Ниже две отдельные пустые отметки, под каждой —
 * последствие и кому уходит фото: «Примерять образы на моём фото» (fashn.ai) и «Моё лицо на
 * коллаже» (Higgsfield; коллаж смотрит Anthropic). У готовой фигуры лица нет — отметки неактивны.
 * «Дальше» работает при любом сочетании. Фото не прошло проверку — «другое фото» или «готовая
 * фигура», без возврата к согласиям.
 *
 * Дальше: отметки — на сервер, коллаж — в сборку, шаг `collage`.
 */
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { postOnboardingPhoto, postPhotoMarks, putOnboardingState } from '../../api/onboarding';
import { startCollage } from '../../api/style';
import { getMe } from '../../api/users';
import { Img } from '../../components/ui/Img';
import { newInteractionId } from '../../lib/feedSignals';
import { pickItemPhotos } from '../../lib/pickItemPhotos';
import { track } from '../../lib/telemetry';
import type { Onboarding3ParamList } from '../../navigation/types';
import { useOnboarding2 } from '../../store/onboarding2';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { PhotoCheckReason } from '../../types/onboarding';
import type { PhotoFile } from '../../types/photo';
import { Onb3Bar, Onb3Link, Onb3Main, Onb3Sub, Onb3Title, PAPER, resyncStep } from './parts';

type Props = NativeStackScreenProps<Onboarding3ParamList, 'Onb3Photo'>;
type Choice = 'photo' | 'figure' | null;

const REASON: Partial<Record<PhotoCheckReason, string>> = {
  none: 'На фото не видно человека.',
  many: 'В кадре несколько людей.',
  crop: 'Фигура обрезана, нужно с головы до обуви.',
  cover: 'Сумка или телефон закрывают фигуру.',
  dark: 'Темно, фигуру плохо видно.',
  mirror: 'Снимок в зеркале под углом.',
  child: 'На фото ребёнок, нужно твоё фото.',
};

export function Onb3PhotoScreen({ navigation }: Props) {
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const hadPhoto = useOnboarding2((s) => s.state?.has_body_photo === true);
  const [choice, setChoice] = useState<Choice>(hadPhoto ? 'photo' : null);
  const [photo, setPhoto] = useState<PhotoFile | null>(null);
  const [checking, setChecking] = useState(false);
  const [rejected, setRejected] = useState<string | null>(null);
  const [tryon, setTryon] = useState(false);
  const [face, setFace] = useState(false);
  const [busy, setBusy] = useState(false);
  // Отметки известны с сервера: до этого «Дальше» закрыто, иначе пустая отметка лица отозвала бы
  // действующее согласие (tester 17.11, LOW).
  const [marksReady, setMarksReady] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const own = choice === 'photo' && (photo != null || hadPhoto);
  const hasStoredPhoto = photo != null || hadPhoto;

  // Повторный вход: отметки показывают уже действующие согласия (повторный юр-гейт 17.11), иначе
  // пустая отметка выглядела бы отказом, а согласие продолжало бы действовать.
  useEffect(() => {
    let retry: ReturnType<typeof setTimeout> | null = null;
    getMe()
      .then((me) => {
        if (me.tryon_consent) setTryon(true);
        if (me.mood_face_consent === true) setFace(true);
        setMarksReady(true);
      })
      .catch(() => {
        retry = setTimeout(() => setAttempt((n) => n + 1), 3000);
      });
    return () => {
      if (retry) clearTimeout(retry);
    };
  }, [attempt]);

  const pick = useCallback(async () => {
    const res = await pickItemPhotos(1);
    if (res.skippedBig) {
      showToast('Фото слишком тяжёлое. Выбери другое.');
      return;
    }
    const file = res.photos[0];
    if (!file) return;
    setChecking(true);
    setRejected(null);
    try {
      const check = await postOnboardingPhoto(file);
      track('client:onboarding_photo', { ok: check.ok, reason: check.ok ? 'ok' : 'other' });
      if (check.ok) {
        setPhoto(file);
        setChoice('photo');
      } else {
        const r = check.reasons[0] as PhotoCheckReason | undefined;
        setRejected((r && REASON[r]) || 'Это фото не получится использовать.');
      }
    } catch (e) {
      showToast(e instanceof ApiClientError ? e.message : 'Не получилось отправить фото.');
    } finally {
      setChecking(false);
    }
  }, [showToast]);

  const toFigure = () => {
    setRejected(null);
    setChoice('figure');
    setTryon(false);
    setFace(false);
  };

  const go = useCallback(
    async (skipped: boolean) => {
      if (!marksReady && hasStoredPhoto) return; // ждём действующие отметки с сервера
      setBusy(true);
      try {
        const platform = Platform.OS === 'ios' || Platform.OS === 'android' ? Platform.OS : null;
        // Готовая фигура после своего фото: пустые отметки — фото удаляется (tester 17.11, LOW).
        if (own) await postPhotoMarks({ tryon, face, platform });
        else if (hasStoredPhoto) await postPhotoMarks({ tryon: false, face: false, platform });
        try {
          await startCollage({ req_id: newInteractionId(), trigger: 'first' });
        } catch (e) {
          // Коллаж уже рисуется или сервис на паузе: вход идёт дальше, экран коллажа это покажет.
          if (!(e instanceof ApiClientError)) throw e;
        }
        await putOnboardingState({ step: 'collage', photo_skipped: skipped });
        await useOnboarding2.getState().refresh();
        navigation.replace('Onb3Collage');
      } catch (e) {
        setBusy(false);
        if (!(await resyncStep(e, (r) => navigation.replace(r)))) showToast('Нет связи. Попробуй ещё раз.');
      }
    },
    [face, hasStoredPhoto, marksReady, navigation, own, showToast, tryon],
  );

  if (rejected) {
    return (
      <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
        <Onb3Bar onBack={() => setRejected(null)} />
        <Onb3Title>Это фото не подойдёт</Onb3Title>
        <Onb3Sub>{`${rejected} Выбери другое или иди дальше на готовой фигуре.`}</Onb3Sub>
        <View style={styles.flex} />
        <Onb3Main label="Выбрать другое фото" onPress={() => void pick()} busy={checking} />
        <Onb3Link label="Дальше на готовой фигуре" onPress={toFigure} />
      </View>
    );
  }

  return (
    <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
      <Onb3Bar right="Потом" onRight={() => void go(true)} />
      <ScrollView style={styles.flex} showsVerticalScrollIndicator={false}>
        <Onb3Title>Твоё фото</Onb3Title>
        <View style={styles.tiles}>
          <Tile
            label="Моё фото"
            sub={own ? 'Заменить' : 'в полный рост'}
            selected={choice === 'photo'}
            onPress={() => void pick()}
          >
            {checking ? (
              <ActivityIndicator />
            ) : photo ? (
              <Img uri={photo.uri} style={styles.fill} contentFit="cover" contentPosition="top" />
            ) : (
              <Text style={styles.plus}>+</Text>
            )}
          </Tile>
          <Tile label="Готовая фигура" sub="силуэт по размеру" selected={choice === 'figure'} onPress={toFigure}>
            <View style={styles.figure} />
          </Tile>
        </View>
        <Text style={styles.only}>
          На фото только ты, в полный рост. Сначала фото проверит Anthropic (США): один ли человек в кадре и видно ли
          фигуру.
        </Text>
        <Mark
          title="Примерять образы на моём фото"
          consequence="Увидишь образы на себе, первый от Нити примерю сразу после входа. Без отметки образы будут на готовой фигуре."
          detail="Фото уходит в fashn.ai (США) только для примерки, просим не учить на нём модели. Удалить можно в Профиле, в разделе «Данные и приватность»."
          checked={tryon}
          disabled={!own}
          onToggle={() => setTryon((v) => !v)}
        />
        <Mark
          title="Моё лицо на коллаже"
          consequence="Нарисую мудборд с тобой. Без отметки коллаж будет без лица."
          detail="Фото уходит в Higgsfield (США), готовый коллаж смотрит Anthropic (США), чтобы подобрать образы. Higgsfield может учить на изображениях свои модели и не удаляет их по запросу."
          checked={face}
          disabled={!own}
          note={choice === 'figure' ? 'Нужно твоё фото: у фигуры лица нет.' : null}
          onToggle={() => setFace((v) => !v)}
        />
      </ScrollView>
      <Onb3Main
        label="Дальше"
        busy={busy}
        disabled={choice == null || checking || !marksReady}
        onPress={() => void go(false)}
      />
    </View>
  );
}

function Tile({
  label,
  sub,
  selected,
  onPress,
  children,
}: {
  label: string;
  sub: string;
  selected: boolean;
  onPress: () => void;
  children: React.ReactNode;
}) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="radio"
      accessibilityState={{ checked: selected }}
      accessibilityLabel={label}
      style={styles.tile}
    >
      <View style={[styles.tilePic, selected && styles.tileOn]}>{children}</View>
      <Text style={styles.tileLabel}>{label}</Text>
      <Text style={styles.tileSub}>{sub}</Text>
    </Pressable>
  );
}

function Mark({
  title,
  consequence,
  detail,
  checked,
  disabled,
  note,
  onToggle,
}: {
  title: string;
  consequence: string;
  detail: string;
  checked: boolean;
  disabled: boolean;
  note?: string | null;
  onToggle: () => void;
}) {
  return (
    <Pressable
      onPress={onToggle}
      disabled={disabled}
      accessibilityRole="checkbox"
      accessibilityState={{ checked, disabled }}
      style={styles.mark}
    >
      <View style={[styles.box, disabled && styles.boxOff, checked && styles.boxOn]} />
      <View style={styles.flex}>
        <Text style={[styles.markTitle, disabled && styles.off]}>{title}</Text>
        <Text style={[styles.markBody, disabled && styles.off]}>{consequence}</Text>
        <Text style={[styles.markDetail, disabled && styles.off]}>{detail}</Text>
        {note ? <Text style={styles.markNote}>{note}</Text> : null}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: 24, backgroundColor: PAPER },
  flex: { flex: 1 },
  fill: { width: '100%', height: '100%' },
  tiles: { flexDirection: 'row', gap: 12, marginTop: 14 },
  tile: { flex: 1, gap: 2 },
  tilePic: {
    height: 118,
    borderRadius: 16,
    overflow: 'hidden',
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  tileOn: { borderWidth: 2, borderColor: color.ink },
  tileLabel: { marginTop: 4, fontFamily: font.semibold, fontSize: 15, color: color.ink },
  tileSub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  plus: { fontFamily: font.regular, fontSize: 30, color: color.muted },
  figure: { width: 34, height: 86, borderRadius: 17, backgroundColor: '#cdbcc3' },
  only: { marginTop: 10, fontFamily: font.regular, fontSize: 13, color: color.muted },
  mark: {
    flexDirection: 'row',
    gap: 12,
    paddingVertical: 11,
    borderTopWidth: 1,
    borderTopColor: color.line,
    marginTop: 8,
  },
  box: { width: 24, height: 24, marginTop: 1, borderRadius: 7, borderWidth: 2, borderColor: color.ink },
  boxOn: { backgroundColor: color.ink },
  boxOff: { borderColor: '#c9b8bf' },
  markTitle: { fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.ink },
  markBody: { marginTop: 2, fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: color.ink },
  markDetail: { marginTop: 4, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  markNote: { marginTop: 4, fontFamily: font.semibold, fontSize: 13, color: color.muted },
  off: { color: '#a2959b' },
});
