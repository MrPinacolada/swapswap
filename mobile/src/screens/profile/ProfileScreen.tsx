import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useFocusEffect, useNavigation, useRoute } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as ImagePicker from 'expo-image-picker';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Switch, Text, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { getMyItems } from '../../api/items';
import { setMoodFaceConsent } from '../../api/style';
import { unlinkTelegram } from '../../api/telegram';
import { deleteAccount, removeAvatar, updateProfile, uploadAvatar } from '../../api/users';
import { getTryOnModel, setTryOnModelPreset } from '../../api/wardrobe';
import { GeoPicker } from '../../components/feed/GeoPicker';
import { AnimatedNumber } from '../../components/points/AnimatedNumber';
import { PromoCodeSheet } from '../../components/points/PromoCodeSheet';
import { AvatarCropper } from '../../components/profile/AvatarCropper';
import { AvatarPickerSheet } from '../../components/profile/AvatarPickerSheet';
import { EditFieldSheet } from '../../components/profile/EditFieldSheet';
import type { EditFieldHandle } from '../../components/profile/EditFieldSheet';
import { ReferralCard } from '../../components/profile/ReferralCard';
import { TgConnectSheet } from '../../components/telegram/TgConnectSheet';
import { countProfileVisitAndDecide, resetProfileVisits, TG_NUDGES } from '../../lib/tgNudge';
import { Button } from '../../components/ui/Button';
import { ConfirmSheet } from '../../components/ui/ConfirmSheet';
import { ItemsIcon } from '../../components/ui/icons';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import type { ModelPhotoHandle } from '../../components/wardrobe/ModelPhotoSheet';
import { ModelPhotoSheet } from '../../components/wardrobe/ModelPhotoSheet';
import type { ModelPickerHandle } from '../../components/wardrobe/ModelPickerScreen';
import { ModelPickerScreen } from '../../components/wardrobe/ModelPickerScreen';
import { pluralRu, pointsLabel } from '../../lib/format';
import { haptics } from '../../lib/haptics';
import { POINTS_NOT_MONEY } from '../../lib/pointsText';
import { unregisterForPush } from '../../lib/registerForPush';
import { connectTelegram, enableTelegramNotifications } from '../../lib/telegram';
import { tryOnFigureLine, wardrobeFetchFailure, WARDROBE_ENABLED } from '../../lib/wardrobe';
import type { WardrobeFetchFailure } from '../../lib/wardrobe';
import { NEW_ACCENT } from '../../lib/newAccent';
import { accessLine, nextLine, tryonsLeft } from '../../lib/access';
import { ACCESS_COPY } from '../../lib/payments';
import { useAccess } from '../../store/access';
import type { RootStackParamList } from '../../navigation/types';
import { useAuth } from '../../store/auth';
import { confirmDialog } from '../../store/dialog';
import { usePoints } from '../../store/points';
import { useProfile } from '../../store/profile';
import { useShopSearchRecents } from '../../store/shopSearchRecents';
import { useStyleTab } from '../../store/styleTab';
import { useFeedbackUnread } from '../../store/feedback';
import { useTelegram } from '../../store/telegram';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { TryOnModel } from '../../types/wardrobe';
import { useTabBarInset } from '../../navigation/FloatingTabBar';
import { openAccess } from '../../lib/accessOpen';

/** «1 вещь / 2 вещи / 5 вещей» — RU plural for the «Мои вещи» row subtitle. */
function pluralItems(n: number): string {
  const d = n % 10;
  const dd = n % 100;
  if (d === 1 && dd !== 11) return 'вещь';
  if (d >= 2 && d <= 4 && (dd < 10 || dd >= 20)) return 'вещи';
  return 'вещей';
}

/** «1 сделка / 2 сделки / 5 сделок» — RU plural for the rating «N сделок». */
function pluralDeals(n: number): string {
  const d = n % 10;
  const dd = n % 100;
  if (d === 1 && dd !== 11) return 'сделка';
  if (d >= 2 && d <= 4 && (dd < 10 || dd >= 20)) return 'сделки';
  return 'сделок';
}

/** Privacy marker heading a profile zone (B-04, UX R-4): an eye = visible to deal partners, an
 * eye-off = private to you. The icon carries the meaning, so the line reads as info, not body text —
 * and the two zones stay visually consistent (both left-aligned headers above their card). */
function ZoneLabel({ icon, text }: { icon: 'eye-outline' | 'eye-off-outline'; text: string }) {
  return (
    <View style={styles.zoneRow}>
      <Ionicons name={icon} size={15} color={color.muted} />
      <Text style={styles.zoneText}>{text}</Text>
    </View>
  );
}

