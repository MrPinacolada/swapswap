import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as Updates from 'expo-updates';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Clipboard,
  Linking,
  Platform,
  Pressable,
  ScrollView,
  Share,
  StyleSheet,
  Switch,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getMyReferralLink } from '../../api/referrals';
import { deleteAccount, getConsents, revokeConsent, setPrefs } from '../../api/users';
import { getTryOnModel } from '../../api/wardrobe';
import { GeoPicker } from '../../components/feed/GeoPicker';
import { SIZES_TOP } from '../../components/onboarding2/FitParts';
import { EditFieldSheet } from '../../components/profile/EditFieldSheet';
import type { EditFieldHandle } from '../../components/profile/EditFieldSheet';
import { FitSheet, SIZES_BOTTOM_FULL } from '../../components/profile/FitSheet';
import type { FitField, FitSheetHandle } from '../../components/profile/FitSheet';
import { ConfirmSheet } from '../../components/ui/ConfirmSheet';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import type { ModelPhotoHandle } from '../../components/wardrobe/ModelPhotoSheet';
import { ModelPhotoSheet } from '../../components/wardrobe/ModelPhotoSheet';
import { accessLine, nextLine, tryonsLeft } from '../../lib/access';
import { track } from '../../lib/telemetry';
import { openAccess } from '../../lib/accessOpen';
import { pluralRu } from '../../lib/format';
import { haptics } from '../../lib/haptics';
import { ACCESS_COPY } from '../../lib/payments';
import { runReferralShare } from '../../lib/referral';
import {
  getPushPermission,
  registerForPush,
  requestPushPermission,
  unregisterForPush,
} from '../../lib/registerForPush';
import type { PushPermission } from '../../lib/registerForPush';
import { connectTelegram, enableTelegramNotifications } from '../../lib/telegram';
import type { RootStackParamList } from '../../navigation/types';
import { useAccess } from '../../store/access';
import { useAuth } from '../../store/auth';
import { confirmDialog } from '../../store/dialog';
import { useFeedbackUnread } from '../../store/feedback';
import { useProfile } from '../../store/profile';
import { useShopSearchRecents } from '../../store/shopSearchRecents';
import { useTelegram } from '../../store/telegram';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import type { Figure, Fit } from '../../types/onboarding';
import type { TryOnModel } from '../../types/wardrobe';

/**
 * Профиль SWAP 2.0 (волна 7, `27-wave7-spec.md` 3.1–3.3, холст v111 `Profile*`).
 *
 * Она — герой экрана: её фото для примерки во всю ширину, имя на затемнении (язык стены
 * «Сегодня»). Под ним мерки сеткой, единственная заливка акцентом — «Образ на мне каждое утро» с
 * доступом второй строкой, дальше настройки одним списком. Даром здесь нет: ни баллов, ни вещей,
 * ни публичного профиля.
 */

/** Короткие имена фигур для ячейки сетки; полные — в шторке (`FitParts.FIGURES`). */
const FIGURE_SHORT: Record<Exclude<Figure, 'unknown'>, string> = {
  shoulders: 'Плечи шире',
  hips: 'Бёдра шире',
  hourglass: 'Талия заметна',
  straight: 'Талия мягкая',
  round: 'Округлая',
};

const UNKNOWN = 'Не знаю';

function sizeLabel(code: string | null, scale: readonly { label: string; code: string }[]): string | null {
  if (code == null) return null;
  if (code === 'unknown') return UNKNOWN;
  if (code.startsWith('SHOE_')) return code.slice(5);
  return scale.find((s) => s.code === code)?.label ?? null;
}

function fitCells(fit: Fit | null): { field: FitField; label: string; value: string | null }[] {
  const figure = fit?.figure ?? null;
  return [
    {
      field: 'figure',
      label: 'Фигура',
      value: figure == null ? null : figure === 'unknown' ? UNKNOWN : FIGURE_SHORT[figure],
    },
    { field: 'height_cm', label: 'Рост', value: fit?.height_cm ? `${fit.height_cm} см` : null },
    { field: 'size_top', label: 'Верх', value: sizeLabel(fit?.size_top ?? null, SIZES_TOP) },
    // Шкала шторки, а не входа: в ней есть 52, и выбранный 52 показывался пустым (сверка 25.10).
    { field: 'size_bottom', label: 'Низ', value: sizeLabel(fit?.size_bottom ?? null, SIZES_BOTTOM_FULL) },
    { field: 'size_shoe', label: 'Обувь', value: sizeLabel(fit?.size_shoe ?? null, []) },
  ];
}

