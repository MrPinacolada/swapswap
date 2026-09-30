import { memo, useEffect, useRef } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeIn, ReduceMotion } from 'react-native-reanimated';

import { Ionicons } from '@expo/vector-icons';

import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import { onWsMessage } from '../../ws/socket';
import type { WardrobeFetchFailure, WardrobePickerBucket } from '../../lib/wardrobe';
import { weatherLine } from '../../lib/weather';
import { color, dur, font, radius, space, type } from '../../theme';
import type { DailyLook, DailySlate, Look, TryOnModel, WeatherBadge } from '../../types/wardrobe';

import {
  DAILY_ABSENT_STATE,
  DAILY_EMPTY_STATE,
  dailyEmptyFailureReason,
  dailyEmptyNote,
  dailyEmptyReason,
  dailyEmptyShowsAction,
  dailyFrameNote,
} from './dailyEmpty';
import type { DailyEmptyReason } from './dailyEmpty';
import { LookStage } from './LookStage';
import { Img } from '../ui/Img';
import { Skeleton } from '../ui/Skeleton';

/** Что показать в открытом образе рядом с кадром: погода сейчас плюс вывод для этого образа. */
export interface LookHint {
  badge?: WeatherBadge | null;
  weather?: string | null;
  /** Образ дня: у него в просмотре появляется «Сохранить в мои образы». */
  daily?: boolean;
  /** B-77 этап 2: образ собран МИМО погоды — просмотр обязан подписать это сам, независимо от
   *  баджа (тот пересчитывается по текущей погоде и может честно молчать «в этом норм»). */
  offWeather?: boolean;
  /** Полоса уместности off_weather-образа («Этот образ для +18…+25»); null — полосы нет,
   *  подпись generic по самому флагу. */
  comfortBand?: { min_c: number | null; max_c: number | null } | null;
}

/**
 * §3.3 «Сегодня» — лента образов на день, единственная точка входа фичи.
 *
 * **Занимает место строки «Образы», а не встаёт над ней.** Машхед экрана и без того высокий, но
 * дело не в пикселях: строка «Образы» и эта лента — про одно и то же, и два входа в сантиметре
 * друг от друга дают ровно ту путаницу, которую ресёрч назвал главным риском двух поверхностей —
 * сбивают не поверхности, а два похожих глагола рядом. Работа старой строки (счётчик + проход в
 * лукбук) переехала в ссылку заголовка справа.
 *
 * **У ленты нет ручек.** Ни фильтров, ни перетасовки, ни закрепления слота — только «открыть
 * этот» и «собрать самой». Этим она и отличается от активной поверхности (композер), где ручки
 * есть, а погодных утверждений нет. Дать обеим одинаковый набор управления значит стереть разницу
 * между ними.
 *
 * **У пустоты несколько причин, и каждая говорит своими словами.** Человек сам убрал предложение,
 * шкаф не набирает скелет, из шкафа собирается один-единственный комплект, свежие составы
 * кончились, погода срезала всё — снаружи это один и тот же пустой список, а внутри разные
 * разговоры. Один текст на все («в шкафу нет ничего подходящего под такую погоду») врал почти
 * всем, а тому, кто убрал карточку сам, — прямо в ответ на его действие. Выбор причины и слов
 * вынесен в `dailyEmpty.ts` и заперт тестами; здесь остались только разметка и переходы.
 *
 * **Пустота и молчание — разные вещи.** `slate == null` значит «ещё не ответили» ИЛИ «запрос
 * упал», и скелетон уместен только в первом случае: во втором он крутится вечно, потому что
 * второго ответа не будет. Различает их `slateFailure`.
 *
 * **И отказы между собой тоже разные.** Моргнувшая сеть проходит сама — ей и кнопка «Повторить».
 * Отказ забаненному (D-22) не пройдёт ни сам, ни по кнопке: там честный текст и никакой кнопки.
 * А 404 — вообще не про человека: значит, ручки на сервере ещё нет (бэкенд старше приехавшего
 * OTA), и на экране про это нет ни строчки — только в замере.
 */

// Ширина подобрана так, чтобы за тремя образами ВИДНЕЛСЯ край карточки «Собрать самой».
// На 118 она уезжала за экран целиком (20 отступа + 3×118 + 2×10 = 394 при ширине 390), и
// единственный выход на ручную сборку оказывался невидимым — а он тут главный запасной путь:
// не подошло предложенное, собери сама. Выглядывающий край и есть приглашение доскроллить.
// ВСЕ ТРИ образа слейта в кадре разом плюс край карточки-действия: 20 отступа + 3×106 + 2×10 =
// 358 при ширине экрана 390. Крупнее (140) влезали только два, и человек скроллил за третьим —
// хотя предложений ровно три, и сравнивать их надо взглядом, а не памятью.
// Пропорция кадра — та же, что отдаёт примерка (768×1376): фигура ложится без обрезки и полей.
// Высота карточки задаётся пропорцией кадра примерки (768×1376): она тут самая длинная, и по ней
// ряд и выравнивается.
// 74 → бокс 106×133: три карточки в кадре плюс край четвёртой (20 + 3×106 + 2×10 = 358 при
// ширине 390). До 2026-09-08 стояло 94 (134×168) — в кадр влезали две с половиной, а сетка
// вещей под полосой почти не была видна (owner: «самого грида вещей почти не видно»).
const STAGE_H_PX = Math.round(74 * (1376 / 768));