export function ProfileScreen() {
  const tabBarInset = useTabBarInset(); // бар лежит поверх экрана стеклом
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  // SWAP 2.0: профиль — страница `Me` поверх вкладок (из шапки «Сегодня», ленты, «Что учитываю»),
  // ей нужен «‹». Во вкладке 1.x возвращаться некуда.
  const asPage = useRoute().name === 'Me';
  const signOut = useAuth((s) => s.signOut);
  const available = usePoints((s) => s.available);
  const held = usePoints((s) => s.held);
  const committed = usePoints((s) => s.committed);
  const pointsFailed = usePoints((s) => s.failed);
  const refresh = usePoints((s) => s.refresh);
  // B-04 public profile fields (+ B-03 city). All come from /users/me via the profile store.
  const name = useProfile((s) => s.name);
  const avatarUrl = useProfile((s) => s.avatarUrl);
  const bio = useProfile((s) => s.bio);
  const rating = useProfile((s) => s.rating);
  const dealsDone = useProfile((s) => s.dealsDone);
  const city = useProfile((s) => s.district);
  const publicHidden = useProfile((s) => s.publicHidden);
  const moodFace = useProfile((s) => s.moodFaceConsent);
  // Коллаж выключен на сервере — переключатель фото ни к чему не ведёт (tester 22.10, L-10).
  const collageOff = useStyleTab((s) => s.collage === 'off');
  const refreshProfile = useProfile((s) => s.refresh);
  const applyUser = useProfile((s) => s.applyUser);
  const setDistrict = useProfile((s) => s.setDistrict);
  const showToast = useToast((s) => s.show);
  const geoRef = useRef<BottomSheetModal>(null);
  const deleteRef = useRef<BottomSheetModal>(null);
  const avatarRef = useRef<BottomSheetModal>(null);
  const promoRef = useRef<BottomSheetModal>(null);
  // D-151: баланс перечитываем из журнала, а не прибавляем `points` локально.
  const onPromoRedeemed = useCallback(
    (points: number) => {
      promoRef.current?.dismiss();
      void refresh();
      haptics.commit();
      showToast(`+${pointsLabel(points)} по промокоду`);
    },
    [refresh, showToast],
  );
  const editRef = useRef<EditFieldHandle>(null);
  const [deleting, setDeleting] = useState(false);
  const [avatarBusy, setAvatarBusy] = useState(false);
  // B-04: picked image awaiting the circular cropper (uri + natural pixel size).
  const [cropSrc, setCropSrc] = useState<{ uri: string; w: number; h: number } | null>(null);
  // B-12: «Мои вещи» moved off the tab bar to this entry; count refreshes on focus.
  const [itemCount, setItemCount] = useState<number | null>(null);
  // §3.3: на ком примеряем. `null` — ещё не знаем; `modelFailure` отличает «не знаем» от
  // «не смогли узнать» — без этого различия строка вечно пульсировала бы скелетоном, ровно как
  // баланс до правки 2026-08-22 (см. комментарий у него ниже). Хранит не факт отказа, а его код:
  // 404 и всё остальное здесь значат разное (см. `figureAbsent` ниже).
  const [model, setModel] = useState<TryOnModel | null>(null);
  const [modelFailure, setModelFailure] = useState<WardrobeFetchFailure | null>(null);
  const [modelBusy, setModelBusy] = useState(false);
  const modelPickerRef = useRef<ModelPickerHandle>(null);
  const modelGuideRef = useRef<ModelPhotoHandle>(null);

  useEffect(() => {
    void refresh();
    void refreshProfile();
  }, [refresh, refreshProfile]);

  /** Каталог фигур + текущий выбор. Тянем на фокусе, а не один раз на монтировании: фигуру
   *  меняет и сам этот экран, и может поменять гардероб (там выбор всё ещё выпрыгивает сам,
   *  пока фигуры нет), и вернуться сюда с устаревшей подписью значит показать неправду о
   *  том, на ком человека сейчас показывают.
   *
   *  Флаг проверяем ЗДЕСЬ, а не только на разметке: `/wardrobe/*` за выключенным флагом отвечает
   *  404 (`require_wardrobe_enabled`), и запрос уходил бы при каждом заходе в профиль у всех, кому
   *  гардероб ещё не раскатан — ради строки, которой на экране нет. */
  const loadModel = useCallback(() => {
    if (!WARDROBE_ENABLED) return;
    getTryOnModel()
      .then((m) => {
        setModel(m);
        setModelFailure(null);
      })
      .catch((e: unknown) =>
        setModelFailure(wardrobeFetchFailure(e instanceof ApiClientError ? e.status : 0)),
      );
  }, []);

  useFocusEffect(
    useCallback(() => {
      getMyItems()
        .then((its) => setItemCount(its.length))
        .catch(() => undefined);
      loadModel();
    }, [loadModel]),
  );

  // D-72: непрочитанный ответ команды на обращение. Флаг серверный (курсор переживает
  // переустановку и второе устройство), поэтому освежаем его на фокусе, а не помним локально.
  const feedbackUnread = useFeedbackUnread((s) => s.unread);
  // Волна 6 (P1): строка «Доступ» — срок, оплаченный вперёд, остаток примерок; тап — экран доступа.
  const access = useAccess((s) => s.features);
  useFocusEffect(
    useCallback(() => {
      if (NEW_ACCENT) void useAccess.getState().refresh();
    }, []),
  );
  const refreshFeedbackUnread = useFeedbackUnread((s) => s.refresh);
  useFocusEffect(
    useCallback(() => {
      void refreshFeedbackUnread();
    }, [refreshFeedbackUnread]),
  );

  // D-55 PR-M1 (owner-размещение): при КАЖДОМ входе в профиль — шторка «подключи бота»,
  // пока не подключён. Статус освежается на фокусе (линковку завершает бот вне приложения).
  const tgLinked = useTelegram((s) => s.linked);
  // Привязан, но без согласия — бот молчит: строка обязана предлагать включить, а не
  // рапортовать «Подключено» (иначе фикс авто-привязки делает хуже, чем было).
  const tgNotify = useTelegram((s) => s.notify);
  const refreshTg = useTelegram((s) => s.refresh);
  const tgSheetRef = useRef<BottomSheetModal>(null);
  useFocusEffect(
    useCallback(() => {
      let alive = true;
      void refreshTg().then(async () => {
        if (!alive) return;
        // Не при каждом заходе, а на 1, 11, 21-м — профиль открывают по несколько раз за сессию,
        // и шторка поверх нужного экрана перестаёт читаться как предложение (owner 2026-09-02).
        // Подключённому не показываем вовсе и счётчик обнуляем: отвяжет бота — отсчёт с начала.
        if (useTelegram.getState().linked !== false) {
          void resetProfileVisits();
          return;
        }
        // Android: шторки нет вовсе, касса в приложении (TG_NUDGES, owner 2026-10-01).
        if (!TG_NUDGES) return;
        const show = await countProfileVisitAndDecide();
        if (alive && show) tgSheetRef.current?.present();
      });
      return () => {
        alive = false;
        tgSheetRef.current?.dismiss();
      };
    }, [refreshTg]),
  );
  const onTgSheetConnect = useCallback(() => {
    tgSheetRef.current?.dismiss();
    void connectTelegram('profile', showToast);
  }, [showToast]);
  const onSignOutPress = useCallback(() => {
    void confirmDialog({
      title: 'Выйти из аккаунта?',
      body: 'Чтобы вернуться, понадобится код по SMS на этот же номер. Вещи, баллы и сделки останутся на месте.',
      confirmLabel: 'Выйти',
      cancelLabel: 'Остаться',
    }).then((yes) => {
      if (!yes) return;
      // D-129: токен отвязываем ПОКА сессия жива — DELETE /push/register адресуется значением
      // токена и требует авторизации. После `signOut()` он получил бы 401, строка на сервере
      // пережила бы выход, и наш бэк продолжал бы слать в Google/Apple запросы с этим токеном:
      // трансграничная передача после того, как человек ушёл. Плюс на общем телефоне следующий
      // вошедший ловил бы уведомления о чужих сделках.
      //
      // Гонку с плохой сетью не ждём дольше полутора секунд: выход из аккаунта не имеет права
      // зависать. Не успели — токен переставится на нового владельца при его регистрации
      // (UNIQUE по токену на бэке), то есть худший случай ограничен и самопочиняется.
      void Promise.race([
        unregisterForPush(),
        new Promise((resolve) => setTimeout(resolve, 1500)),
      ]).then(() => signOut());
    });
  }, [signOut]);

  const onTgRowPress = useCallback(() => {
    if (tgLinked === true && !tgNotify) {
      void enableTelegramNotifications(showToast);
      return;
    }
    if (tgLinked === true) {
      // Отвязка (FR-7) — с явным подтверждением, без сюрпризов.
      void confirmDialog({
        title: 'Отключить Telegram?',
        body: 'Бот перестанет присылать уведомления.',
        confirmLabel: 'Отключить',
        cancelLabel: 'Оставить',
      }).then((yes) => {
        if (!yes) return;
        return unlinkTelegram()
          .then(() => {
            useTelegram.getState().markLinked(false);
            showToast('Telegram отключён');
          })
          .catch(() => showToast('Не удалось отключить. Попробуй ещё раз.'));
      });
    } else {
      void connectTelegram('profile', showToast);
    }
  }, [tgLinked, tgNotify, showToast]);

  // #41 opt-out: the switch shows «профиль виден»; public_hidden is the inverse. Persist + apply the
  // fresh User so the toggle reflects the server state (and other screens see it).
  const onTogglePublicVisible = useCallback(
    (visible: boolean) => {
      updateProfile({ public_hidden: !visible })
        .then(applyUser)
        .catch(() => showToast('Не удалось сохранить. Попробуй ещё раз.'));
    },
    [applyUser, showToast],
  );

  // Волна 5 (4.4): её фото в коллаже. Включить — только на M10⁰ (текст согласия и «На фото я
  // одна»), выключить — сразу: новые сборки без фото, прежние задачи с ним — в просьбу об удалении.
  const onToggleMoodFace = useCallback(
    (on: boolean) => {
      if (on) {
        nav.navigate('MoodConsent', { then: 'back' });
        return;
      }
      setMoodFaceConsent(false, false)
        .then(applyUser)
        .catch(() => showToast('Не удалось сохранить. Попробуй ещё раз.'));
    },
    [nav, applyUser, showToast],
  );

  const pickFrom = useCallback(
    async (source: 'gallery' | 'camera') => {
      avatarRef.current?.dismiss();
      try {
        if (source === 'camera') {
          const perm = await ImagePicker.requestCameraPermissionsAsync();
          if (!perm.granted) {
            showToast('Нужен доступ к камере');
            return;
          }
        }
        // Pick the raw image (quality 1 for crop fidelity), then frame it in our circular cropper —
        // expo-image-picker's own editor is square-only, not round.
        const opts: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 1 };
        const res =
          source === 'camera'
            ? await ImagePicker.launchCameraAsync(opts)
            : await ImagePicker.launchImageLibraryAsync(opts);
        if (res.canceled) return;
        const asset = res.assets[0];
        if (!asset?.width || !asset.height) return;
        setCropSrc({ uri: asset.uri, w: asset.width, h: asset.height });
      } catch (e) {
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось открыть фото');
      }
    },
    [showToast],
  );

  const onCropped = useCallback(
    async (croppedUri: string) => {
      setCropSrc(null);
      setAvatarBusy(true);
      try {
        const me = await uploadAvatar({ uri: croppedUri, name: 'avatar.jpg', type: 'image/jpeg' });
        applyUser(me);
        showToast('Фото обновлено');
      } catch (e) {
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось загрузить фото');
      } finally {
        setAvatarBusy(false);
      }
    },
    [applyUser, showToast],
  );

  const onRemoveAvatar = useCallback(async () => {
    avatarRef.current?.dismiss();
    try {
      applyUser(await removeAvatar());
      showToast('Фото удалено');
    } catch (e) {
      showToast(e instanceof ApiClientError ? e.message : 'Не получилось');
    }
  }, [applyUser, showToast]);

  const openNameEdit = () =>
    editRef.current?.open({
      field: 'name',
      title: 'Как тебя зовут',
      placeholder: 'Имя',
      value: name ?? '',
      maxLength: 40,
    });
  const openBioEdit = () =>
    editRef.current?.open({
      field: 'bio',
      title: 'О себе',
      placeholder: 'Как тебя зовут, откуда ты, в каком районе удобно встречаться',
      value: bio ?? '',
      maxLength: 120,
      multiline: true,
      hint: 'Пара слов, чтобы проще договориться о встрече.',
    });

  const onConfirmDelete = useCallback(() => {
    setDeleting(true);
    deleteAccount()
      .then(() => {
        deleteRef.current?.dismiss();
        // Недавние запросы поиска лежат только на устройстве: с удалением аккаунта уходят и
        // они. Выход их НЕ трогает (владелец 04.10): тот же человек вернётся к своим запросам.
        useShopSearchRecents.getState().clear();
        signOut(); // RootNavigator drops back to the consent / phone flow
      })
      .catch((e: unknown) => {
        deleteRef.current?.dismiss();
        if (e instanceof ApiClientError && e.status === 409) {
          showToast('Сначала заверши активные сделки.');
        } else {
          showToast('Не получилось удалить аккаунт. Попробуй позже.');
        }
      })
      .finally(() => setDeleting(false));
  }, [signOut, showToast]);

  /** Тап по строке фигуры. Пока каталог не доехал, открывать нечего: экран выбора без единой
   *  фигуры выглядит поломкой, а не ожиданием. Тап в этом состоянии повторяет запрос — то же
   *  поведение, что у «Повторить» под балансом, и та же причина: молчащая строка читается как
   *  сломанное приложение. */
  const onFigureRowPress = useCallback(() => {
    if (model == null) {
      loadModel();
      return;
    }
    modelPickerRef.current?.open();
  }, [model, loadModel]);

  /** §3.3: выбор готовой фигуры. Слейт отсюда НЕ перечитываем (в отличие от гардероба): образов на
   *  этом экране нет, а гардероб забирает и модель, и слейт своим рефетчем на фокусе.
   *
   *  Сегодняшний кадр новая фигура не переделывает — она применится в новые сутки (D-123). То
   *  есть человек, выбравший тут другую фигуру, до вечера видит образ на прежней, и это решение
   *  владельца, а не незакрытый рефетч. */
  const onPickPreset = useCallback(
    (presetId: string) => {
      setModelBusy(true);
      setTryOnModelPreset(presetId)
        .then((m: TryOnModel) => {
          setModel(m);
          setModelFailure(null);
        })
        // Сообщение сервера, если оно есть, а не глухое «попробуй ещё раз». Ручка стала
        // `ActiveUser` (security review, M-7): забаненному (D-22) она отвечает «Аккаунт временно
        // ограничен» — и звать его повторить тап значило бы гонять по кругу отказ, который сам
        // собой не пройдёт. Свой текст остаётся на сеть: у неё сообщения нет.
        .catch((e: unknown) =>
          showToast(
            e instanceof ApiClientError ? e.message : 'Не получилось выбрать. Попробуй ещё раз.',
          ),
        )
        .finally(() => setModelBusy(false));
    },
    [showToast],
  );

  const initial = (name?.trim()?.charAt(0) ?? '').toUpperCase();
  const itemsSub =
    itemCount === null
      ? 'Статусы и история'
      : itemCount === 0
        ? 'Пока пусто — отдай первую'
        : `${itemCount} ${pluralItems(itemCount)}`;
  // Фичи на сервере ещё нет: `/wardrobe/model` ответил 404. Клиентский флаг тут не помощник — он
  // впекается в бандл, а OTA нередко доезжает до людей раньше деплоя бэкенда, и серверный флаг
  // гардероба к тому же читается живьём. Тогда строка превращалась в вечно сломанную: «не удалось
  // загрузить, нажми, чтобы повторить» — на то, чего просто ещё нет. Это не поломка и чинить
  // человеку тут нечего, поэтому строки не показываем вовсе. Ровно так же ведёт себя лента образов
  // при том же 404 (`dailyEmptyFailureReason`) — один перекос обязан выглядеть одинаково.
  //
  // Только пока фигура НЕИЗВЕСТНА: если она уже показана, упавший рефетч не повод стирать правду и
  // тем более дёргать вёрстку исчезающей строкой.
  const figureAbsent = model == null && modelFailure === 'absent';
  // Подпись строки фигуры. Отказ говорит СЛОВАМИ и предлагает повтор: вечный скелетон здесь дал бы
  // ровно тот дефект, за который его убрали у баланса (owner-фидбэк 2026-08-22). Повтор честен —
  // сюда доходят только транзиентные отказы: `/wardrobe/model` стоит за `CurrentUser`, а не за
  // `ActiveUser`, то есть забаненному (D-22) она отвечает как всем.
  //
  // Порядок важен — сначала известное состояние, потом ошибка. Упавший РЕФЕТЧ (перезаход на экран
  // без сети) не должен стирать уже показанную правду: человек видел «показываем на твоём фото», а
  // получил бы «не удалось загрузить», хотя ничего не изменилось и фигура на месте.
  const figureLine =
    tryOnFigureLine(model) ??
    (modelFailure != null && modelFailure !== 'absent'
      ? 'Не удалось загрузить. Нажми, чтобы повторить'
      : null);
  // Своё фото — приватный кадр в подписанной ссылке; готовая фигура — публичный сток. Для миниатюры
  // разницы нет, обе лежат в `chosen_url`; важно только, что при отсутствии выбора он пуст, и тогда
  // на месте фото стоит глиф, а не средняя фигура: показать её значило бы выдать дефолт за выбор.
  const figureUri = model?.chosen_url ?? null;

  return (
    <Screen title="Профиль" onBack={asPage ? () => nav.goBack() : undefined}>
      <ScrollView contentContainerStyle={[styles.body, { paddingBottom: space.gutter + tabBarInset }]}>
        {/* B-04 public zone: avatar + name + reliability + «о себе». Shown to deal participants. */}
        <View style={styles.zone}>
          <ZoneLabel icon="eye-outline" text="Видят участники сделки" />
          <View style={styles.publicCard}>
          <Pressable
            style={styles.avatarWrap}
            onPress={() => avatarRef.current?.present()}
            disabled={avatarBusy}
            accessibilityRole="button"
            accessibilityLabel="Изменить фото профиля"
          >
            {avatarUrl ? (
              <Img uri={avatarUrl} style={styles.avatar} />
            ) : (
              <View style={[styles.avatar, styles.avatarEmpty]}>
                {initial ? <Text style={styles.avatarInitial}>{initial}</Text> : null}
              </View>
            )}
            {avatarBusy ? (
              <View style={styles.avatarBusy}>
                <ActivityIndicator color={color.white} />
              </View>
            ) : null}
            <View style={styles.avatarBadge}>
              <View style={styles.badgePlusH} />
              <View style={styles.badgePlusV} />
            </View>
          </Pressable>

          <Pressable style={styles.nameRow} onPress={openNameEdit} hitSlop={6}>
            <Text style={[styles.name, !name?.trim() ? styles.namePlaceholder : null]} numberOfLines={1}>
              {name?.trim() || 'Добавить имя'}
            </Text>
            <View style={styles.chevron} />
          </Pressable>

          <View style={styles.ratingBlock}>
            {rating == null || dealsDone == null ? (
              <Skeleton width={150} height={18} style={styles.ratingSkeleton} />
            ) : dealsDone < 3 ? (
              <Text style={styles.ratingNew}>Новый участник · сделок пока мало</Text>
            ) : (
              <Text style={styles.ratingValue}>
                {rating.toFixed(1)} · {dealsDone} {pluralDeals(dealsDone)}
              </Text>
            )}
          </View>

          <Pressable style={styles.bioBox} onPress={openBioEdit}>
            <Text style={[styles.bio, !bio?.trim() ? styles.bioPlaceholder : null]} numberOfLines={3}>
              {bio?.trim() || 'Расскажи о себе — пара слов помогут договориться о встрече.'}
            </Text>
          </Pressable>
          </View>
        </View>

        <View style={styles.zone}>
          <ZoneLabel icon="eye-off-outline" text="Только ты" />
          <View style={styles.balanceCard}>
          <Text style={styles.balanceLabel}>Баллы активности</Text>
          {/* B-02: скелетон, пока грузится (null), потом настоящее число.
              Но скелетон в RN — бесконечный цикл, он не умеет закончиться сам: когда загрузка
              упала, он пульсировал вечно и человек читал это как «приложение грузится»
              (owner-фидбэк 2026-08-22). Отказ теперь говорит словами. */}
          {available === null && pointsFailed ? (
            <>
              <Text style={styles.numUnknown}>—</Text>
              <Pressable onPress={() => void refresh()} hitSlop={8}>
                <Text style={styles.numRetry}>Не удалось загрузить. Повторить</Text>
              </Pressable>
            </>
          ) : available === null ? (
            <Skeleton width={96} height={46} style={styles.numSkeleton} />
          ) : (
            <AnimatedNumber value={available} style={styles.num} />
          )}
          <Text style={styles.balanceHelp}>Растут, когда твои вещи кто-то забирает.</Text>
          {/* D-14: mandatory non-monetary framing (ст. 572 ГК / ToS). Never кошелёк/счёт/деньги. */}
          <Text style={styles.balanceLegal}>{POINTS_NOT_MONEY}</Text>
          {/* D-151: тихий вход в промокоды. Не кнопка: для большинства это не действие дня. */}
          <Pressable
            style={styles.promoLink}
            onPress={() => promoRef.current?.present()}
            hitSlop={{ top: 13, bottom: 13, left: 12, right: 12 }}
            accessibilityRole="button"
            accessibilityLabel="Есть промокод?"
          >
            <Text style={styles.promoText}>Есть промокод?</Text>
          </Pressable>
          {/* #16: the reserve read as a second, quieter number with a lock — «холд вернётся».
              D-97: под ним — «занято заявками» (holds ещё нет, но request-гард эти баллы уже
              резервирует; без цифры отказ «в других заявках» противоречил бы профилю). */}
          {available !== null && (held > 0 || committed > 0) ? (
            <View style={styles.pillStack} pointerEvents="none">
              {held > 0 ? (
                <View
                  style={styles.heldPill}
                  accessibilityLabel={`${pointsLabel(held)} в резерве — вернётся после сделки`}
                >
                  <Ionicons name="lock-closed" size={12} color="rgba(255,255,255,0.55)" />
                  <Text style={styles.heldNum}>{held}</Text>
                </View>
              ) : null}
              {committed > 0 ? (
                <View
                  style={styles.heldPill}
                  accessibilityLabel={`${pointsLabel(committed)} занято твоими заявками`}
                >
                  <Ionicons name="hand-left" size={12} color="rgba(255,255,255,0.55)" />
                  <Text style={styles.heldNum}>{committed}</Text>
                </View>
              ) : null}
            </View>
          ) : null}
          </View>
        </View>

        {/* Твоя одежда — контентная группа: главные адресаты (объявления + гардероб) заметным
            блоком (owner 2026-07-25: 4 одинаковые карточки → 2 сгруппированных, контент vs настройки).
            С 2026-08-26 сюда же встала фигура примерки: она не «настройка приложения» вроде города
            или уведомлений, а часть той же истории про одежду — на ком её показывать. */}
        <View style={styles.group}>
          <Pressable
            style={({ pressed }) => [styles.contentRow, pressed && styles.rowPressed]}
            onPress={() => nav.navigate('MyItems')}
            accessibilityRole="button"
            accessibilityLabel="Моя одежда"
          >
            <View style={styles.contentIcon}>
              <ItemsIcon color={color.primaryDeep} />
            </View>
            <View style={styles.rowInfo}>
              <Text style={styles.rowTitle}>Моя одежда</Text>
              <Text style={styles.rowSub} numberOfLines={1}>
                {itemsSub}
              </Text>
            </View>
            <View style={styles.chevron} />
          </Pressable>

          {/* D-92-амендмент: строка «Гардероб» отсюда убрана — у гардероба теперь свой таб в нижнем
              баре. Дублировать вход было нельзя: тап по строке профиля переключал бы весь бар, и это
              читается как сбой навигации, а не как переход. Иконка `file-tray-stacked` уехала в таб
              вместе с ролью, символ остался тем же. */}

          {/* §3.3: ПОСТОЯННЫЙ вход в выбор фигуры примерки (2026-08-26).

              Чинит дыру, а не добавляет удобство. До этой строки экран выбора открывался ровно
              там, где `chosen_url == null`: сам выпрыгивал при входе в гардероб и звал строкой под
              лентой образов. То есть выбор был один и навсегда — промахнулся тапом по соседней
              фигуре (а выбор там без подтверждения, и делается вслепую, до первого рендера) и
              живёшь на чужом теле; своё фото после этого загрузить тоже нечем, второй путь входа
              не имеет вовсе. Обещание пикера «Поменять можно когда угодно» было неправдой.

              Почему здесь, а не в гардеробе. Фигура — постоянная личная настройка, а не действие
              над вещами, и ищут такое в профиле. В шапке гардероба круглая миниатюра человека
              читалась бы как аватар («мой профиль» справа сверху — слишком сильная конвенция), а в
              ленте «Твои образы» это был бы третий глагол в сантиметре от «Все образы» и «Собрать
              образ самой» — ровно те два похожих действия рядом, от которых лента уже уходила.

              Почему контентной строкой, а не в «Настройках» ниже: главное здесь — не глагол
              «сменить», а ответ «показываем вот на ком», и его несёт миниатюра. В лёгкой строке
              настроек (мут-глиф 19pt) картинке негде встать, а без неё строка снова про действие.

              За `WARDROBE_ENABLED`, как и ВСЕ остальные поверхности гардероба (таб, слайд онбординга,
              «В гардероб» в избранном). Флаг по умолчанию ВЫКЛЮЧЕН, раскатка поэтапная, а роутер
              `/wardrobe/*` за выключенным флагом отвечает 404 — то есть без гейта строка стояла бы у
              каждого, кому гардероб ещё не открыт, и вела бы в пустой экран выбора: тап, запрос,
              404, «не удалось загрузить». Разделитель прячется вместе со строкой, иначе под
              «Мои вещи» осталась бы висеть линия в никуда.

              `figureAbsent` — тот же гейт, но по факту, а не по флагу: бандл говорит «гардероб
              есть», а сервер отвечает 404 (перекос выката). Условие одно на строку и разделитель
              по той же причине — линия в никуда. */}
          {WARDROBE_ENABLED && !figureAbsent ? (
            <>
              <View style={styles.dividerContent} />
              <Pressable
                style={({ pressed }) => [styles.contentRow, pressed && styles.rowPressed]}
                onPress={onFigureRowPress}
                accessibilityRole="button"
                accessibilityLabel={
                  figureLine ? `Фигура для примерки. ${figureLine}` : 'Фигура для примерки'
                }
                accessibilityHint="Открывает выбор фигуры или своего фото"
              >
                <View style={styles.figureThumb}>
                  {figureUri ? (
                    <>
                      {/* Подложка тем же кадром, растянутая по горизонтали. Фигуры сняты в полный
                          рост (678×1200), и в кружок такая пропорция вписывается полоской шириной
                          в 23pt — по бокам оставались серые поля. Обрезать вместо этого нельзя:
                          от человека остаётся торс, по которому не понять ни какая это фигура, ни
                          своё это фото. `fill` тянет только по горизонтали, поэтому каждая строка
                          пикселей остаётся на своей высоте и тон на стыке сходится точно — тот же
                          приём, что на карточке образа дня (`TodayStrip`). */}
                      <Img uri={figureUri} style={styles.figureThumbBack} contentFit="fill" />
                      <Img uri={figureUri} style={styles.figureThumbImg} contentFit="contain" />
                    </>
                  ) : (
                    <Ionicons name="body-outline" size={20} color={color.primaryDeep} />
                  )}
                </View>
                <View style={styles.rowInfo}>
                  <Text style={styles.rowTitle}>Фигура для примерки</Text>
                  {figureLine == null ? (
                    <Skeleton
                      width={170}
                      height={11}
                      rounded={6}
                      style={styles.figureLineSkeleton}
                    />
                  ) : (
                    <Text style={styles.rowSub} numberOfLines={2}>
                      {figureLine}
                    </Text>
                  )}
                </View>
                <View style={styles.chevron} />
              </Pressable>
            </>
          ) : null}

          {NEW_ACCENT && access && (access.access_on || access.plan !== 'free') ? (
            <>
              <View style={styles.dividerContent} />
              <Pressable
                style={({ pressed }) => [styles.contentRow, pressed && styles.rowPressed]}
                onPress={() => void openAccess(nav, { trigger: 'profile' })}
                accessibilityRole="button"
                accessibilityLabel={`Доступ. ${accessLine(access) ?? 'Бесплатный доступ'}`}
              >
                <View style={styles.contentIcon}>
                  <Ionicons name="sparkles-outline" size={20} color={color.primaryDeep} />
                </View>
                <View style={styles.rowInfo}>
                  <Text style={styles.rowTitle}>{accessLine(access) ?? 'Бесплатный доступ'}</Text>
                  <Text style={styles.rowSub} numberOfLines={2}>
                    {access.plan === 'free'
                      ? ACCESS_COPY.profileFree
                      : [nextLine(access), `ещё ${tryonsLabel(tryonsLeft(access) ?? 0)}`]
                          .filter(Boolean)
                          .join(' · ')}
                  </Text>
                </View>
                {access.access_on && access.plan !== 'free' && !access.next_plan ? (
                  <Text style={styles.accessAction}>{ACCESS_COPY.renew}</Text>
                ) : null}
                <View style={styles.chevron} />
              </Pressable>
            </>
          ) : null}
        </View>

        {/* Настройки/поддержка — одной лёгкой плашкой (мут-иконки, 16/medium, плотнее), чтобы
            читалось как «настройки», а не как контент. Написать нам — рядом с утилитами (UX-gate). */}
        <Text style={styles.groupLabel}>Настройки</Text>
        <View style={styles.group}>
          <Pressable
            style={({ pressed }) => [styles.setRow, pressed && styles.rowPressed]}
            onPress={() => geoRef.current?.present()}
            accessibilityRole="button"
            accessibilityLabel="Сменить город"
          >
            <View style={styles.setIcon}>
              <Ionicons name="location-outline" size={19} color={color.muted} />
            </View>
            <Text style={styles.setTitle}>Город</Text>
            <View style={styles.setTrailing}>
              <Text style={styles.setValue} numberOfLines={1}>
                {city ?? 'не выбран'}
              </Text>
              <Ionicons name="chevron-forward" size={18} color={color.muted} />
            </View>
          </Pressable>

          {/* #41: opt-out of the public profile — «скрыть, что ещё отдаёшь». Default visible. */}
          <View style={styles.dividerSet} />
          <View style={styles.setRow}>
            <View style={styles.setIcon}>
              <Ionicons name="eye-outline" size={19} color={color.muted} />
            </View>
            <View style={styles.setToggleBody}>
              <Text style={styles.setTitleTight}>Показывать профиль</Text>
              <Text style={styles.setHint}>Другие увидят, что ты ещё отдаёшь</Text>
            </View>
            <Switch
              value={!publicHidden}
              onValueChange={onTogglePublicVisible}
              trackColor={{ true: color.primary, false: color.line }}
              thumbColor={color.white}
            />
          </View>

          {NEW_ACCENT && !collageOff ? (
            <>
              <View style={styles.dividerSet} />
              <View style={styles.setRow}>
                <View style={styles.setIcon}>
                  <Ionicons name="images-outline" size={19} color={color.muted} />
                </View>
                <View style={styles.setToggleBody}>
                  <Text style={styles.setTitleTight}>Моё фото в коллаже</Text>
                  <Text style={styles.setHint}>Мудборд рисует нейросеть с тобой на нём</Text>
                </View>
                <Switch
                  value={moodFace === true}
                  onValueChange={onToggleMoodFace}
                  trackColor={{ true: color.primary, false: color.line }}
                  thumbColor={color.white}
                  accessibilityLabel="Моё фото в коллаже мудборда"
                />
              </View>
            </>
          ) : null}

          {/* D-55 PR-M1: Telegram-бот — точка подключения И отвязки (FR-7: отвязка в профиле
              обязательна). Бейдж с бонусом манит, пока не подключён, но только там, где мы вообще
              зовём в бота: на Android касса в приложении, и строка там просто настройка. */}
          <View style={styles.dividerSet} />
          <Pressable
            style={({ pressed }) => [styles.setRow, pressed && styles.rowPressed]}
            onPress={onTgRowPress}
            accessibilityRole="button"
            accessibilityLabel="Уведомления в Telegram"
          >
            <View style={styles.setIcon}>
              <Ionicons name="paper-plane-outline" size={19} color={color.muted} />
            </View>
            <Text style={styles.setTitle}>Уведомления в Telegram</Text>
            <View style={styles.setTrailing}>
              {tgLinked === true && tgNotify ? (
                <Text style={styles.setValue}>Подключено</Text>
              ) : TG_NUDGES ? (
                <View style={styles.tgBadge}>
                  <Text style={styles.tgBadgeText}>+2 примерки</Text>
                </View>
              ) : null}
              <Ionicons name="chevron-forward" size={18} color={color.muted} />
            </View>
          </Pressable>

          {/* Play-P0 (D-63): список блокировок + «Разблокировать». */}
          <View style={styles.dividerSet} />
          <Pressable
            style={({ pressed }) => [styles.setRow, pressed && styles.rowPressed]}
            onPress={() => nav.navigate('BlockedUsers')}
            accessibilityRole="button"
            accessibilityLabel="Заблокированные"
          >
            <View style={styles.setIcon}>
              <Ionicons name="hand-left-outline" size={19} color={color.muted} />
            </View>
            <Text style={styles.setTitle}>Заблокированные</Text>
            <Ionicons name="chevron-forward" size={18} color={color.muted} />
          </Pressable>

          {/* D-72: «Написать нам» — канал багов/пожеланий и история ответов команды. */}
          <View style={styles.dividerSet} />
          <Pressable
            style={({ pressed }) => [styles.setRow, pressed && styles.rowPressed]}
            onPress={() => nav.navigate('Feedback')}
            accessibilityRole="button"
            accessibilityLabel={
              feedbackUnread ? 'Написать нам, есть новый ответ' : 'Написать нам'
            }
          >
            <View style={styles.setIcon}>
              <Ionicons name="chatbubble-ellipses-outline" size={19} color={color.muted} />
            </View>
            {/* Текст пункта НЕ меняется: «Написать нам» с ответом внутри остаётся «Написать
                нам». Про непрочитанное говорит точка — тот же приём и та же геометрия (8×8,
                accent), что у непрочитанного сообщения в таб-баре; счётчик тут не нужен. */}
            <Text style={styles.setTitle}>Написать нам</Text>
            {feedbackUnread === true ? <View style={styles.setUnreadDot} /> : null}
            <Ionicons name="chevron-forward" size={18} color={color.muted} />
          </Pressable>
        </View>

        {/* D-132: единственная точка входа в приглашения. Стоит перед выходом — внизу экрана,
            ниже всего, что человек сюда пришёл сделать. Блок «Как это работает» над ней убран
            владельцем 28.09 (выкат Shop). */}
        <ReferralCard />

        {/* S-02 (QA-отчёт 2026-08-20): выход был в один тап, без вопроса. Цена промаха здесь выше
            обычной — обратно пускает ТОЛЬКО код по SMS, а это платный звонок с капом 3 в сутки на
            номер (sms_max_requests_per_day): случайный тап мог оставить человека без входа до
            завтра. Рядом, на отключении Telegram, подтверждение стояло с самого начала. */}
        <Button label="Выйти" variant="ghost" onPress={onSignOutPress} />

        {/* Destructive, so it sits last and quiet (muted text-link, away from thumb-reach). */}
        <Pressable
          style={styles.deleteRow}
          onPress={() => deleteRef.current?.present()}
          hitSlop={8}
          accessibilityRole="button"
          accessibilityLabel="Удалить аккаунт"
        >
          <Text style={styles.deleteText}>Удалить аккаунт</Text>
        </Pressable>
      </ScrollView>

      <AvatarPickerSheet
        ref={avatarRef}
        hasAvatar={avatarUrl != null}
        onGallery={() => void pickFrom('gallery')}
        onCamera={() => void pickFrom('camera')}
        onRemove={() => void onRemoveAvatar()}
      />
      <EditFieldSheet ref={editRef} />
      {cropSrc ? (
        <AvatarCropper
          uri={cropSrc.uri}
          imageW={cropSrc.w}
          imageH={cropSrc.h}
          onCancel={() => setCropSrc(null)}
          onDone={(u) => void onCropped(u)}
        />
      ) : null}
      <GeoPicker ref={geoRef} onPicked={(c) => setDistrict(c)} />
      {/* Те же две поверхности, что живут в гардеробе, вторым экземпляром. Копия сознательная:
          общий владелец потребовал бы поднять состояние модели над табами ради двух экранов, а
          RN-`Modal` монтируется там, где стоит, и переиспользовать чужой экземпляр через табы
          нельзя. Контракт пропсов у обеих один — расходиться тут нечему, кроме того, что гардероб
          после выбора ещё перечитывает слейт (у него на экране есть что перерисовывать).

          Под тем же флагом, что и строка выше: открыть их без строки нечем, а два `Modal` в дереве
          профиля у всех, кому гардероб не раскатан, — просто мёртвый вес. */}
      {WARDROBE_ENABLED ? (
        <>
          <ModelPickerScreen
            ref={modelPickerRef}
            presets={model?.presets ?? []}
            chosenPresetId={model?.chosen_preset_id ?? null}
            ownPhotoUri={model?.chosen_preset_id == null ? (model?.chosen_url ?? null) : null}
            onPickPreset={onPickPreset}
            onUseOwnPhoto={() => modelGuideRef.current?.open()}
            busy={modelBusy}
          />
          <ModelPhotoSheet
            ref={modelGuideRef}
            exampleGoodUri={model?.photo_guide?.good_url}
            exampleBadUri={model?.photo_guide?.bad_url}
            onSaved={(m) => {
              setModel(m);
              setModelFailure(null);
            }}
            onBack={() => modelPickerRef.current?.open()}
            canDelete={NEW_ACCENT && model != null && model.chosen_preset_id == null && model.chosen_url != null}
            onDeleted={(m) => setModel(m)}
          />
        </>
      ) : null}
      <TgConnectSheet ref={tgSheetRef} onConnect={onTgSheetConnect} />
      <PromoCodeSheet ref={promoRef} onRedeemed={onPromoRedeemed} />
      <ConfirmSheet
        ref={deleteRef}
        title="Удалить аккаунт?"
        body="История и баллы пропадут. Это необратимо."
        primaryLabel="Да, удалить аккаунт"
        cancelLabel="Не удалять"
        onConfirm={onConfirmDelete}
        busy={deleting}
      />
    </Screen>
  );
}

