import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

import { getCategories } from '../../api/categories';
import { ApiClientError } from '../../api/client';
import { createItem } from '../../api/items';
import type { PhotoFile } from '../../api/items';
import { detectVision } from '../../api/vision';
import { updateDistrict } from '../../api/users';
import { CategoryPicker } from '../../components/category/CategoryPicker';
import { GeoPicker } from '../../components/feed/GeoPicker';
import { KidsBackdrop, KidsWordmark } from '../../components/kids/KidsIdentity';
// Type-only import (erased at runtime → does NOT load the map module). The component itself is
// required lazily below so Expo Go never imports react-native-yamap-plus (which crashes on import).
import type { PickupPoint } from '../../components/upload/PickupLocationPicker';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import { cityCenter, resolveCity } from '../../lib/cityCenters';
import { conditionOptions } from '../../lib/itemText';
import { MAPS_ENABLED } from '../../lib/maps';
import { MAX_PHOTOS, pickItemPhotos, rotateJpeg } from '../../lib/pickItemPhotos';
import type { RootStackParamList } from '../../navigation/types';
import { confirmDialog, notifyDialog } from '../../store/dialog';
import { useFeedMode } from '../../store/feedMode';
import { useItemSent } from '../../store/itemSent';
import { useProfile } from '../../store/profile';
import { color, font, radius, space } from '../../theme';
import type { CategoryCatalog } from '../../types/category';
import type { ItemCondition } from '../../types/item';

// B-55: lazy — PickupLocationPicker statically imports react-native-yamap-plus, whose barrel
// crashes Expo Go on import. Require it only when maps are enabled (dev-client + key); null in Expo
// Go, where the «Место передачи» row is hidden anyway.
const PickupLocationPicker: typeof import('../../components/upload/PickupLocationPicker').PickupLocationPicker | null =
  MAPS_ENABLED
    ? // eslint-disable-next-line @typescript-eslint/no-require-imports
      require('../../components/upload/PickupLocationPicker').PickupLocationPicker
    : null;