// Свой образ рисуется коллажем на манекене — той же сценой, что плитка лукбука (D-119), а не
// кадром примерки, и пропорция у сцены своя (226×284).
//
// КАРТОЧКИ ОДНОГО РАЗМЕРА, и это владелец потребовал 2026-08-26, увидев ряд вживую. Сначала я
// равнял их по ВЫСОТЕ, оставляя разную ширину: рассуждение было «полный кадр на фигуре узкий,
// разложенный образ шире, это разные вещи по природе». В ряду получилось рвано, а карточка образа
// дня — самая важная — вышла самой мелкой из трёх.
//
// Ширину берём по сцене образа: кадр примерки в неё вписывается целиком (`contain`), оставляя
// поля по бокам на светлой плите — так он выглядит снимком в рамке. Обратный вариант, обрезать
// кадр до ширины сцены, съел бы 30% высоты с головы и обуви, а обувь в образе — часть комплекта.
const CARD_BOX_W = Math.round(STAGE_H_PX * (226 / 284));
const OWN_W = CARD_BOX_W;

// Сколько своих образов пускаем в ленту. Хвост живёт за ссылкой «Все образы»: лента рассчитана
// на «три в кадре плюс край четвёртой», и утаскивать в неё весь архив значит платить длинным
// горизонтальным скроллом за то, для чего рядом есть отдельный экран.
const OWN_LIMIT = 10;

/** Подпись под первой карточкой. Единственная в ленте: заголовок секции больше не говорит
 *  «Сегодня», и без неё ничто не отличает сегодняшнее предложение от архива. Искорку для этого
 *  переиспользовать нельзя — она значит «это генерация, а не фото» и стоит на любой карточке с
 *  примеркой (гейт UX 2026-08-26). */
function todayCaption(weatherText: string | null): string {
  return weatherText ? `На сегодня · ${weatherText.split(' · ')[0]}` : 'На сегодня';
}


export interface TodayStripProps {
  /** Заголовок полосы. По умолчанию «Твои образы». `null` — шапки у полосы нет вовсе: главный
   *  экран гардероба (owner 2026-09-08) держит «Все образы · N» в строке заголовка экрана, а
   *  своя шапка полосы под ним читалась вторым хедером и дублировала счётчик. */
  title?: string | null;
  /** Перечитать слейт: рендер образа доехал по вебсокету, и карточке нужна свежая ссылка. */
  onRendered: () => void;
  /** §3.3: на ком рендерить. `null` — ещё грузим; `chosen_url` пуст — человек не выбирал. */
  model: TryOnModel | null;
  /** Открыть экран выбора модели. Сам выбор живёт там (`ModelPickerScreen`), лента только зовёт. */
  onPickModel: () => void;
  /** `null` — ещё грузится ЛИБО запрос упал; что именно, говорит `slateFailure`. */
  slate: DailySlate | null;
  /** Ответ на запрос слейта был, и это отказ — ЧЕМ ИМЕННО он кончился, а не просто «упал».
   *
   *  Признак вообще нужен затем, что без него `slate == null` значит сразу две несовместимые вещи
   *  — «ещё не ответили» и «ответа не будет», — и лента крутила скелетон вечно: у большинства
   *  своих образов нет (замер гардероба, первая неделя), так что мимо проходил массовый путь, а
   *  не край. Тот же дефект владелец уже забраковал у баланса в профиле (owner-фидбэк 2026-08-22):
   *  пульсирующий скелетон на месте того, что уже не приедет.
   *
   *  А `boolean`-а мало, и это вторая правка того же места: под одним «упал» лежали моргнувшая
   *  сеть, отказ забаненному (D-22) и отсутствие ручки на сервере. Первое лечится повтором, два
   *  других — нет, и кнопка «Повторить» звала жать её по кругу. Что делать с каждым из трёх —
   *  решают `dailyEmptyFailureReason` и условие скелетона ниже. */
  slateFailure?: WardrobeFetchFailure | null;
  /** Перезапросить слейт по кнопке «Повторить». Отдельно от `onRendered`, хотя дело делают одно:
   *  тот приходит от вебсокета сам, этот — по тапу, и путать их в замерах нельзя. */
  onRetrySlate: () => void;
  /** Свои сохранённые образы — те же, что в лукбуке, порядком «последние первыми» (сервер отдаёт
   *  `ORDER BY id DESC`). `null` — ещё грузятся.
   *
   *  Зачем они здесь (owner 2026-08-26: «мне не нравится, что в ленте нет моих же образов»): вся
   *  витрина отдавалась одной алгоритмической догадке, а собранное руками пряталось за ссылкой.
   *  Асимметрия реальная — человек не видит в гардеробе того, что сам же и сделал. */
  looks: Look[] | null;
  lookCount: number;
  looksKnown: boolean;
  /** Проход в лукбук из шапки полосы. В виде `card` шапки нет, и проход не нужен. */
  onOpenLooks?: () => void;
  /**
   * `reel` — прежняя лента: образ дня и свои образы в ряд, под ней строка «Собрать образ».
   * `card` — сегмент «Образы» (D-170): одна широкая карточка «На сегодня» над сеткой своих образов.
   * Свои образы здесь не рисуются (они сеткой ниже), строки «Собрать образ» нет (кнопка в шапке
   * экрана). Состояния, отказы, приглашения и замер — те же, что у ленты: ветвится только разметка.
   */
  layout?: 'reel' | 'card';
  /** Тап по своему образу — в конструктор, ровно как из лукбука: там он и переименовывается, и
   *  удаляется. Второй путь удаления из ленты не заводим — это те самые два похожих глагола
   *  рядом, от которых уже уходили. */
  onOpenOwnLook: (lookId: number) => void;
  /** Тап по карточке. `url` не пуст — открывать во весь экран; пуст — рендера ещё нет, и
   * смотреть не на что, ведём в конструктор. */
  onOpenLook: (lookId: number, url: string | null, hint?: LookHint) => void;
  onCompose: () => void;
  /** Открыть добавление вещи. Группа НЕОБЯЗАТЕЛЬНА: приглашение «добавь низ» знает её из
   *  `missing_groups`, а приглашение «добавь ещё пару вещей» (порог разнообразия) — нет, там
   *  скелет уже набран и называть нечего. Пикер, открытый на выдуманной группе, показал бы пустой
   *  экран вместо ответа. */
  onAdd: (bucket?: WardrobePickerBucket) => void;
}