/** «+7 ··· ··· ·· 42» — номер узнаётся, но целиком на экране не светится. */
function maskPhone(phone: string | null): string {
  if (!phone) return '';
  return `+7 ··· ··· ·· ${phone.slice(-2)}`;
}

function tryonsLabel(n: number): string {
  return `${n} ${pluralRu(n, 'примерка', 'примерки', 'примерок')}`;
}

export function Profile2Screen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const signOut = useAuth((s) => s.signOut);

  const name = useProfile((s) => s.name);
  const city = useProfile((s) => s.district);
  const phone = useProfile((s) => s.phone);
  const fit = useProfile((s) => s.fit);
  const dailyOnMe = useProfile((s) => s.dailyOnMe);
  const applyUser = useProfile((s) => s.applyUser);
  const setDistrict = useProfile((s) => s.setDistrict);
  const setFit = useProfile((s) => s.setFit);
  const refreshProfile = useProfile((s) => s.refresh);

  const access = useAccess((s) => s.features);
  const feedbackUnread = useFeedbackUnread((s) => s.unread);
  const refreshFeedbackUnread = useFeedbackUnread((s) => s.refresh);
  const tgLinked = useTelegram((s) => s.linked);
  const tgNotify = useTelegram((s) => s.notify);
  const refreshTg = useTelegram((s) => s.refresh);

  const editRef = useRef<EditFieldHandle>(null);
  const fitRef = useRef<FitSheetHandle>(null);
  const photoRef = useRef<ModelPhotoHandle>(null);
  const geoRef = useRef<BottomSheetModal>(null);
  const deleteRef = useRef<BottomSheetModal>(null);

  // `null` — ещё не знаем; `failed` — не смогли узнать (не путать с «фото нет»).
  const [model, setModel] = useState<TryOnModel | null>(null);
  const [modelFailed, setModelFailed] = useState(false);
  const [push, setPush] = useState<PushPermission | null>(null);
  // «Сервисы за рубежом»: без них пуши не уходят, как бы ни было с разрешением ОС (tester №12).
  const [abroad, setAbroad] = useState<boolean | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [sharing, setSharing] = useState(false);

  const loadModel = useCallback(() => {
    getTryOnModel()
      .then((m) => {
        setModel(m);
        setModelFailed(false);
      })
      .catch(() => setModelFailed(true));
  }, [setModel, setModelFailed]);

  useFocusEffect(
    useCallback(() => {
      void refreshProfile();
      void useAccess.getState().refresh();
      void refreshFeedbackUnread();
      void refreshTg();
      loadModel();
      void getPushPermission().then(setPush);
      getConsents()
        .then((c) => setAbroad(c.trans_border))
        .catch(() => undefined);
    }, [refreshProfile, refreshFeedbackUnread, refreshTg, loadModel]),
  );

  // Своё фото — не готовая фигура: у готовой есть `chosen_preset_id`.
  const photoUri = model != null && model.chosen_preset_id == null ? model.chosen_url : null;
  const hasPhoto = photoUri != null;
  const paid = access != null && access.plan !== 'free';
  const showAccess = access != null && (paid || access.access_on);

  // Счётчик примерок в 2.0 виден только здесь, в строке доступа: раз на заход в профиль (сверка
  // 26.10, раздел E; событие волны 0 `tryon_counter_shown`).
  const counterNoted = useRef(false);
  useFocusEffect(
    useCallback(() => {
      counterNoted.current = false;
    }, []),
  );
  useEffect(() => {
    if (!paid || !access || counterNoted.current) return;
    counterNoted.current = true;
    track('client:tryon_counter_shown', {
      left: Math.min(tryonsLeft(access) ?? 0, 1000),
      total: Math.min(access.tryon_total + access.tryon_wallet, 1000),
      surface: 'profile',
    });
  }, [paid, access]);

  const onToggleDaily = useCallback(
    (on: boolean) => {
      haptics.tick();
      useProfile.setState({ dailyOnMe: on });
      setPrefs({ daily_on_me_enabled: on })
        .then(applyUser)
        .catch(() => {
          useProfile.setState({ dailyOnMe: !on });
          showToast('Не получилось сохранить. Попробуй ещё раз.');
        });
    },
    [applyUser, showToast],
  );

  const openNameEdit = () =>
    editRef.current?.open({
      field: 'name',
      title: 'Как тебя зовут',
      placeholder: 'Имя',
      value: name ?? '',
      maxLength: 40,
    });

  const onPushPress = useCallback(() => {
    if (abroad === false) {
      // Пуши стоят на «Сервисах за рубежом» — включаются там, а не в настройках телефона.
      nav.navigate('Privacy2');
      return;
    }
    if (push === 'undetermined') {
      void requestPushPermission().then((p) => {
        setPush(p);
        if (p === 'granted') void registerForPush({ force: true });
      });
      return;
    }
    // Разрешение ОС приложение само не меняет: выключить или вернуть — только в настройках.
    void Linking.openSettings();
  }, [abroad, nav, push]);

  const onTgPress = useCallback(() => {
    if (tgLinked === true && !tgNotify) {
      void enableTelegramNotifications(showToast);
      return;
    }
    if (tgLinked !== true) {
      void connectTelegram('profile', showToast);
      return;
    }
    void confirmDialog({
      title: 'Отключить Telegram?',
      body: 'Бот замолчит, код входа придёт звонком.',
      confirmLabel: 'Отключить',
      cancelLabel: 'Оставить',
    }).then((yes) => {
      if (!yes) return;
      // Отзыв согласия, а не только отвязка: флаг и журнал согласий сходятся с «Данными и
      // приватностью», привязку сервер гасит сам (security L11).
      return revokeConsent('telegram', Platform.OS)
        .then(() => {
          useTelegram.getState().markLinked(false);
          void useProfile.getState().refresh();
          showToast('Telegram отключён');
        })
        .catch(() => showToast('Не удалось отключить. Попробуй ещё раз.'));
    });
  }, [tgLinked, tgNotify, showToast]);

  const onInvite = useCallback(() => {
    if (sharing) return;
    setSharing(true);
    void runReferralShare({
      getLink: () => getMyReferralLink().then((r) => r.link),
      share: (message) => Share.share({ message }),
      copy: (text) => Clipboard.setString(text),
    })
      .then((outcome) => {
        if (outcome === 'copied') showToast('Ссылка в буфере обмена. Вставь её в чат.');
        if (outcome === 'failed') showToast('Не получилось. Попробуй ещё раз.');
      })
      .finally(() => setSharing(false));
  }, [sharing, showToast]);

  const onSignOut = useCallback(() => {
    void confirmDialog({
      title: 'Выйти из аккаунта?',
      body: 'Чтобы вернуться, понадобится код на этот же номер. Образы, Шкаф и мерки останутся.',
      confirmLabel: 'Выйти',
      cancelLabel: 'Остаться',
    }).then((yes) => {
      if (!yes) return;
      // Токен пушей отвязываем, пока сессия жива (D-129, как в профиле 1.x).
      void Promise.race([
        unregisterForPush(),
        new Promise((resolve) => setTimeout(resolve, 1500)),
      ]).then(() => signOut());
    });
  }, [signOut]);

  const onConfirmDelete = useCallback(() => {
    setDeleting(true);
    deleteAccount()
      .then(() => {
        deleteRef.current?.dismiss();
        useShopSearchRecents.getState().clear();
        signOut();
      })
      .catch((e: unknown) => {
        deleteRef.current?.dismiss();
        showToast('Не получилось удалить аккаунт. Попробуй позже.');
      })
      .finally(() => setDeleting(false));
  }, [signOut, showToast]);

  const line = accessLine(access);
  const deleteBody = [
    'Пропадут фото для примерки, образы, Шкаф и сохранённое.',
    paid && line ? ACCESS_COPY.deleteAccess(line, access?.next_plan != null) : null,
  ]
    .filter(Boolean)
    .join(' ');

  const dailyHint = !hasPhoto
    ? 'Появится, когда будет фото.'
    : !paid && access?.ended_plan
      ? 'Сейчас образ вещами: доступ закончился.'
      : 'Выключишь, и «Сегодня» покажет образ вещами. Фото останется.';
  const accessSub = paid
    ? [nextLine(access), `ещё ${tryonsLabel(tryonsLeft(access) ?? 0)}`].filter(Boolean).join(' · ')
    : ACCESS_COPY.profileFree;
  const renew = paid && access?.access_on === true && access.next_plan == null;

  const pushValue =
    abroad === false || push === 'denied'
      ? 'Выключены'
      : push === 'granted'
        ? 'Включены'
        : push
          ? 'Включить'
          : '';
  const tgValue =
    tgLinked === true ? (tgNotify ? 'Подключён' : 'Включить') : tgLinked === false ? 'Подключить' : '';
  const version = Updates.runtimeVersion ?? 'dev';
  const shownName = name?.trim() || 'Без имени';

  return (
    <Screen title="Профиль" onBack={() => nav.goBack()}>
      <ScrollView contentContainerStyle={[styles.body, { paddingBottom: insets.bottom + space.lg }]}>
        {/* Герой: её фото, имя на затемнении. Нет фото — пунктир и «Добавить фото». */}
        {hasPhoto ? (
          <View style={styles.hero} accessibilityLabel="Фото для примерки">
            <Img
              uri={photoUri}
              style={StyleSheet.absoluteFill}
              contentFit="cover"
              contentPosition={{ left: '50%', top: '10%' }}
            />
            <View style={styles.heroShade} pointerEvents="none" />
            <Pressable
              onPress={() => photoRef.current?.open()}
              accessibilityRole="button"
              accessibilityLabel="Заменить фото для примерки"
              style={({ pressed }) => [styles.glass, pressed && styles.pressed]}
            >
              <Ionicons name="camera-outline" size={18} color={color.white} />
              <Text style={styles.glassText}>Заменить</Text>
            </Pressable>
            <View style={styles.heroFoot}>
              <View style={styles.heroNameCol}>
                <Text style={styles.heroName} numberOfLines={1}>
                  {shownName}
                </Text>
                <Text style={styles.heroSub}>Фото для примерки</Text>
              </View>
              <Pressable onPress={openNameEdit} accessibilityRole="button" style={styles.heroEdit}>
                <Text style={styles.heroEditText}>Изменить имя</Text>
              </Pressable>
            </View>
          </View>
        ) : model == null && !modelFailed ? (
          <View style={[styles.hero, styles.heroWait]} />
        ) : (
          <View style={styles.heroEmpty}>
            <View style={styles.emptyHead}>
              <View style={styles.heroNameCol}>
                <Text style={[styles.heroName, styles.inkName]} numberOfLines={1}>
                  {shownName}
                </Text>
                <Text style={styles.emptySub}>
                  {modelFailed ? 'Не удалось загрузить фото' : 'Фото для примерки нет'}
                </Text>
              </View>
              <Pressable onPress={openNameEdit} accessibilityRole="button" style={styles.heroEdit}>
                <Text style={[styles.heroEditText, styles.inkText]}>Изменить имя</Text>
              </Pressable>
            </View>
            {modelFailed ? (
              <Pressable onPress={loadModel} accessibilityRole="button" style={styles.emptyMid}>
                <Ionicons name="refresh" size={26} color={color.primaryDeep} />
                <Text style={styles.emptyTitle}>Повторить</Text>
              </Pressable>
            ) : (
              <>
                <View style={styles.emptyMid}>
                  <Ionicons name="camera-outline" size={28} color={color.primaryDeep} />
                  <Text style={styles.emptyTitle}>Фото в полный рост</Text>
                  <Text style={styles.emptyText}>
                    Образы будут на тебе. Пока «Сегодня» показывает образ вещами.
                  </Text>
                </View>
                <Pressable
                  onPress={() => photoRef.current?.open()}
                  accessibilityRole="button"
                  style={({ pressed }) => [styles.addPhoto, pressed && styles.pressed]}
                >
                  <Ionicons name="camera-outline" size={18} color={color.white} />
                  <Text style={styles.addPhotoText}>Добавить фото</Text>
                </Pressable>
              </>
            )}
          </View>
        )}

        {/* Мерки сеткой: 2 + 3. Пустое — «Указать» акцентом. */}
        <View style={styles.fit}>
          {[fitCells(fit).slice(0, 2), fitCells(fit).slice(2)].map((row, r) => (
            <View key={r} style={[styles.fitRow, r > 0 && styles.fitRowNext]}>
              {row.map((c, i) => (
                <Pressable
                  key={c.field}
                  onPress={() => fitRef.current?.open(c.field, fit)}
                  accessibilityRole="button"
                  accessibilityLabel={`${c.label}: ${c.value ?? 'не указано'}`}
                  style={({ pressed }) => [
                    styles.fitCell,
                    c.field === 'figure' && styles.fitWide,
                    i > 0 && styles.fitCellNext,
                    pressed && styles.cellPressed,
                  ]}
                >
                  <Text style={styles.fitLabel}>{c.label}</Text>
                  <Text style={[styles.fitValue, c.value == null && styles.fitEmpty]} numberOfLines={1}>
                    {c.value ?? 'Указать'}
                  </Text>
                </Pressable>
              ))}
            </View>
          ))}
        </View>

        {/* Единственная заливка акцентом: выключатель и доступ второй строкой. */}
        <View style={styles.morning}>
          <View style={styles.morningHead}>
            <View style={styles.morningText}>
              <Text style={styles.morningTitle}>Образ на мне каждое утро</Text>
              <Text style={styles.morningHint}>{dailyHint}</Text>
            </View>
            {hasPhoto ? (
              <Switch
                value={dailyOnMe}
                onValueChange={onToggleDaily}
                trackColor={{ true: 'rgba(255,255,255,0.95)', false: 'rgba(255,255,255,0.32)' }}
                ios_backgroundColor="rgba(255,255,255,0.32)"
                thumbColor={dailyOnMe ? color.accentDeep : color.white}
                accessibilityLabel="Образ на мне каждое утро"
              />
            ) : null}
          </View>
          {showAccess ? (
            <Pressable
              onPress={() => void openAccess(nav, { trigger: 'profile' })}
              accessibilityRole="button"
              accessibilityLabel={`${line ?? 'Бесплатный доступ'}. ${accessSub}`}
              style={({ pressed }) => [styles.accessRow, pressed && styles.accessPressed]}
            >
              <View style={styles.morningText}>
                <Text style={styles.accessTitle}>{line ?? 'Бесплатный доступ'}</Text>
                <Text style={styles.morningHint}>{accessSub}</Text>
              </View>
              {renew ? (
                <View style={styles.renew}>
                  <Text style={styles.renewText}>{ACCESS_COPY.renew}</Text>
                </View>
              ) : (
                <Ionicons name="chevron-forward" size={18} color={color.white} />
              )}
            </Pressable>
          ) : null}
        </View>

        <Text style={styles.groupLabel}>Настройки</Text>
        <View style={styles.group}>
          <Row title="Город" value={city ?? 'Не выбран'} onPress={() => geoRef.current?.present()} first />
          <Row title="Пуши" value={pushValue} onPress={onPushPress} />
          <Row title="Telegram" value={tgValue} onPress={onTgPress} />
          <Row title="Фото для мудбордов" onPress={() => nav.navigate('MoodPhotos')} />
          <Row title="Данные и приватность" onPress={() => nav.navigate('Privacy2')} />
          <Row title="Документы" onPress={() => nav.navigate('ProfileDocs')} />
        </View>

        <Text style={styles.groupLabel}>Помощь</Text>
        <View style={styles.group}>
          <Pressable
            onPress={() => nav.navigate('Feedback')}
            accessibilityRole="button"
            accessibilityLabel={feedbackUnread ? 'Написать нам, есть ответ' : 'Написать нам'}
            style={({ pressed }) => [styles.row, pressed && styles.cellPressed]}
          >
            <Text style={styles.rowTitle}>Написать нам</Text>
            {feedbackUnread === true ? (
              <View style={styles.answer}>
                <View style={styles.answerDot} />
                <Text style={styles.answerText}>Есть ответ</Text>
              </View>
            ) : null}
            <Ionicons name="chevron-forward" size={18} color={color.muted} />
          </Pressable>
        </View>

        <Pressable
          onPress={onInvite}
          disabled={sharing}
          accessibilityRole="button"
          style={({ pressed }) => [styles.invite, pressed && styles.cellPressed]}
        >
          <View style={styles.morningText}>
            <Text style={styles.inviteTitle}>Позвать подругу</Text>
            <Text style={styles.inviteSub}>Ссылка, по которой она попадёт к тебе в SWAP</Text>
          </View>
          <Ionicons name="chevron-forward" size={18} color={color.primaryDeep} />
        </Pressable>

        <View style={[styles.group, styles.groupGap]}>
          <Pressable
            onPress={onSignOut}
            accessibilityRole="button"
            style={({ pressed }) => [styles.row, pressed && styles.cellPressed]}
          >
            <Text style={[styles.rowTitle, styles.signOut]}>Выйти</Text>
            <Text style={styles.phone}>{maskPhone(phone)}</Text>
          </Pressable>
        </View>

        <View style={styles.foot}>
          <Pressable
            onPress={() => deleteRef.current?.present()}
            accessibilityRole="button"
            style={styles.deleteLink}
          >
            <Text style={styles.deleteText}>Удалить аккаунт</Text>
          </Pressable>
          <Text style={styles.version}>Версия {version}</Text>
        </View>
      </ScrollView>

      <EditFieldSheet ref={editRef} />
      <FitSheet ref={fitRef} onSaved={setFit} />
      <GeoPicker
        ref={geoRef}
        v2
        subtitle="По нему подбираю образ под погоду."
        onPicked={(c) => setDistrict(c)}
      />
      <ModelPhotoSheet
        forTryon
        ref={photoRef}
        exampleGoodUri={model?.photo_guide?.good_url}
        exampleBadUri={model?.photo_guide?.bad_url}
        onSaved={(m) => {
          setModel(m);
          setModelFailed(false);
        }}
        onBack={() => undefined}
        canDelete={hasPhoto}
        onDeleted={(m) => setModel(m)}
      />
      <ConfirmSheet
        ref={deleteRef}
        title="Удаление аккаунта"
        body={deleteBody}
        note="Аккаунт отключится сразу. 30 дней можно вернуть вход по этому номеру, но удалённое не вернётся. Часть записей храним дольше, где этого требует закон."
        link={{
          label: 'Сначала запросить копию данных ›',
          onPress: () => {
            deleteRef.current?.dismiss();
            nav.navigate('Feedback');
          },
        }}
        primaryLabel="Удалить аккаунт"
        cancelLabel="Не удалять"
        quietCancel
        onConfirm={onConfirmDelete}
        busy={deleting}
      />
    </Screen>
  );
}