function tryonsLabel(n: number): string {
  return `${n} ${pluralRu(n, 'примерка', 'примерки', 'примерок')}`;
}

const styles = StyleSheet.create({
  body: { padding: space.gutter, gap: 16 },

  // ── B-04 public profile card ──
  publicCard: {
    backgroundColor: color.surface,
    borderRadius: radius.block,
    borderWidth: 1,
    borderColor: color.line,
    padding: 22,
    alignItems: 'center',
    gap: 10,
  },
  avatarWrap: { width: 92, height: 92 },
  avatar: { width: 92, height: 92, borderRadius: 46 },
  avatarEmpty: { backgroundColor: color.primarySoft, alignItems: 'center', justifyContent: 'center' },
  avatarInitial: { fontFamily: font.display, fontSize: 34, color: color.white, letterSpacing: -1 },
  avatarBusy: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: 46,
    backgroundColor: 'rgba(39,33,40,0.45)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarBadge: {
    position: 'absolute',
    right: -2,
    bottom: -2,
    width: 30,
    height: 30,
    borderRadius: 15,
    backgroundColor: color.primaryDeep,
    borderWidth: 3,
    borderColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badgePlusH: { position: 'absolute', width: 11, height: 2, borderRadius: 1, backgroundColor: color.white },
  badgePlusV: { position: 'absolute', width: 2, height: 11, borderRadius: 1, backgroundColor: color.white },
  nameRow: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: 2, maxWidth: '100%' },
  name: { fontFamily: font.bold, fontSize: 20, color: color.ink, letterSpacing: -0.3 },
  namePlaceholder: { color: color.muted, fontFamily: font.medium },
  ratingBlock: { alignItems: 'center', gap: 3 },
  ratingSkeleton: { marginTop: 2 },
  ratingValue: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  ratingNew: { fontFamily: font.medium, fontSize: 15, color: color.muted },
  bioBox: {
    alignSelf: 'stretch',
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.md,
    paddingVertical: 12,
    paddingHorizontal: 14,
    marginTop: 4,
  },
  bio: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.ink, textAlign: 'center' },
  bioPlaceholder: { color: color.muted },
  // Zone = a privacy label header + its card, kept tight (gap 8); the body's gap 16 separates zones.
  zone: { gap: 8 },
  zoneRow: { flexDirection: 'row', alignItems: 'center', gap: 7, paddingLeft: 2 },
  zoneText: { fontFamily: font.medium, fontSize: 12.5, color: color.muted, letterSpacing: 0.2 },

  // ── balance (private) ──
  balanceCard: { backgroundColor: color.ink, borderRadius: radius.block, padding: 24, gap: 4 },
  balanceLabel: { color: 'rgba(255,255,255,0.62)', fontFamily: font.semibold, fontSize: 13, letterSpacing: 0.3 },
  num: { color: color.white, fontFamily: font.display, fontSize: 52, lineHeight: 58, letterSpacing: -1 },
  numSkeleton: { backgroundColor: 'rgba(255,255,255,0.16)', marginTop: 6, marginBottom: 6 },
  // Отказ на залитом блоке: цифра держит место числа (тот же кегль), подпись под ней — тише,
  // но кликабельна. Прочерк вместо пульсации — единственная честная форма «я не знаю».
  numUnknown: { color: 'rgba(255,255,255,0.5)', fontFamily: font.display, fontSize: 52, lineHeight: 58, letterSpacing: -1 },
  numRetry: {
    color: 'rgba(255,255,255,0.72)',
    fontFamily: font.semibold,
    fontSize: 13,
    textDecorationLine: 'underline',
    marginTop: 2,
  },
  // #16: the frozen reserve — a quieter second number with a lock, top-right of the drenched block.
  pillStack: { position: 'absolute', top: 20, right: 20, gap: 6, alignItems: 'flex-end' },
  heldPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    backgroundColor: 'rgba(255,255,255,0.12)',
    borderRadius: radius.pill,
    paddingHorizontal: 10,
    paddingVertical: 5,
  },
  heldNum: { color: 'rgba(255,255,255,0.72)', fontFamily: font.semibold, fontSize: 14 },
  balanceHelp: { color: 'rgba(255,255,255,0.7)', fontFamily: font.regular, fontSize: 14, lineHeight: 20, marginTop: 4 },
  promoLink: { alignSelf: 'flex-start', marginTop: 10 },
  promoText: { color: 'rgba(255,255,255,0.7)', fontFamily: font.medium, fontSize: 14, lineHeight: 20 },
  balanceLegal: {
    color: 'rgba(255,255,255,0.78)',
    fontFamily: font.medium,
    fontSize: 13,
    lineHeight: 19,
    marginTop: 12,
    paddingTop: 12,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: 'rgba(255,255,255,0.18)',
  },

  // ── grouped lists (owner 2026-07-25): контент vs настройки — вместо стены одинаковых карточек ──
  group: {
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: color.line,
    overflow: 'hidden', // держит press-подсветку и разделители в скруглённых углах
  },
  groupLabel: { fontFamily: font.medium, fontSize: 13, color: color.muted, marginLeft: 4, marginTop: 2 },
  rowPressed: { backgroundColor: color.surfaceSunk },
  // Контент-строки — заметные (роз-иконка в кружке, 17/semibold + сабтайтл): главные адресаты.
  contentRow: { flexDirection: 'row', alignItems: 'center', gap: 14, paddingVertical: 15, paddingHorizontal: 18 },
  contentIcon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: color.surfaceSunk,
    alignItems: 'center',
    justifyContent: 'center',
  },
  rowInfo: { flex: 1 },
  // Тот же кружок 40pt, что у соседней строки, — форма списка одна на все строки. Пробовали иначе
  // и откатили: плитка по пропорции фигуры (27×48) полей не давала, но рядом с кружком читалась
  // инородно, «странная форма» (owner 27.08). Полосы по бокам вместо этого закрывает подложка —
  // см. комментарий у разметки.
  figureThumb: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: color.surfaceSunk,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  figureThumbBack: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0 },
  figureThumbImg: { width: '100%', height: '100%' },
  figureLineSkeleton: { marginTop: 5 },
  rowTitle: { color: color.ink, fontFamily: font.semibold, fontSize: 17 },
  accessAction: { marginRight: 6, color: color.primaryDeep, fontFamily: font.semibold, fontSize: 15 },
  rowSub: { color: color.muted, fontFamily: font.medium, fontSize: 13, marginTop: 2 },
  dividerContent: { height: StyleSheet.hairlineWidth, backgroundColor: color.line, marginLeft: 72 },
  // Настройка-строки — легче (мут-глиф без кружка, 16/medium, плотнее): читается как «настройки».
  setRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 12,
    paddingHorizontal: 16,
    minHeight: 52,
  },
  setIcon: { width: 24, alignItems: 'center' },
  setToggleBody: { flex: 1 },
  setTitle: { flex: 1, fontFamily: font.medium, fontSize: 16, color: color.ink },
  setTitleTight: { fontFamily: font.medium, fontSize: 16, color: color.ink },
  setHint: { fontFamily: font.regular, fontSize: 12.5, lineHeight: 17, color: color.muted, marginTop: 1 },
  setTrailing: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  setValue: { fontFamily: font.medium, fontSize: 15, color: color.muted, maxWidth: 150 },
  // D-55 PR-M1: бейдж-манок бонуса за подключение бота (пока не подключён).
  tgBadge: {
    backgroundColor: color.accentTint,
    borderRadius: radius.pill,
    paddingVertical: 3,
    paddingHorizontal: 9,
  },
  tgBadgeText: { fontFamily: font.semibold, fontSize: 12, color: color.accentDeep },
  // D-72: точка непрочитанного ответа. Садится в трейлинг строки, рядом с шевроном — там же,
  // где у соседних строк живут «Подключено» и бейдж бонуса, так что новой геометрии не заводим.
  // Окантовки полотном (как в таб-баре) здесь нет: она нужна, когда точка лежит ПОВЕРХ иконки,
  // а в строке меню ей нечего разделять. Отступы приходят от `gap` строки.
  setUnreadDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: color.accent },
  dividerSet: { height: StyleSheet.hairlineWidth, backgroundColor: color.line, marginLeft: 52 },
  chevron: {
    width: 7,
    height: 7,
    borderTopWidth: 2,
    borderRightWidth: 2,
    borderColor: color.primaryDeep,
    transform: [{ rotate: '45deg' }],
  },
  deleteRow: { minHeight: 44, alignItems: 'center', justifyContent: 'center', marginTop: 4 },
  deleteText: { color: color.muted, fontFamily: font.medium, fontSize: 14 },
});