export const TodayStrip = memo(function TodayStrip({
  title,
  slate,
  slateFailure,
  onRetrySlate,
  looks: ownLooks,
  onRendered,
  model,
  onPickModel,
  lookCount,
  looksKnown,
  onOpenLooks,
  onOpenLook,
  onOpenOwnLook,
  onCompose,
  onAdd,
  layout = 'reel',
}: TodayStripProps) {
  const card = layout === 'card';
  const weather = slate?.weather ?? null;
  // Та же строка, что в шапке ленты. Собирается ЗДЕСЬ и уезжает в открытый образ целиком: словарь
  // состояний погоды по-русски живёт в `lib/weather`, и второй его экземпляр на сервере разъехался
  // бы с этим при первом же новом коде провайдера.
  const weatherText = weather ? weatherLine(weather.feels_like_c, weather.condition) : null;
  const looks = slate?.looks ?? [];
  const missing = slate?.missing_groups ?? [];

  // Показ ленты с ЕЁ СОСТОЯНИЕМ. Без этого события неизвестно даже базовое распределение
  // состояний, а не зная его, нельзя судить ни о текстах, ни о пороге отсева: «лента не
  // сработала» будет неотличимо от «ей нечего было показать» (запрошено UX-гейтом 2026-08-25).
  // Один раз на смену состояния, а не на каждый рендер — экран перерисовывается часто.
  // Цепочка рендера идёт минуты и заканчивается вебсокет-событием — тем же, что слушает шторка
  // примерки. Без подписки карточка оставалась бы в «Одеваем…» до следующего открытия экрана:
  // человек выбрал фигуру, подождал, и не понял, сломалось или нет.
  //
  // Ждём ТОЛЬКО то, что действительно едет. `tryon_pending === false` — сервер сказал «кадра
  // сегодня не будет» (упёрлись в дневной кап отрисовок, нет согласия на трансграничную передачу,
  // надевать нечего), и ни ждать, ни держать ради этого слушателя не за чем. `undefined` —
  // ответил сервер, который про поле ещё не знает: там ведём себя как раньше и ждём.
  const waiting = looks.some((l) => !l.tryon_result_url && l.tryon_pending !== false);
  useEffect(() => {
    if (!waiting) return;
    return onWsMessage((msg) => {
      const t = String(msg.type ?? '');
      if (t === 'look:tryon_done' || t === 'look:tryon_partial' || t === 'look:tryon_failed') {
        onRendered();
      }
    });
  }, [waiting, onRendered]);

  // Что реально едет в ленту. Первой — сегодняшняя карточка (если она есть), дальше свои образы
  // порядком «последние первыми» — тем же, каким их отдаёт сервер.
  const daily = looks[0] ?? null;
  const own = (ownLooks ?? []).slice(0, OWN_LIMIT);

  // Почему на карточке раскладка вещей вместо кадра на теле — когда причину знает только сервер.
  // Это ровно один случай из трёх: кончился дневной кап отрисовок. Остальные два молчат, и
  // молчат по делу (см. `dailyFrameNote`).
  const frameNote = dailyFrameNote({
    hasFrame: daily?.tryon_result_url != null,
    pending: daily?.tryon_pending,
    quotaReached: slate?.tryon_quota_reached,
  });
  // В виде `card` своих образов в полосе нет — они сеткой под ней, и «есть что показать» значит
  // только образ дня.
  const hasCards = daily != null || (!card && own.length > 0);

  // Причина пустоты считается ОДИН раз и одинаково для обеих веток разметки — и для строки под
  // лентой со своими образами, и для случая, когда лента пуста целиком. Раньше её решали дважды и
  // по-разному: гард `hidden` стоял только в первой ветке, и человек без своих образов, секунду
  // назад убравший сегодняшний (D-121), читал «в шкафу пока нет ничего подходящего под такую
  // погоду». Своих образов нет у большинства (замер гардероба, первая неделя), так что мимо гарда
  // проходил как раз массовый путь.
  //
  // Три состояния, а не два: «ответили, и вот причина», «ответили отказом» и «ещё не ответили».
  // Причём отказ — не одно состояние: постоянный (403 забаненному, D-22) и временный требуют
  // разных слов и разных кнопок, а 404 не требует ничего — там `dailyEmptyFailureReason` вернёт
  // `null`, и строки под лентой просто не будет.
  const emptyReason: DailyEmptyReason | null =
    daily != null
      ? null
      : slate != null
        ? dailyEmptyReason({
            hidden: slate.hidden,
            missingGroups: missing,
            varietyShort: slate.variety_short,
            rotationExhausted: slate.rotation_exhausted,
            hasWeather: weather != null,
          })
        : dailyEmptyFailureReason(slateFailure);

  const seen = useRef<string | null>(null);
  // `null` — событие НЕ шлём: слейт ещё едет, и «показ ленты» пока не состоялся. Отказы, наоборот,
  // шлём все: как часто главная поверхность гардероба не открывается вовсе — ровно то, чего по
  // этому ряду сейчас не видно ни в каком виде.
  //
  // 404 (`absent`) на экране не показывает ничего — и тем сильнее нужен в замере: это единственный
  // след того, что перекос выката (OTA впереди бэкенда) доехал до живых людей. Молча его не видно
  // ни в логах бэка (запрос-то приходит и честно отвечает 404), ни где-либо ещё.
  const state =
    emptyReason != null
      ? DAILY_EMPTY_STATE[emptyReason]
      : slate != null
        ? 'ready'
        : slateFailure === 'absent'
          ? DAILY_ABSENT_STATE
          : null;
  useEffect(() => {
    if (state == null || seen.current === state) return;
    seen.current = state;
    track('client:daily_seen', { state, count: looks.length, own: own.length });
  }, [state, looks.length, own.length]);

  return (
    <View style={styles.wrap}>
      {title === null ? null : (
      <View style={styles.head}>
        <View style={styles.headText}>
          {/* «Сегодня» здесь больше не стоит: с 2026-08-26 в ленте лежат и свои образы, собранные
              когда угодно, и заголовок про сегодняшний день начинал врать на второй карточке.
              Строка погоды ушла вместе с ним — она объясняет ОДНО предложение, а не архив, и
              теперь стоит подписью под первой карточкой, где ей и место. */}
          <Text style={styles.title} numberOfLines={1}>
            {title ?? 'Твои образы'}
          </Text>
        </View>
        <Pressable
          onPress={() => {
            haptics.tick();
            onOpenLooks?.();
          }}
          hitSlop={8}
          style={({ pressed }) => [styles.allLooks, pressed ? styles.pressed : null]}
          accessibilityRole="button"
          accessibilityLabel={lookCount ? `Все образы, ${lookCount}` : 'Все образы'}
        >
          <Text style={styles.allLooksText}>
            Все образы
            {looksKnown && lookCount ? (
              <Text style={styles.allLooksCount}> · {lookCount}</Text>
            ) : null}
          </Text>
          <Ionicons name="chevron-forward" size={15} color={color.muted} />
        </Pressable>
      </View>
      )}

      {/* Скелетон — ТОЛЬКО пока ответа нет. Условие смотрит на карточки, а не на `ownLooks == null`
          (свои образы могли приехать ПУСТЫМ списком, и человек в первую секунду читал «нечего
          предложить» про слейт, который ещё не ответил), но одних карточек мало: `slate == null`
          значит и «ещё едет», и «упало». Без `slateFailure` любой отказ — моргнувшая сеть, 403
          забаненному (D-22) — давал вечную фальшивую загрузку на главном экране гардероба, и
          именно у тех, у кого своих образов нет, то есть у большинства.

          Смотрим на ЛЮБОЙ отказ, включая 404: там строки под лентой не будет вовсе (сказать
          нечего), и без этого условия её место занял бы вечный скелетон — тот самый дефект,
          только в третий раз. */}
      {slate == null && slateFailure == null && !hasCards && card ? (
        <Skeleton height={DAILY_CARD_H} rounded={radius.lg} />
      ) : slate == null && slateFailure == null && !hasCards ? (
        <View style={styles.reelPad}>
          {/* Один скелетон, а не три: образ дня теперь один (SLATE_SIZE=1, owner 2026-08-26).
              Три обещали бы витрину, которой на месте не окажется. */}
          <View style={styles.reelRow}>
            <Skeleton width={CARD_BOX_W} height={STAGE_H_PX + 18} rounded={radius.lg} />
          </View>
        </View>
      ) : hasCards ? (
        <>
          {/* Ветвление развязано (гейт UX 2026-08-26). Раньше «лента ИЛИ приглашение» решалось
              одним только слейтом, и в день, когда системе нечего предложить, вместе с её
              карточкой пропали бы и все собственные образы человека — экран сказал бы «добавь
              вещей» тому, у кого их полный шкаф. Теперь приглашение — строка ПОД лентой. */}
          {card ? (
            daily != null ? (
              <DailyCard daily={daily} onOpenLook={onOpenLook} weatherText={weatherText} />
            ) : null
          ) : (
            <Reel
              daily={daily}
              own={own}
              onOpenLook={onOpenLook}
              onOpenOwnLook={onOpenOwnLook}
              weatherText={weatherText}
            />
          )}
          {/* Приглашение выбрать фигуру — ПОД лентой, а не вместо неё.
              Раньше оно ленту заменяло, и рассуждение было верным: «модель не выбрана — рендерить
              не на ком». Владелец это правило снял 2026-08-26: образ дня теперь рисуется всем, у
              кого он собирается, на средней фигуре, если своя не выбрана. С прежней веткой мы
              платили за кадр, который человек НИКОГДА не увидит, — причём именно тот человек,
              которого этот кадр и должен был привести в гардероб. */}
          {frameNote != null ? (
            // Приглашение выбрать фигуру при этом ГЛУШИМ, и это не экономия строк. Оно обещает
            // D-123: обещание тут про ЗАВТРА, и сказать это надо прямо. Смена фигуры сегодняшний
            // образ не перерисовывает — человек выберет свою, вернётся и увидит прежний кадр. Без
            // явной оговорки это читается как поломка, а не как правило.
            // фигуре: выбор всё ещё полезен, но платит он завтра, и сказанное подряд читалось бы
            // как «сделай — и увидишь». Завтра, когда кап отпустит, приглашение вернётся само.
            <Text style={styles.frameNote}>{frameNote}</Text>
          ) : daily != null && model != null && model.chosen_url == null ? (
            <Invitation
              text="Образ показан на средней фигуре. Выбери свою — со следующего образа будет на ней"
              action="Выбрать"
              a11y="Выбрать, на ком показывать образы"
              target="daily_pick_model"
              onPress={onPickModel}
            />
          ) : null}
          {/* Отдельной строкой, а не карточкой в ленте. Карточкой она дважды уезжала за правый
              край — сначала при трёх мелких образах, потом при двух крупных, — а это единственный
              вход в ручную сборку, и прятать его за горизонтальным скроллом нельзя. Строка ещё и
              честнее по смыслу: в ленте лежат образы, а это действие. */}
          {/* В виде `card` строки нет: «Собрать образ» стоит кнопкой в шапке экрана (D-170). */}
          {card ? null : (
            <Pressable
              onPress={() => {
                haptics.tick();
                track('client:tap', { target: 'daily_compose' });
                onCompose();
              }}
              style={({ pressed }) => [styles.composeRow, pressed ? styles.pressed : null]}
              accessibilityRole="button"
              accessibilityLabel="Собрать образ"
            >
              <Ionicons name="add" size={17} color={color.primaryDeep} />
              {/* Без «самой»: owner 2026-09-08. */}
              <Text style={styles.composeRowText}>Собрать образ</Text>
            </Pressable>
          )}
          {/* Свои образы есть, а сегодняшнего предложения нет. Текст тот же, что и когда лента
              пуста целиком: причина одна и та же, меняется только место — строкой под лентой, а
              не вместо неё. Кнопку «Собрать» здесь глушит `dailyEmptyShowsAction`: строка ручной
              сборки стоит на сантиметр выше, и два одинаковых глагола подряд — ровно та путаница,
              от которой этот экран уже уходил. «Добавить» и «Повторить» остаются: их выше нет, и
              без них строка стала бы текстом без единого действия. */}
          {emptyReason != null ? (
            <EmptyNote
              reason={emptyReason}
              missing={missing}
              onAdd={onAdd}
              onCompose={onCompose}
              onRetry={onRetrySlate}
              hasComposeRow
            />
          ) : null}
        </>
      ) : emptyReason != null ? (
        <EmptyNote
          reason={emptyReason}
          missing={missing}
          onAdd={onAdd}
          onCompose={onCompose}
          onRetry={onRetrySlate}
          // В виде `card` «Собрать образ» уже стоит в шапке экрана: второй такой же глагол рядом
          // не нужен (та же логика, что со строкой под лентой).
          hasComposeRow={card}
        />
      ) : null}
    </View>
  );
});