function Row({
  title,
  value,
  onPress,
  first = false,
}: {
  title: string;
  value?: string;
  onPress: () => void;
  first?: boolean;
}) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={value ? `${title}: ${value}` : title}
      style={({ pressed }) => [styles.row, !first && styles.rowNext, pressed && styles.cellPressed]}
    >
      <Text style={styles.rowTitle}>{title}</Text>
      {value ? (
        <Text style={styles.rowValue} numberOfLines={1}>
          {value}
        </Text>
      ) : null}
      <Ionicons name="chevron-forward" size={18} color={color.muted} />
    </Pressable>
  );
}

// Затемнение кадра — как на стене «Сегодня» (`TodayScreen`, SHADE).
const SHADE = 'rgba(20,17,19,';
const ON_ACCENT_MUTED = 'rgba(255,255,255,0.84)';

const styles = StyleSheet.create({
  body: { paddingHorizontal: space.gutter, paddingTop: 4 },

  hero: { height: 300, borderRadius: 20, overflow: 'hidden', backgroundColor: color.surfaceSunk },
  heroWait: { opacity: 0.6 },
  heroShade: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    experimental_backgroundImage: `linear-gradient(${SHADE}0) 48%, ${SHADE}0.6) 100%)`,
  },
  glass: {
    position: 'absolute',
    top: 12,
    right: 12,
    height: 36,
    paddingHorizontal: 14,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    borderRadius: 18,
    backgroundColor: `${SHADE}0.45)`,
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.18)',
  },
  glassText: { fontFamily: font.semibold, fontSize: 14, color: color.white },
  heroFoot: {
    position: 'absolute',
    left: 18,
    right: 18,
    bottom: 16,
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 12,
  },
  heroNameCol: { flex: 1, gap: 2 },
  heroName: {
    fontFamily: font.display,
    fontSize: 30,
    lineHeight: 34,
    letterSpacing: -0.8,
    color: color.white,
  },
  heroSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: 'rgba(255,255,255,0.86)' },
  heroEdit: { minHeight: 44, justifyContent: 'center' },
  heroEditText: { fontFamily: font.semibold, fontSize: 14, color: color.white },

  heroEmpty: {
    height: 300,
    borderRadius: 20,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: '#c9b3bc',
    backgroundColor: color.surface,
    paddingTop: 16,
    paddingHorizontal: 18,
    paddingBottom: 18,
  },
  emptyHead: { flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
  inkName: { color: color.ink },
  inkText: { color: color.ink },
  emptySub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  emptyMid: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 8 },
  emptyTitle: { fontFamily: font.bold, fontSize: 17, lineHeight: 22, color: color.ink },
  emptyText: {
    maxWidth: 260,
    textAlign: 'center',
    fontFamily: font.regular,
    fontSize: 14,
    lineHeight: 20,
    color: color.muted,
  },
  addPhoto: {
    height: 48,
    borderRadius: 14,
    backgroundColor: color.btnBg,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
  addPhotoText: { fontFamily: font.semibold, fontSize: 15, color: color.white },

  fit: {
    marginTop: 10,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 16,
    overflow: 'hidden',
  },
  fitRow: { flexDirection: 'row' },
  fitRowNext: { borderTopWidth: 1, borderTopColor: color.line },
  fitCell: { flex: 1, minWidth: 0, gap: 1, paddingTop: 10, paddingBottom: 11, paddingHorizontal: 14 },
  fitWide: { flex: 1.7 },
  fitCellNext: { borderLeftWidth: 1, borderLeftColor: color.line },
  fitLabel: { fontFamily: font.semibold, fontSize: 12, lineHeight: 15, color: color.muted },
  fitValue: { fontFamily: font.bold, fontSize: 17, lineHeight: 22, color: color.ink },
  fitEmpty: { color: color.accentDeep },

  morning: { marginTop: 12, borderRadius: 18, backgroundColor: color.accentDeep, overflow: 'hidden' },
  morningHead: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingTop: 16,
    paddingHorizontal: 16,
    paddingBottom: 14,
  },
  morningText: { flex: 1, gap: 3 },
  morningTitle: {
    fontFamily: font.display,
    fontSize: 17,
    lineHeight: 22,
    letterSpacing: -0.3,
    color: color.white,
  },
  morningHint: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: ON_ACCENT_MUTED },
  accessRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingTop: 12,
    paddingBottom: 14,
    paddingLeft: 16,
    paddingRight: 12,
    borderTopWidth: 1,
    borderTopColor: 'rgba(255,255,255,0.22)',
  },
  accessPressed: { backgroundColor: 'rgba(255,255,255,0.08)' },
  accessTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.white },
  renew: {
    height: 36,
    paddingHorizontal: 16,
    borderRadius: 18,
    backgroundColor: color.surface,
    justifyContent: 'center',
  },
  renewText: { fontFamily: font.bold, fontSize: 14, color: color.primaryDeep },

  groupLabel: {
    marginTop: 20,
    marginBottom: 8,
    marginHorizontal: 4,
    fontFamily: font.semibold,
    fontSize: 13,
    lineHeight: 18,
    color: color.muted,
  },
  group: {
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 16,
    overflow: 'hidden',
  },
  groupGap: { marginTop: 12 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: 52, paddingHorizontal: 14 },
  rowNext: { borderTopWidth: 1, borderTopColor: color.line },
  rowTitle: { flex: 1, fontFamily: font.regular, fontSize: 16, lineHeight: 21, color: color.ink },
  rowValue: { maxWidth: '50%', fontFamily: font.regular, fontSize: 15, color: color.muted },
  cellPressed: { backgroundColor: color.surfaceSunk },
  answer: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  answerDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: color.accent },
  answerText: { fontFamily: font.regular, fontSize: 15, color: color.primaryDeep },

  invite: {
    marginTop: 12,
    minHeight: 60,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 10,
    paddingLeft: 16,
    paddingRight: 12,
    borderRadius: 16,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  inviteTitle: { fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: color.primaryDeep },
  inviteSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },

  signOut: { fontFamily: font.medium },
  phone: { fontFamily: font.regular, fontSize: 14, color: color.muted },

  foot: { marginTop: 18, alignItems: 'center' },
  deleteLink: { minHeight: 44, paddingHorizontal: 12, justifyContent: 'center' },
  deleteText: { fontFamily: font.regular, fontSize: 14, color: color.muted },
  version: { fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted },

  pressed: { opacity: 0.7 },
});
