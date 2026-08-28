import { Ionicons } from '@expo/vector-icons';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useState } from 'react';
import { AccessibilityInfo, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { saveDailyLook } from '../../api/wardrobe';
import { haptics } from '../../lib/haptics';
import { offWeatherLine } from '../../lib/weather';
import { navigationRef } from '../../navigation/ref';
import type { RevealCard } from '../../store/dailyReveal';
import { useDailyReveal } from '../../store/dailyReveal';
import { useToast } from '../../store/toast';
import { color, dur, easeOut, font, radius, shadow, space } from '../../theme';
import { AppToast } from '../ui/AppToast';
import { Img } from '../ui/Img';
import { Skeleton } from '../ui/Skeleton';

/**
 * D-120: «образ на сегодня» — полноэкранное предложение забрать образ дня себе.
 *
 * ЧЕТВЁРТЫЙ СОСЕД ЦЕРЕМОНИИ, а не её третий вид. С `SignatureMomentHost` делим техническую
 * обвязку — RN `<Modal>` поверх табов, safe-area, reduce-motion — и материал «тёмная сцена плюс
 * тёплое свечение», но не грамматику праздника. Так же поступили `ItemSentHost` и
 * `EventAnnouncementHost`, и правило записано в их шапках.
 *
 * ГДЕ ПРОХОДИТ ГРАНИЦА (уточнено UX-гейтом 2026-08-26). Праздник — это набор сигналов «ты чего-то
 * ДОБИЛАСЬ»: `haptics.moment()`, Lottie со всплеском, счётчик, восклицательная копия, пружинный
 * вход. Здесь ничего этого нет и не будет: человек не совершил ничего, мы сами принесли картинку.
 * А вот ЗАЛИВКА ЭКРАНА цветом к празднику отношения не имеет — она говорит «это для тебя и
 * отдельно от всего остального», ровно как витрина или разворот журнала. Первая редакция экрана
 * вывела запрет заливки из запрета фанфар, и в результате модалка стала неотличима от рядового
 * экрана приложения: владелец дважды сказал «не цепляет», и это была реакция на неразличимость,
 * ещё до чтения текста.
 *
 * ПОЧЕМУ ГРАФИТ. Роза `primaryDeep` занята церемонией «Тебя выбрали», зелёный `giveDeep` — двумя
 * экранами отдачи; цветовой закон приложения (роза «беру», зелёный «отдаю») не даёт занять ни то,
 * ни другое под нейтральный повод. Графит `btnBg` — единственный тёмный в палитре, у которого нет
 * семантики: он читается сценой, а не оценкой. Свечение `primarySoft` на тёмном работает светом —
 * на бумаге тот же цвет читался жёстким розовым пятном (эту ошибку экран уже проходил).
 *
 * ПОРЯДОК ЧТЕНИЯ: кадр → подпись → кнопка, и именно в таком порядке они появляются (два разных
 * shared value, подпись догоняет через 180 мс). Раньше первым шёл заголовок, и человек должен был
 * сперва расшифровать фразу, чтобы добраться до того единственного, ради чего стоило остановиться.
 *
 * Состояний ровно два: кадр есть — экран показывается; во всех остальных случаях (мало вещей, нет
 * согласия, рендер не дошёл, офлайн) экрана НЕ СУЩЕСТВУЕТ, потому что сервер не присылает `reveal`.
 * Дефицит вещей здесь не оформляется намеренно: «у тебя мало вещей» не нужно показывать во весь
 * экран, для него есть маленькая карточка в ленте гардероба.
 */
const T = { duration: dur.d2, easing: Easing.bezier(...easeOut), reduceMotion: ReduceMotion.System };

/**
 * Заголовок ротируется по дню (гейт 2026-08-26, риск баннерной слепоты).
 *
 * Меняется ТОЛЬКО заголовок. Кнопка, её место и анимация входа неизменны всегда: предсказуемость
 * запуска и делает повторяющийся экран «своим» ритуалом, а не рекламной вставкой. Индекс берётся
 * от номера дня, а не от случайного числа: внутри суток строка не должна прыгать между
 * перерисовками, а соседние дни при длине пула > 1 не совпадают по построению.
 */
const TITLES = [
  'Собрали образ на сегодня',
  'Твой образ на сегодня',
  'Вот что можно надеть',
  'Сегодня можно так',
] as const;

function titleFor(dateISO: string): string {
  const ms = Date.parse(`${dateISO}T00:00:00Z`);
  if (Number.isNaN(ms)) return TITLES[0];
  const day = Math.floor(ms / 86_400_000);
  return TITLES[((day % TITLES.length) + TITLES.length) % TITLES.length] ?? TITLES[0];
}

export function DailyLookHost() {
  const card = useDailyReveal((s) => s.card);
  const dismiss = useDailyReveal((s) => s.dismiss);
  if (card == null) return null;
  // Тело пересоздаётся на каждую новую карточку. Это не оптимизация, а способ сбросить локальное
  // состояние (кадр загружен, идёт сохранение) без `setState` в эффекте — его запрещает линт, и
  // по делу: сброс через эффект даёт лишний проход рендера и легко расходится с анимацией входа.
  return (
    <Modal visible animationType="fade" transparent statusBarTranslucent onRequestClose={dismiss}>
      <RevealBody key={card.key} card={card} />
      {/* Свой тост-хост: нативный Modal — отдельное окно, корневой AppToast рисуется ПОД ним.
          Успешное сохранение закрывает модалку и корневой тост видно, а вот тост ОШИБКИ
          оставлял модалку открытой и улетал в никуда (класс бага 2026-08-27, ModelPhotoSheet). */}
      <AppToast chipAware={false} />
    </Modal>
  );
}

function RevealBody({ card }: { card: RevealCard }) {
  const dismiss = useDailyReveal((s) => s.dismiss);
  const taken = useDailyReveal((s) => s.taken);
  const showToast = useToast((s) => s.show);
  const insets = useSafeAreaInsets();

  const [reduceMotion, setReduceMotion] = useState(false);
  const [saving, setSaving] = useState(false);
  const [frameReady, setFrameReady] = useState(false);
  const frame = useSharedValue(0);
  const label = useSharedValue(0);

  useEffect(() => {
    let alive = true;
    void AccessibilityInfo.isReduceMotionEnabled().then((v) => alive && setReduceMotion(v));
    const sub = AccessibilityInfo.addEventListener('reduceMotionChanged', setReduceMotion);
    return () => {
      alive = false;
      sub.remove();
    };
  }, []);

  useEffect(() => {
    haptics.arrive(); // не `moment`: он занят двумя пиками воронки
    frame.value = withDelay(60, withTiming(1, T));
    label.value = withDelay(240, withTiming(1, T));
  }, [frame, label]);

  const frameStyle = useAnimatedStyle(() => ({
    opacity: frame.value,
    // Кадр не выезжает, а ЛОЖИТСЯ: приподнимается и оседает в масштабе, будто фотографию положили
    // перед тобой. Чистый сдвиг вверх этого не читал — движение было, а жеста не было. При
    // reduce-motion остаётся проявление без трансформаций.
    transform: reduceMotion
      ? []
      : [{ translateY: (1 - frame.value) * 20 }, { scale: 0.95 + frame.value * 0.05 }],
  }));

  const labelStyle = useAnimatedStyle(() => ({
    opacity: label.value,
    transform: reduceMotion ? [] : [{ translateY: (1 - label.value) * 10 }],
  }));

  // Свечение приходит вместе с кадром и остаётся приглушённым: свет сцены, не событие.
  // Прозрачность держим ЗДЕСЬ, а не в стиле: анимированное значение перекрывает статическое, и в
  // первой редакции 0.16 из стиля молча превращалось в единицу.
  const glowStyle = useAnimatedStyle(() => ({ opacity: frame.value * 0.13 }));

  const goToWardrobe = () => {
    if (navigationRef.isReady()) navigationRef.navigate('Tabs', { screen: 'Wardrobe' });
  };

  const onSave = () => {
    if (saving) return;
    haptics.tick();
    if (card.saved) {
      // Уже сохранён: сохранять нечего, ведём туда, где он лежит.
      taken();
      goToWardrobe();
      return;
    }
    setSaving(true);
    void saveDailyLook(card.lookId)
      .then(() => {
        haptics.commit();
        showToast('Образ сохранён в «Мои образы»');
        taken();
        // Дальше специально НИЧЕГО не делаем: если фигура не выбрана, экран выбора откроется в
        // гардеробе сам. Сохранение при этом уже произошло — кнопка выполнила ровно то, что
        // обещала, а выбор фигуры стал следующим шагом, а не платой за вход.
        goToWardrobe();
      })
      .catch((e: unknown) => {
        haptics.oops();
        showToast(
          e instanceof ApiClientError ? e.message : 'Не получилось сохранить. Попробуй ещё раз.',
        );
      })
      .finally(() => setSaving(false));
  };

  // «Сейчас +16° · облачно · в этом норм». Погода печатается словом «Сейчас» (owner 2026-08-25):
  // подбор сделан один раз за сутки, а вердикт пересчитывается на каждом открытии, и человек
  // должен видеть, что речь про ЭТУ минуту, а не про утро.
  const weatherText = [
    card.weather != null ? `Сейчас ${card.weather}` : null,
    card.badge?.text ?? null,
  ]
    .filter((s): s is string => s != null && s.length > 0)
    .join(' · ');

  return (
    <View style={styles.root} accessibilityViewIsModal>
      {/* Тёмная сцена требует светлых часов и батареи: с дефолтным тёмным содержимым статус-бар
          на графите пропадает. Компонент стековый — на закрытии модалки стиль вернётся сам. */}
      <StatusBar style="light" />

      <View style={[styles.topBar, { paddingTop: insets.top + space.xs }]}>
        <Pressable
          onPress={dismiss}
          style={styles.iconBtn}
          hitSlop={8}
          accessibilityRole="button"
          accessibilityLabel="Закрыть"
        >
          <Ionicons name="close" size={24} color={color.onDeep} />
        </Pressable>
      </View>

      <Animated.View style={[styles.stage, frameStyle]}>
        {/* Свет сцены за кадром. Диск, а не градиент: зависимостей на градиенты и блюр в проекте
            нет, и оба соседних момента решают ту же задачу тем же способом. */}
        <Animated.View style={[styles.glow, glowStyle]} pointerEvents="none" />
        <View style={styles.plate}>
          {!frameReady ? <Skeleton rounded={radius.md} style={styles.skeleton} /> : null}
          {/* `contain`, а не `cover`. В проде рендер приходит ровно 768×1376 и разницы нет, но
              любой кадр другой пропорции (частичная цепочка, смена провайдера, заглушка в dev)
              при `cover` увеличивается вдвое и обрезает человеку голову и обувь. Поля по краям —
              честный отказ, обрезанная обувь в образе — нет. */}
          <Img
            uri={card.url}
            style={[styles.photo, frameReady ? null : styles.photoHidden]}
            contentFit="contain"
            onLoad={() => setFrameReady(true)}
            accessibilityLabel="Образ дня на фигуре"
          />
        </View>
      </Animated.View>

      {/* Подпись под кадром — «этикетка под снимком»: сперва человек видит образ, и только потом
          читает, откуда он взялся. Доказательство «это твои вещи» — миниатюрами, а не словами:
          рендер на фигуре сам по себе легко принять за сток из каталога. */}
      <Animated.View style={[styles.label, labelStyle]}>
        <Text style={styles.title}>{titleFor(card.date)}</Text>
        <View style={styles.proof}>
          {card.items.length > 0 ? (
            <View style={styles.thumbs}>
              {card.items.map((uri, i) => (
                <View key={uri} style={[styles.thumb, i > 0 ? styles.thumbStacked : null]}>
                  <Img uri={uri} style={styles.thumbImg} contentFit="cover" />
                </View>
              ))}
            </View>
          ) : null}
          <Text style={styles.proofText}>Из твоего гардероба</Text>
        </View>
        {weatherText.length > 0 ? (
          // Цвет ведёт тон вердикта: «в этом норм» — приглушённый, «будет прохладно / жарко /
          // промокнешь» — персиковый акцент. Разбирать текст на клиенте нельзя (однажды перекрасим
          // не то), поэтому тон приезжает отдельным полем.
          <Text style={[styles.weather, card.badge != null && card.badge.tone !== 'ok' ? styles.weatherWarn : null]}>
            {weatherText}
          </Text>
        ) : null}
        {card.offWeather ? (
          // B-77 этап 2: честная строка off_weather-образа — НЕЗАВИСИМО от строки баджа выше:
          // бадж пересчитывается по текущей погоде и у образа, собранного мимо неё, может честно
          // молчать «в этом норм». Тон НЕЙТРАЛЬНЫЙ, не weatherWarn (UX-гейт 2026-08-28): это
          // оговорка о методе подбора, а не второе предупреждение — два наложенных предупреждения
          // читаются тревожнее правды.
          <Text style={styles.weather}>
            {offWeatherLine(card.comfortBand)}
          </Text>
        ) : null}
      </Animated.View>

      <Animated.View
        style={[styles.actions, { paddingBottom: Math.max(insets.bottom, space.md) }, labelStyle]}
      >
        {/* Белая пилюля на тёмном — тот же приём, что у `ItemSentHost` на его заливке. Графитовая
            кнопка проекта здесь растворилась бы в фоне, а бренд-роза увела бы экран в «беру». */}
        <Pressable
          onPress={onSave}
          disabled={saving}
          style={({ pressed }) => [
            styles.cta,
            pressed && !saving ? styles.ctaPressed : null,
            saving ? styles.ctaBusy : null,
          ]}
          accessibilityRole="button"
          accessibilityLabel={card.saved ? 'Открыть гардероб' : 'Сохранить в образы'}
        >
          <Text style={styles.ctaText}>
            {saving ? 'Сохраняю…' : card.saved ? 'Открыть гардероб' : 'Сохранить в образы'}
          </Text>
        </Pressable>
      </Animated.View>
    </View>
  );
}

const GLOW = 720;
/** Пропорция кадра примерки — та же, что в ленте и в просмотре: один и тот же результат не должен
 *  менять форму в зависимости от того, откуда на него смотрят. */
const FRAME_RATIO = 768 / 1376;

const styles = StyleSheet.create({
  // Сцена, а не бумага: единственный тёмный в палитре без семантики (см. шапку файла).
  root: { flex: 1, backgroundColor: color.btnBg },
  topBar: { flexDirection: 'row', justifyContent: 'flex-end', paddingHorizontal: space.sm },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  stage: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingTop: space.xs },
  glow: {
    position: 'absolute',
    top: '50%',
    left: '50%',
    width: GLOW,
    height: GLOW,
    marginTop: -GLOW / 2,
    marginLeft: -GLOW / 2,
    borderRadius: GLOW / 2,
    backgroundColor: color.primarySoft,
  },
  // Кадр во всю плиту, БЕЗ поля (owner 2026-08-27: «надо чтобы без белой рамки, как по тапу из
  // ленты»). Поле в 8pt читалось именно рамкой: у плиты пропорция самого кадра, поэтому поле не
  // добавляло воздуха, а рисовало белый кант по периметру фотографии — и вдобавок ломало ту самую
  // пропорцию, из-за чего `contain` оставлял ещё и полоски внутри канта. Высоту плите даёт
  // свободное место, ширину выводит пропорция кадра; `maxWidth` держит её в экране на широких и
  // низких аппаратах, где иначе развернуло бы за края. Светлый фон остаётся под скелетоном и
  // страхует кадр нештатной пропорции.
  plate: {
    flex: 1,
    aspectRatio: FRAME_RATIO,
    maxWidth: '80%',
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.surface,
    ...shadow.float,
  },
  skeleton: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, width: 'auto', height: 'auto' },
  photo: { width: '100%', height: '100%', borderRadius: radius.lg },
  // Скрываем до загрузки, а не размонтируем: размонтированная картинка начинает грузиться заново.
  photoHidden: { position: 'absolute', opacity: 0 },
  label: { alignItems: 'center', paddingHorizontal: space.gutter, paddingTop: space.md, gap: 8 },
  title: {
    fontFamily: font.bold,
    fontSize: 22,
    lineHeight: 26,
    letterSpacing: -0.4,
    color: color.onDeep,
    textAlign: 'center',
  },
  proof: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  thumbs: { flexDirection: 'row', alignItems: 'center' },
  thumb: {
    width: 32,
    height: 32,
    borderRadius: 16,
    borderWidth: 2,
    borderColor: color.btnBg, // кольцо цветом сцены — стопка читается стопкой, а не кашей
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  thumbStacked: { marginLeft: -10 },
  thumbImg: { width: '100%', height: '100%' },
  proofText: { fontFamily: font.medium, fontSize: 15, color: color.onDeep },
  weather: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.onDeepMuted },
  weatherWarn: { color: color.onDeepAccent },
  actions: { paddingHorizontal: space.gutter, paddingTop: space.lg },
  cta: {
    minHeight: 56,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.white,
    ...shadow.card,
  },
  ctaPressed: { backgroundColor: color.onDeep },
  ctaBusy: { opacity: 0.6 },
  ctaText: { fontFamily: font.bold, fontSize: 16, color: color.btnBg },
});