/** Высота карточки «На сегодня»: сцена 86×108 плюс поля. Её же держит скелетон загрузки. */
const DAILY_STAGE_W = 86;
const DAILY_STAGE_H = Math.round(DAILY_STAGE_W * (284 / 226));
const DAILY_CARD_H = DAILY_STAGE_H + 20;

/** Тап по образу дня — одинаково из ленты и из карточки: кадр есть — во весь экран, нет —
 *  в конструктор (решает экран через `onOpenLook`). */
function openDaily(
  daily: DailyLook,
  weatherText: string | null,
  onOpenLook: (id: number, url: string | null, hint?: LookHint) => void,
) {
  haptics.tick();
  track('client:tap', { target: 'daily_look_open' });
  onOpenLook(daily.id, daily.tryon_result_url ?? null, {
    badge: daily.weather_badge ?? null,
    weather: weatherText,
    daily: true,
    // B-77 этап 2: честная подпись образа, собранного мимо погоды.
    offWeather: daily.off_weather === true,
    comfortBand: daily.comfort_band ?? null,
  });
}

/**
 * «На сегодня» в сегменте «Образы» (D-170, владелец 30.09 выбрал полосу над сеткой, вариант ux).
 *
 * Широкая карточка, а не первая плитка сетки: образ дня — предложение системы, свои образы —
 * собранное руками, и в одной сетке они читались бы одним сортом. Слева тот же кадр, что был в
 * ленте (примерка на фигуре, раскладка, если кадра сегодня не будет, скелет, пока он едет),
 * справа погода и честное «собран из твоих вещей» — без обещаний вроде «идеально сегодня».
 */