export function UploadItemScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  // B-55: anchor the pickup map on the user's own city (not a hardcoded Moscow) when no pin is set.
  const district = useProfile((s) => s.district);
  const setDistrict = useProfile((s) => s.setDistrict);
  const profileName = useProfile((s) => s.name);
  const geoRef = useRef<BottomSheetModal>(null);
  // D-83 §5.2/§5.4: загрузка ОБЩАЯ, разный только вход. Слой красит хром и открывает пикер на
  // детской группе — он ничего не запрещает: «разбираю шкаф целиком» остаётся главным сценарием,
  // и там в одной стопке и своё, и детское.
  const kids = useFeedMode((s) => s.kids);
  const [photos, setPhotos] = useState<PhotoFile[]>([]);
  // uri кадра, который сейчас поворачивается (или null). Строка, а не boolean: спиннер должен
  // висеть на СВОЁМ превью, а не на всех сразу.
  const [rotating, setRotating] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [catalog, setCatalog] = useState<CategoryCatalog | null>(null);
  const [catId, setCatId] = useState<number | null>(null);
  const [catOpen, setCatOpen] = useState(false);
  // D-67 photo auto-detect (feed flow). `detecting` drives the transient «определяем…» hint;
  // `detectedGroup` pre-positions the CategoryPicker on the detected type-group (atomic is NEVER
  // auto-picked — the price safety-gate). titleTouched (a ref, not state — read inside async
  // callbacks) blocks overwriting anything the user typed; detectSeq invalidates a stale in-flight
  // result (only the first photo triggers, but this also cancels on form reset).
  const [detecting, setDetecting] = useState(false);
  const [detectedGroup, setDetectedGroup] = useState<string | null>(null);
  const titleTouched = useRef(false);
  const detectSeq = useRef(0);
  // B-05: user-declared condition (no default — forces a deliberate choice, UX-1) + optional note.
  const [condition, setCondition] = useState<ItemCondition | null>(null);
  const [note, setNote] = useState('');
  const [size, setSize] = useState<string | null>(null); // D-52: optional, category-conditional
  // B-55: optional precise pickup point + the full-screen map picker's visibility.
  const [pin, setPin] = useState<PickupPoint | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  // Reset to a blank form — supports batch decluttering («Добавить ещё вещь»), the core upload
  // journey the UX gate flagged (people empty a wardrobe in one sitting, not one item per session).
  const resetForm = () => {
    setPhotos([]);
    setTitle('');
    setCatId(null);
    setCondition(null);
    setNote('');
    setSize(null);
    setPin(null);
    // D-67: invalidate any in-flight detect + clear its transient state for the next item.
    detectSeq.current += 1;
    setDetecting(false);
    setDetectedGroup(null);
    titleTouched.current = false;
  };

  // D-67: one auto-detect on the FIRST photo of a fresh form. Fill-only-if-empty — applies the
  // title only to an untouched, empty field (functional setState reads the live value, not a stale
  // closure) and remembers the group to pre-open the picker. Any failure is swallowed (the endpoint
  // fails-to-empty).
  //
  // Раньше у спиннера был отдельный потолок в 6с «чтобы медленный вызов не запер подсказку». Он
  // врал: индикатор гас, а запрос шёл дальше (у apiForm было 120с), и название появлялось в поле
  // секундами позже, будто само по себе — owner 2026-08-21: «лоадер пропадает сильно раньше, чем
  // в инпуте появится название». Теперь индикатор привязан к запросу, а от зависания защищает
  // сам запрос (DETECT_TIMEOUT_MS в api/vision.ts). Подсказка не блокирует форму, так что честное
  // ожидание ничего не стоит: остальные поля заполняются параллельно.
  const runDetect = (photo: PhotoFile) => {
    const seq = (detectSeq.current += 1);
    setDetecting(true);
    detectVision(photo, 'feed')
      .then((res) => {
        if (detectSeq.current !== seq) return; // superseded (reset / newer trigger)
        const suggestedTitle = res.title;
        if (suggestedTitle) {
          setTitle((prev) => (!titleTouched.current && prev.trim() === '' ? suggestedTitle : prev));
        }
        if (res.group_key) setDetectedGroup(res.group_key);
      })
      .catch(() => undefined) // best-effort: no suggestion, user fills manually
      .finally(() => {
        if (detectSeq.current === seq) setDetecting(false);
      });
  };

  useEffect(() => {
    getCategories()
      .then(setCatalog)
      .catch(() => undefined);
  }, []);

  // D-67: on unmount, invalidate any in-flight detect (его результат уже некуда применять).
  useEffect(
    () => () => {
      detectSeq.current += 1;
    },
    [],
  );

  const pick = async () => {
    const remaining = MAX_PHOTOS - photos.length;
    if (remaining <= 0) {
      void notifyDialog({ title: 'Уже 5 фото', body: 'Можно прикрепить до 5 фото — этого достаточно.' });
      return;
    }
    // B-29 multi-select + HEIC→JPEG encode live in the shared helper (reused by B-39 resubmit).
    const { photos: added, skippedBig, canceled } = await pickItemPhotos(remaining);
    if (canceled) return;
    if (added.length) {
      const wasEmpty = photos.length === 0;
      const first = added[0];
      setPhotos((prev) => [...prev, ...added].slice(0, MAX_PHOTOS));
      if (wasEmpty && first) runDetect(first); // D-67: detect on the first photo only
    }
    if (skippedBig) {
      void notifyDialog({
        title: 'Некоторые фото слишком большие',
        body: 'Каждое фото — до 8 МБ, крупные пропущены.',
      });
    } else if (!added.length) {
      void notifyDialog({ title: 'Не получилось открыть фото', body: 'Попробуй другие фото.' });
    }
  };

  // Owner 2026-07-25 (#2): убрать уже добавленное фото (крестик на превью). Просто фильтруем —
  // detect повторно не гоняем (он best-effort и уже отработал / не нужен для удаления).
  const removePhoto = (uri: string) => {
    setPhotos((prev) => prev.filter((p) => p.uri !== uri));
  };

  // Owner 2026-08-01: снятое боком нечем было поправить — приходилось перефотографировать.
  // Поворот на 90° по часовой, кадр заменяется НА СВОЁМ МЕСТЕ: первое фото идёт обложкой, и
  // подмена порядка утащила бы вещь в ленту не тем кадром.
  const rotatePhoto = async (uri: string) => {
    if (rotating) return; // перекодирование не мгновенное; второй тап дал бы гонку и дубль
    setRotating(uri);
    try {
      const turned = await rotateJpeg(uri);
      setPhotos((prev) => prev.map((p) => (p.uri === uri ? turned : p)));
    } catch {
      // Не вышло повернуть — оставляем как было. Кадр валиден, вещь публикуется, ругаться не на что.
    } finally {
      setRotating(null);
    }
  };

  const promptForName = () => {
    void confirmDialog({
      title: 'Как тебя зовут?',
      body: 'Получатели должны видеть, кто отдаёт вещь. Добавь имя в профиле — и возвращайся.',
      confirmLabel: 'В профиль',
      danger: false, // переход в профиль — не деструктив
    }).then((go) => {
      if (go) nav.navigate('Tabs', { screen: 'Profile' });
    });
  };

  // The actual publish. Callable straight from «Отдать даром» (user already has a city) or right
  // after the city sheet resolves one. The form is validated by `ready` before either path fires.
  const publish = async () => {
    if (catId == null || condition == null) return;
    setBusy(true);
    try {
      await createItem({
        categoryId: catId,
        title: title.trim(),
        declaredCondition: condition,
        conditionNote: note.trim() || undefined,
        size: size ?? undefined, // D-52: optional
        photos,
        pinLat: pin?.lat,
        pinLon: pin?.lon,
      });
      // Owner-directed (#5): без промежуточного экрана «Проверяем» — сразу в «Мои вещи», где
      // карточка PENDING уже живёт и сама обновится вердиктом (WS item:moderated / focus-refetch).
      // Хаптику даёт сам экран благодарности — здесь она была бы вторым ударом подряд.
      // peak `moment` остаётся зарезервирован за двумя социальными пиками.
      useItemSent.getState().show({ title: title.trim() || null, photo: photos[0]?.uri ?? null });
      nav.navigate('MyItems');
      resetForm();
    } catch (e) {
      // Backend rejects publishing if the user never agreed to trans-border photo moderation.
      // Grant is normally given at registration; explain how to fix it if it ever fires here.
      if (e instanceof ApiClientError && e.code === 'profile_name_required') {
        promptForName(); // серверный бэкстоп пре-флайта (имя могли стереть с другого устройства)
      } else if (e instanceof ApiClientError && e.code === 'trans_border_consent_required') {
        // Ничего не показываем: карточку согласия уже поднял <TransBorderConsentHost/> (её
        // открывает api/client по коду ошибки). Здесь раньше был алерт, звавший «включить в
        // настройках профиля» — экрана с таким переключателем не существует, и человек,
        // снявший галку на гейте, запирался без единого пути назад (owner 2026-08-06).
      } else if (e instanceof ApiClientError && e.code === 'geo_consent_required') {
        // The pin is optional — drop it and let the user publish with a city-level location instead.
        setPin(null);
        void notifyDialog({
          title: 'Нужно согласие на геолокацию',
          body: 'Чтобы отметить место на карте, включи согласие на геолокацию в настройках. Пока опубликуем вещь без точки — она привяжется к твоему городу.',
        });
      } else {
        void notifyDialog({
          title: 'Не получилось загрузить',
          body: e instanceof Error ? e.message : 'Попробуй ещё раз.',
        });
      }
    } finally {
      setBusy(false);
    }
  };

  // B-55 (owner-directed): giving needs a city — the item inherits it, and without one it lands in
  // no feed. If the user has no city yet: derive it from the map pin they dropped (its city becomes
  // theirs), else open the city sheet and publish once they pick. The feed gates on a city too.
  const submit = async () => {
    if (catId == null || condition == null) return;
    // Owner 2026-07-24: публикация требует имени (получатели видят, кто отдаёт). Пре-флайт до
    // тяжёлого multipart-POST; бэк всё равно авторитетен (403 profile_name_required в catch).
    if (!profileName?.trim()) {
      promptForName();
      return;
    }
    if (district == null) {
      const derived = pin ? resolveCity(pin.lat, pin.lon) : null;
      if (derived != null) {
        try {
          await updateDistrict(derived);
          setDistrict(derived);
        } catch {
          geoRef.current?.present();
          return;
        }
      } else {
        geoRef.current?.present(); // no city + no usable pin → pick one, then publish
        return;
      }
    }
    await publish();
  };

  const ready =
    photos.length > 0 && title.trim().length > 0 && catId != null && condition != null;
  // D-52: the chosen category's size axis (null = one-size → no step). `size` stays OUT of `ready`
  // — it's optional (ux: forcing it kills upload conversion); «Не важно» is a valid end state.
  const sizeScale = catalog?.categories.find((c) => c.id === catId)?.size_scale ?? null;
  const sizeOptions = sizeScale ? (catalog?.size_scales[sizeScale] ?? []) : [];
  // D-67: name of the auto-detected type-group — a nudge toward the pre-positioned picker, shown
  // only until the user actually picks a category (atomic is never auto-selected: price safety-gate).
  const detectedGroupName =
    detectedGroup != null
      ? (catalog?.groups.find((g) => g.key === detectedGroup)?.name ?? null)
      : null;
  return (
    <Screen
      title="Отдать вещь"
      // Паттерн приглушён: здесь текст лежит ПРЯМО на фоне (подписи формы — `color.muted`,
      // запас по контрасту небольшой), в отличие от ленты, где поверх лежат непрозрачные карточки.
      background={<KidsBackdrop active={kids} strength={0.4} />}
      titleAccessory={kids ? <KidsWordmark size={16} /> : null}
    >
      {/* automaticallyAdjustKeyboardInsets — iOS-only: клавиатура не накрывает инпуты формы
          (Android ужимается сам через adjustResize). */}
      <ScrollView
        contentContainerStyle={styles.scroll}
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
      >
        {/* Owner 2026-07-24: рамка ожиданий ДО съёмки — что сюда несут и каким должно быть фото
            (в паре с хард-баром нейромодерации по качеству кадра). */}
        <View style={styles.guide}>
          <Text style={styles.guideTitle}>Что можно отдавать</Text>
          {/* D-83: в детском слое едут ещё игрушки и книги — «постиранные» про них не работает. */}
          <Text style={styles.guideBody}>
            {kids
              ? 'Чистую одежду, целые игрушки и книги в хорошем состоянии.'
              : 'Чистые, постиранные вещи в хорошем состоянии.'}
          </Text>
          {/* Требования к кадру вынесены под свой заголовок (owner 2026-08-01): раньше они шли
              одной строкой в общем списке и читались как пожелание, а не как условие. */}
          <Text style={[styles.guideTitle, styles.guideTitleNext]}>Фото</Text>
          <Text style={styles.guideBody}>
            Только один предмет в кадре · вещь целиком · простой светлый фон · хороший свет
          </Text>
        </View>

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
                <View key={p.uri} style={styles.thumbWrap}>
                  <Image source={{ uri: p.uri }} style={styles.thumb} />
                  <Pressable
                    onPress={() => removePhoto(p.uri)}
                    hitSlop={8}
                    style={styles.thumbRemove}
                    accessibilityRole="button"
                    accessibilityLabel="Удалить фото"
                  >
                    <Ionicons name="close" size={15} color={color.white} />
                  </Pressable>
                  {/* Поворот — в НИЖНЕМ углу, по диагонали от крестика: две кнопки в одном углу
                      превью 84px попадают под один палец, и вместо поворота человек удалит кадр. */}
                  <Pressable
                    onPress={() => void rotatePhoto(p.uri)}
                    hitSlop={8}
                    disabled={rotating != null}
                    style={styles.thumbRotate}
                    accessibilityRole="button"
                    accessibilityLabel="Повернуть фото на 90 градусов"
                  >
                    {rotating === p.uri ? (
                      <ActivityIndicator size="small" color={color.white} />
                    ) : (
                      <Ionicons name="refresh" size={15} color={color.white} />
                    )}
                  </Pressable>
                </View>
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

        {/* D-67: transient hint while the first photo is auto-detecting category + title. */}
        {detecting ? (
          <View style={styles.detectRow}>
            <ActivityIndicator size="small" color={color.primary} />
            <Text style={styles.hint}>Определяем категорию и название…</Text>
          </View>
        ) : null}

        {/* B-34: «Название» first — «назови → опиши» (ux gate). Own labelled section, kept distinct
            from the condition note below (B-21: they used to read as unlabeled twins). */}
        <Text style={styles.label}>Название</Text>
        <View style={styles.inputBox}>
          <TextInput
            style={styles.inputText}
            placeholder={kids ? 'Например: комбинезон Reima, 92 см' : 'Например: джинсы Zara, тёмно-синие'}
            placeholderTextColor={color.muted}
            value={title}
            onChangeText={(t) => {
              titleTouched.current = true; // D-67: правка руками → подсказка её не перезатрёт
              setTitle(t);
            }}
            maxLength={60}
          />
        </View>

        {/* B-05/B-34: condition after the title; the note stays glued directly under it. Photos
            remain visible above (ScrollView), so condition is still judged while the image is fresh
            (UX-2). Always-visible criteria, no default selection. */}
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
        {/* Optional note — a sub-field of «Состояние», directly under the criteria (kept glued).
            B-28: dropped the «(необязательно)» suffix — it overflowed the input + ellipsised. */}
        <View style={styles.inputBox}>
          <TextInput
            style={styles.inputText}
            placeholder="Добавить заметку о состоянии"
            placeholderTextColor={color.muted}
            value={note}
            onChangeText={setNote}
            maxLength={80}
          />
        </View>

        <Text style={styles.label}>Категория</Text>
        <Pressable
          style={styles.catField}
          onPress={() => setCatOpen(true)}
          accessibilityRole="button"
          accessibilityLabel="Выбрать категорию"
        >
          <Text
            style={[styles.catFieldText, catId == null && styles.catFieldPlaceholder]}
            numberOfLines={1}
          >
            {catalog?.categories.find((c) => c.id === catId)?.name ?? 'Выбери категорию'}
          </Text>
          <Ionicons name="chevron-forward" size={20} color={color.muted} />
        </Pressable>
        {/* D-67: nudge toward the pre-positioned picker while no category is chosen yet. */}
        {catId == null && detectedGroupName && !detecting ? (
          <Text style={styles.hint}>Похоже, это {detectedGroupName} — открой и выбери категорию.</Text>
        ) : null}

        {/* D-52: size — appears only when the chosen category has a size axis (one-size categories
            show nothing). Optional & item-centric copy («размер вещи», never «твой»): the leading
            «Не важно» chip is a valid one-tap end state (ux: don't force it → don't kill supply). */}
        {sizeScale ? (
          <>
            <Text style={styles.label}>Размер</Text>
            <View style={styles.sizeChips}>
              <Pressable
                onPress={() => setSize(null)}
                style={[styles.sizeChip, size == null ? styles.sizeChipOn : null]}
                accessibilityRole="button"
                accessibilityState={{ selected: size == null }}
              >
                <Text style={[styles.sizeChipText, size == null ? styles.sizeChipTextOn : null]}>
                  Не важно
                </Text>
              </Pressable>
              {sizeOptions.map((o) => {
                const on = size === o.code;
                return (
                  <Pressable
                    key={o.code}
                    onPress={() => setSize(on ? null : o.code)}
                    style={[styles.sizeChip, on ? styles.sizeChipOn : null]}
                    accessibilityRole="button"
                    accessibilityState={{ selected: on }}
                  >
                    <Text style={[styles.sizeChipText, on ? styles.sizeChipTextOn : null]}>
                      {o.label}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
            <Text style={styles.sizeHint}>
              Если знаешь размер вещи — так она быстрее найдёт своего человека.
            </Text>
          </>
        ) : null}

        {/* B-55: optional pickup point. Hidden until the Yandex MapKit key is configured (Expo Go
            has no native map). Label is «Место передачи», never «адрес» — we never show an address. */}
        {MAPS_ENABLED ? (
          <>
            <Text style={styles.label}>Место передачи</Text>
            <Pressable
              style={styles.geoRow}
              onPress={() => setPickerOpen(true)}
              accessibilityRole="button"
            >
              <View style={styles.geoIcon}>
                <Ionicons
                  name={pin ? 'location' : 'location-outline'}
                  size={20}
                  color={color.giveDeep}
                />
              </View>
              <View style={styles.geoLabel}>
                <Text style={styles.geoTitle}>{pin ? 'Место отмечено' : 'Указать на карте'}</Text>
                <Text style={styles.geoSub}>
                  {pin
                    ? 'Другие увидят примерную зону, не адрес'
                    : 'По желанию · покажем район, не точку'}
                </Text>
              </View>
              {pin ? (
                <Pressable
                  onPress={() => setPin(null)}
                  hitSlop={10}
                  accessibilityRole="button"
                  accessibilityLabel="Убрать место передачи"
                >
                  <Ionicons name="close-circle" size={24} color={color.muted} />
                </Pressable>
              ) : (
                <Ionicons name="chevron-forward" size={20} color={color.muted} />
              )}
            </Pressable>
          </>
        ) : null}

        <Text style={styles.framing}>
          Категорию и баллы посчитает приложение по фото — оно же перепроверит состояние. Обычно
          меньше минуты.
        </Text>
        <Button label="Отдать даром" onPress={submit} disabled={!ready} loading={busy} />
      </ScrollView>
      <CategoryPicker
        visible={catOpen}
        catalog={catalog}
        selectedId={catId}
        // D-67: land straight on the auto-detected group until a category is chosen (then the
        // picker uses the selected category's own group). Reuses the D-44 recovery prop.
        scrollToGroup={catId == null ? detectedGroup : null}
        // D-83: домашняя группа слоя — пикер открывается на «Детском», и «назад» оттуда
        // закрывает пикер, а не высыпает список всех групп. Остальные категории на месте, вход
        // к ним явный («Все категории» в конце списка).
        rootGroup={kids ? 'KIDS' : null}
        onSelect={(c) => {
          setCatId(c.id);
          setSize(null); // D-52: the size scale changes with the category → clear the pick
        }}
        onClose={() => setCatOpen(false)}
      />
      {PickupLocationPicker ? (
        <PickupLocationPicker
          visible={pickerOpen}
          initial={pin ?? cityCenter(district)}
          onCancel={() => setPickerOpen(false)}
          onConfirm={(p) => {
            setPin(p);
            setPickerOpen(false);
          }}
        />
      ) : null}
      {/* B-55: shown only when a city-less user hits «Отдать даром» without a pin. GeoPicker persists
          the choice (updateDistrict) itself; we mirror it locally and publish immediately after. */}
      <GeoPicker
        ref={geoRef}
        onPicked={(c) => {
          setDistrict(c);
          void publish();
        }}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  scroll: { padding: space.gutter, gap: 14 },
  guide: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 12,
    gap: 4,
  },
  guideTitle: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  /* Отбивка второго заголовка от абзаца выше: в контейнере gap 4, и без неё «Фото» слипалось
     с предыдущей строкой в сплошной блок. */
  guideTitleNext: { marginTop: 6 },
  guideBody: { fontFamily: font.regular, fontSize: 13, lineHeight: 19, color: color.ink },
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
  thumbWrap: { width: 88, height: 88 },
  thumb: { width: 88, height: 88, borderRadius: radius.lg },
  // #2: крестик в углу превью — тёмный кружок с белым ×, поверх фото (не вылезает за плитку).
  /* Тот же кружок, что у крестика, но в НИЖНЕМ ЛЕВОМ углу: по диагонали, чтобы удаление и
     поворот не ловились одним пальцем на превью 84px. */
  thumbRotate: {
    position: 'absolute',
    bottom: 4,
    left: 4,
    width: 24,
    height: 24,
    borderRadius: 12,
    backgroundColor: 'rgba(31,25,30,0.78)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  thumbRemove: {
    position: 'absolute',
    top: 4,
    right: 4,
    width: 24,
    height: 24,
    borderRadius: 12,
    backgroundColor: 'rgba(31,25,30,0.78)',
    alignItems: 'center',
    justifyContent: 'center',
  },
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
  detectRow: { flexDirection: 'row', alignItems: 'center', gap: 8 }, // D-67 «определяем…» row
  // Коробка инпута — на ОБЁРТКЕ, а не на самом TextInput. Когда рамка, фон и вертикальные
  // отступы висели на инпуте, плейсхолдер на iOS уезжал вниз и обрезался рамкой: iOS кладёт
  // плейсхолдер по метрикам шрифта внутрь фрейма, и на кастомном шрифте (Golos) с 14pt
  // вертикального падинга он не помещался. Замеряно: текст сидел на 91% высоты бокса вместо
  // 50%, нижняя половина букв срезана. Тот же приём уже работает у поиска в CategoryPicker.
  inputBox: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
  },
  // Инпут внутри коробки — голая строка текста: своих отступов нет, дрейфовать плейсхолдеру
  // некуда. `padding: 0` обязателен — иначе iOS добавляет собственные инсеты.
  inputText: {
    padding: 0,
    fontSize: 16,
    lineHeight: 20,
    fontFamily: font.regular,
    letterSpacing: 0, // RN iOS: кастомный fontFamily без явного letterSpacing раздувает трекинг
    color: color.ink,
  },
  label: { fontSize: 14, fontFamily: font.semibold, color: color.ink },
  // D-52 size chips (single-select pill row + escape chip)
  sizeChips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  sizeChip: {
    minHeight: 44, // touch target
    justifyContent: 'center',
    paddingVertical: 9,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
  },
  sizeChipOn: { backgroundColor: color.primaryDeep, borderColor: color.primaryDeep },
  sizeChipText: { fontFamily: font.medium, fontSize: 14, color: color.ink },
  sizeChipTextOn: { fontFamily: font.semibold, color: color.onAccent },
  sizeHint: { fontFamily: font.regular, fontSize: 13, color: color.muted, marginTop: 2 },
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
  // D-44: category field-row → opens the full-screen searchable picker (chips didn't scale to ~40).
  catField: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    minHeight: 52,
    paddingHorizontal: 16,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  catFieldText: { flex: 1, fontFamily: font.medium, fontSize: 16, color: color.ink },
  catFieldPlaceholder: { fontFamily: font.regular, color: color.muted },
  // B-55 pickup row — give-green side (part of the «отдаю» flow), mirrors the tap-through row idiom.
  geoRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 56,
    paddingVertical: 10,
    paddingHorizontal: 14,
    borderRadius: radius.md,
    backgroundColor: color.giveTint,
  },
  geoIcon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surface,
  },
  geoLabel: { flex: 1, gap: 2 },
  geoTitle: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  geoSub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  framing: { fontSize: 14, fontFamily: font.regular, color: color.muted, lineHeight: 20, marginTop: 2 },
  confirm: { padding: space.gutter, gap: 12, alignItems: 'flex-start' },
  verdict: { alignItems: 'flex-start', gap: 12 },
  // #12: the give-green «+N баллов» reveal — big Unbounded number, the moment the item's worth lands.
  revealNum: { fontFamily: font.display, fontSize: 44, letterSpacing: -1, color: color.giveDeep, marginVertical: 2 },
  confirmTitle: { fontSize: 20, fontFamily: font.bold, color: color.ink },
  confirmActions: { alignSelf: 'stretch', gap: 10, marginTop: 8 },
  confirmBtn: { alignSelf: 'stretch' },
});