function DailyCard({
  daily,
  weatherText,
  onOpenLook,
}: {
  daily: DailyLook;
  weatherText: string | null;
  onOpenLook: (id: number, url: string | null, hint?: LookHint) => void;
}) {
  const weather = weatherText ? `${weatherText.replace(' · ', ', ')}. ` : '';
  return (
    <Animated.View entering={FadeIn.duration(dur.d1).reduceMotion(ReduceMotion.System)}>
      <Pressable
        onPress={() => openDaily(daily, weatherText, onOpenLook)}
        style={({ pressed }) => [styles.dailyCard, pressed ? styles.cardPressed : null]}
        accessibilityRole="button"
        accessibilityLabel={`Образ на сегодня. ${weather}Собран из твоих вещей`}
      >
        <View style={styles.dailyStage}>
          {daily.tryon_result_url ? (
            <>
              {/* Подложка тем же кадром, как в ленте (см. `Reel`): поля по бокам `contain`-кадра
                  закрывает его собственный фон. */}
              <Img uri={daily.tryon_result_url} style={styles.renderBack} contentFit="fill" />
              <Img uri={daily.tryon_result_url} style={styles.render} contentFit="contain" />
              <View style={styles.madeBadge} pointerEvents="none">
                <Ionicons name="body-outline" size={11} color={color.onAccent} />
              </View>
            </>
          ) : daily.tryon_pending === false ? (
            <LookStage items={daily.items} compact width={DAILY_STAGE_W} mannequin={daily.mannequin} />
          ) : (
            <>
              <Skeleton width={DAILY_STAGE_W} height={DAILY_STAGE_H} rounded={radius.md} />
              <ActivityIndicator
                size="small"
                color={color.primary}
                style={styles.waitingSpin}
                accessibilityLabel="Образ готовится"
              />
            </>
          )}
        </View>
        <View style={styles.dailyText}>
          <Text style={styles.dailyTitle}>На сегодня</Text>
          <Text style={styles.dailySub} numberOfLines={3}>
            {weather}Собран из твоих вещей
          </Text>
        </View>
        <Ionicons name="chevron-forward" size={18} color={color.muted} />
      </Pressable>
    </Animated.View>
  );
}

function Reel({
  daily,
  own,
  onOpenLook,
  onOpenOwnLook,
  weatherText,
}: {
  daily: DailyLook | null;
  own: Look[];
  onOpenLook: (id: number, url: string | null, hint?: LookHint) => void;
  onOpenOwnLook: (id: number) => void;
  weatherText: string | null;
}) {
  // Стаггер — про смену состояния «загружаем → готово», а не церемония загрузки: 40мс между
  // карточками, глаз читает это как «приехало», а не как представление.
  const enter = (i: number) =>
    FadeIn.duration(dur.d1)
      .delay(i * 40)
      .reduceMotion(ReduceMotion.System);

  return (
    <ScrollView
      horizontal
      showsHorizontalScrollIndicator={false}
      contentContainerStyle={styles.reel}
    >
      {daily != null ? (
        <Animated.View key={`daily-${daily.id}`} entering={enter(0)}>
          <Pressable
            onPress={() => openDaily(daily, weatherText, onOpenLook)}
            style={({ pressed }) => [styles.card, pressed ? styles.cardPressed : null]}
            accessibilityRole="button"
            accessibilityLabel={`Образ на сегодня, ${daily.items.length} вещи`}
          >
            {/* ЗНАКА «лучший» на первой карточке нет и не будет. Выдача отсортирована по
                погодному баллу, но сигнал ГРУППОВОЙ: свитер и майка для шкалы неотличимы. Корона
                или рамка на первой — тот же запрещённый гейтом claim, что и слова «идеально
                сегодня», только картинкой. */}
            {daily.tryon_result_url ? (
              <View style={styles.stage}>
                {/* Подложка ТЕМ ЖЕ кадром, растянутая по ширине. Кадр приходит 768×1376, а коробка
                    карточки — 226×284: ряд обязан быть ровным, поэтому коробку задаёт раскладка
                    вещей у соседей, и вписанный в неё `contain`-кадр оставляет по 20pt полей с
                    боков. Белыми они читались как рамка вокруг фотографии (owner 2026-08-27).
                    Обрезать вместо этого нельзя: `cover` увеличивает кадр вдвое и срезает голову и
                    обувь, а обувь в образе — половина смысла. Подложка закрывает поля собственным
                    фоном кадра: у края там студийный серый, и он сам подстраивается под любой
                    рендер, в отличие от залитого константой цвета — фон у фигур не плоский, он
                    идёт градиентом от #b4afab сверху к #d8d7d5 снизу, и плоская заливка дала бы
                    видимый шов. Второй раз картинка не качается: `Img` кэширует по URL.

                    `fill`, а НЕ `cover`, и это не мелочь. Оба закрывают поля, но `cover` попутно
                    режет кадр по высоте — градиент фона уезжает по вертикали, и на стыке с самим
                    кадром получается заметная ступенька в тоне. `fill` растягивает только по
                    горизонтали: каждая строка пикселей остаётся на своей высоте, тон на стыке
                    сходится точно. Растяжение по ширине здесь безнаказанно — в полосах видны
                    крайние 15% кадра, а там один фон, фигура до них не достаёт. */}
                <Img uri={daily.tryon_result_url} style={styles.renderBack} contentFit="fill" />
                <Img uri={daily.tryon_result_url} style={styles.render} contentFit="contain" />
                {/* Единственный видимый сигнал «это генерация, а не буквальное фото». На шторке
                    примерки человек сам нажал кнопку и знает, что смотрит; ленту видят мельком,
                    и без метки рендер читался бы как снимок (гейт UX). Меткой «это сегодняшнее»
                    фигурка НЕ работает и работать не может: она стоит на любой карточке с
                    примеркой, включая собранные руками. */}
                <View style={styles.madeBadge} pointerEvents="none">
                  <Ionicons name="body-outline" size={11} color={color.onAccent} />
                </View>
              </View>
            ) : daily.tryon_pending === false ? (
              // Кадра сегодня НЕ БУДЕТ, и сервер сказал это прямо (`tryon_pending`): упёрлись в
              // дневной кап отрисовок, нет согласия на трансграничную передачу, надевать нечего.
              // Спиннер здесь и был вечной загрузкой того, что не приедет: до самой смены суток.
              // Показываем то, что у нас есть на самом деле — раскладку вещей, ровно как у своих
              // образов рядом. Тот же выбор уже сделан в лукбуке (D-119) и по той же причине.
              <View style={[styles.stage, styles.flat]}>
                <LookStage
                  items={daily.items}
                  compact
                  width={CARD_BOX_W}
                  mannequin={daily.mannequin}
                />
              </View>
            ) : (
              // Цепочка идёт от минуты до трёх. Вырезки здесь показывать нельзя (владелец их
              // забраковал), пустоту тоже: первое открытие каждый день выглядело бы сломанным.
              // Спиннер поверх скелета добавляет то единственное, чего скелету не хватает на
              // трёхминутной операции: признак, что работа ИДЁТ, а не встала.
              //
              // Сюда же попадает `tryon_pending === undefined` — ответ сервера, который про поле
              // ещё не знает. Прежнее поведение: на день рассинхрона релизов честная «Одеваем…»
              // пропала бы у всех разом, а вечный скелетон чинится флагом, которого у такого
              // сервера всё равно нет.
              <View style={[styles.stage, styles.waiting]}>
                <Skeleton width={CARD_BOX_W} height={STAGE_H_PX} rounded={radius.md} />
                <ActivityIndicator
                  size="small"
                  color={color.primary}
                  style={styles.waitingSpin}
                  // Скринридеру нужно СЛОВО: спиннер для него пустое место, и карточка без
                  // подписи стала бы неотличимой от сломанной.
                  accessibilityLabel="Образ готовится"
                />
              </View>
            )}
            <Text style={styles.caption} numberOfLines={1}>
              {todayCaption(weatherText)}
            </Text>
          </Pressable>
        </Animated.View>
      ) : null}

      {own.map((look, i) => (
        <Animated.View key={look.id} entering={enter(i + (daily != null ? 1 : 0))}>
          <Pressable
            onPress={() => {
              haptics.tick();
              track('client:tap', { target: 'daily_own_open' });
              onOpenOwnLook(look.id);
            }}
            style={({ pressed }) => [styles.ownCard, pressed ? styles.cardPressed : null]}
            accessibilityRole="button"
            accessibilityLabel={look.title ?? `Твой образ, ${look.items.length} вещи`}
          >
            {/* Коллаж на манекене, а не кадр примерки, и это не упрощение: у своих образов
                примерка чаще всего не запускалась, и карточка «нет кадра → скелет со спиннером»
                висела бы вечно, изображая загрузку, которой нет. Ту же развилку уже сняли в
                лукбуке (D-119) — здесь она вернулась бы тем же боком. */}
            <View style={styles.ownStage}>
              <LookStage items={look.items} compact width={OWN_W} mannequin={look.mannequin} />
            </View>
            {/* Пустая подпись держит низ карточек на одной линии: подпись есть только у
                сегодняшней, а разъезжаться по нижнему краю ряд не должен. */}
            <View style={styles.capSlot} />
          </Pressable>
        </Animated.View>
      ))}
    </ScrollView>
  );
}

function Invitation({
  text,
  action,
  a11y,
  target,
  onPress,
}: {
  text: string;
  action: string;
  a11y: string;
  target: string;
  onPress: () => void;
}) {
  return (
    <View style={styles.note}>
      {/* Приглашение, а не стена. «Шкаф слишком пуст» — главная жалоба на конкурентов; поэтому
          текст называет конкретную причину и всегда даёт выход, а обещания числа образов в нём
          НЕТ: счётчик, который потом не сойдётся, убивает доверие не медленнее кардигана при +30.
          Сами формулировки — в `dailyEmpty.ts`. */}
      <Text style={styles.noteText}>{text}</Text>
      <Pressable
        onPress={() => {
          haptics.tick();
          track('client:tap', { target });
          onPress();
        }}
        style={({ pressed }) => [styles.noteBtn, pressed ? styles.pressed : null]}
        accessibilityRole="button"
        accessibilityLabel={a11y}
      >
        <Text style={styles.noteBtnText}>{action}</Text>
      </Pressable>
    </View>
  );
}

/** Строка «почему сегодняшнего образа нет». Разметка у всех причин одна — разные только слова и
 *  куда ведёт кнопка; выбор того и другого живёт в `dailyEmpty.ts`, потому что именно текст здесь
 *  и есть то, что может соврать, а компонент в jest не отрисовать. */
function EmptyNote({
  reason,
  missing,
  onAdd,
  onCompose,
  onRetry,
  hasComposeRow,
}: {
  reason: DailyEmptyReason;
  missing: string[];
  onAdd: (bucket?: WardrobePickerBucket) => void;
  onCompose: () => void;
  onRetry: () => void;
  /** Строка «Собрать образ самой» уже стоит рядом — тогда своя кнопка «Собрать» тут лишняя. */
  hasComposeRow?: boolean;
}) {
  const note = dailyEmptyNote(reason, missing);
  // Текст без кнопки. Два повода, и оба живут рядом с текстами, а не здесь: у причины может не
  // быть рабочего выхода вовсе (ограничение аккаунта — жать было бы некуда), либо ровно такая же
  // кнопка «Собрать» уже стоит соседней строкой.
  if (!dailyEmptyShowsAction(note, { hasComposeRow: hasComposeRow === true })) {
    return (
      <View style={styles.note}>
        <Text style={styles.noteText}>{note.text}</Text>
      </View>
    );
  }
  const press = () => {
    switch (note.kind) {
      case 'add':
        return onAdd(missing[0] as WardrobePickerBucket);
      case 'add-any':
        // Группы нет — открываем добавление как есть. Скелет набран, не хватает вещей вообще, и
        // выдуманная группа привела бы в пустой пикер.
        return onAdd();
      case 'retry':
        return onRetry();
      case 'compose':
        return onCompose();
    }
  };
  return (
    <Invitation
      text={note.text}
      action={note.action}
      a11y={note.a11y}
      target={note.target}
      onPress={press}
    />
  );
}

const styles = StyleSheet.create({
  wrap: { gap: 10 },
  head: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: space.md,
  },
  headText: { flexShrink: 1, gap: 2 },
  title: { ...type.h3, fontFamily: font.bold },
  // Погода — тихий факт под заголовком, а не второй заголовок: она объясняет выдачу, но не
  // является ею. Справа её держать нельзя — там ссылка, и два смысла у одного края слиплись бы.
  weather: { ...type.micro, color: color.muted },
  allLooks: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 2,
    paddingVertical: 2,
  },
  allLooksText: { ...type.label, color: color.muted },
  allLooksCount: { ...type.label, color: color.muted },
  pressed: { opacity: 0.55 },

  reel: { gap: 10, paddingRight: space.gutter },
  reelPad: { paddingRight: space.gutter },
  reelRow: { flexDirection: 'row', gap: 10 },
  // Карточка БЕЗ собственной подложки: плита есть у самой сцены образа, и вторая вокруг неё —
  // это вложенные поверхности, которых не бывает правильных. Видимой карточкой работает плита
  // сцены, подпись стоит под ней прямо на бумаге — «картинка с подписью», а не «карточка внутри
  // карточки». Тени нет ни у той, ни у другой: экран сознательно держит зону без левитации
  // (D-100), плитки комода стоят на голой бумаге.
  card: { width: CARD_BOX_W, alignItems: 'center' },
  ownCard: { width: OWN_W, alignItems: 'center' },
  // Кадр примерки вписывается в ту же коробку, что и сцена своего образа: ряд обязан быть
  // ровным. Плита под ним светлая — цвет вещи судят только на некрашеном.
  stage: {
    width: CARD_BOX_W,
    height: STAGE_H_PX,
    borderRadius: radius.md,
    overflow: 'hidden',
    backgroundColor: color.surface,
  },
  // Раскладка вещей вместо кадра на фигуре: пропорции у них разные (768×1376 против 226×284),
  // поэтому сцену центрируем в слоте кадра, а не растягиваем — иначе ряд разъедется по низу.
  flat: { alignItems: 'center', justifyContent: 'center' },
  // Тот же бокс, что у кадра примерки, и обязательно с обрезкой: сцена образа рисует вещи в
  // натуральном масштабе и спокойно вылезает за отведённую высоту — на замере карточка своего
  // образа оказалась 216pt против заданных 168, из-за чего ряд и выглядел разнокалиберным.
  // В лукбуке та же сцена обрезается ровно так же (`LooksScreen.cardStage`).
  ownStage: {
    width: OWN_W,
    height: STAGE_H_PX,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radius.md,
    overflow: 'hidden',
    backgroundColor: color.surface,
  },
  // Высота слота фиксирована: подпись есть только у сегодняшней карточки, а нижний край ряда
  // обязан быть общим.
  capSlot: { height: 18 },
  caption: {
    ...type.micro,
    fontSize: 12,
    lineHeight: 18,
    height: 18,
    color: color.primaryDeep,
    textAlign: 'center',
  },
  // Кадр вписан в коробку целиком (`contain`), поэтому занимает её всю, а поля по бокам закрывает
  // подложка под ним — та же картинка, растянутая по ширине (см. комментарий у разметки).
  render: { width: '100%', height: '100%' },
  renderBack: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0 },
  waiting: { alignItems: 'center', justifyContent: 'center' },
  waitingSpin: { position: 'absolute' },
  madeBadge: {
    position: 'absolute',
    right: 5,
    bottom: 5,
    width: 18,
    height: 18,
    borderRadius: radius.pill,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  cardNote: { ...type.micro, fontFamily: font.medium, color: color.muted, marginTop: 6 },
  // Тихая строка под лентой, а не плашка: новость про кап — оговорка к карточке, а не событие,
  // и рамка вокруг неё звучала бы как отказ. Тот же тон, что у погоды в шапке.
  frameNote: { ...type.micro, color: color.muted, paddingRight: space.gutter },
  cardPressed: { opacity: 0.82 },
  // Пунктир — язык «сюда можно положить», уже занятый на этом экране плиткой «+ новый шкаф»
  // (`WardrobeDrawerTile`) и пустым слотом композера: он отличает действие от содержимого.
  // Пунктирная коробка на всю ширину. Ужимать её до тихой строки пробовали 2026-09-08 ради места
  // под сетку — owner вернул коробку («кнопка раньше была лучше»); место сетке дали карточки
  // образов и слитый заголовок. Отдельной строкой под лентой, а не карточкой в ней: карточкой
  // вход дважды уезжал за правый край.
  composeRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    minHeight: 44,
    borderRadius: radius.btn,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: color.primarySoft,
  },
  composeRowText: { ...type.label, color: color.primaryDeep },

  // ---- «На сегодня» карточкой (D-170) ----
  dailyCard: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    padding: 10,
    borderRadius: radius.lg,
    backgroundColor: color.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
  },
  dailyStage: {
    width: DAILY_STAGE_W,
    height: DAILY_STAGE_H,
    borderRadius: radius.md,
    overflow: 'hidden',
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
  },
  dailyText: { flex: 1, gap: 4 },
  dailyTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  dailySub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },

  note: {
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    padding: space.md,
    gap: 10,
    alignItems: 'flex-start',
  },
  noteText: { ...type.body, fontSize: 15, lineHeight: 21 },
  noteBtn: {
    minHeight: 44,
    justifyContent: 'center',
    paddingHorizontal: 14,
    borderRadius: radius.btn,
    backgroundColor: color.btnBg,
  },
  noteBtnText: { ...type.label, color: '#ffffff' },
});
