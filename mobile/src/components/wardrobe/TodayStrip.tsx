import { memo, useEffect, useRef } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeIn, ReduceMotion } from 'react-native-reanimated';

import { Ionicons } from '@expo/vector-icons';

import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import { onWsMessage } from '../../ws/socket';
import { BUCKET_LABEL } from '../../lib/wardrobe';
import type { WardrobeBucket, WardrobePickerBucket } from '../../lib/wardrobe';
import { weatherLine } from '../../lib/weather';
import { color, dur, font, radius, space, type } from '../../theme';
import type { DailyLook, DailySlate, Look, TryOnModel, WeatherBadge } from '../../types/wardrobe';

import { LookStage } from './LookStage';
import { Img } from '../ui/Img';
import { Skeleton } from '../ui/Skeleton';

/** Что показать в открытом образе рядом с кадром: погода сейчас плюс вывод для этого образа. */
export interface LookHint {
  badge?: WeatherBadge | null;
  weather?: string | null;
  /** Образ дня: у него в просмотре появляется «Сохранить в мои образы». */
  daily?: boolean;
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
 * **Четыре состояния, а не три.** Четвёртое нашёл UX-гейт: скелет набран, а образов ноль, потому
 * что всё срезала погода. Оно достижимо ровно одним путём — шкаф из одних платьев в мороз (у
 * верха, низа, обуви, сумок и аксессуаров минимум кривой выше порога отсева, они не отсеиваются
 * никогда). Сказать там «добавь низ» значило бы соврать человеку, у которого с вещами всё в
 * порядке.
 */

// Ширина подобрана так, чтобы за тремя образами ВИДНЕЛСЯ край карточки «Собрать самой».
// На 118 она уезжала за экран целиком (20 отступа + 3×118 + 2×10 = 394 при ширине 390), и
// единственный выход на ручную сборку оказывался невидимым — а он тут главный запасной путь:
// не подошло предложенное, собери сама. Выглядывающий край и есть приглашение доскроллить.
// ВСЕ ТРИ образа слейта в кадре разом плюс край карточки-действия: 20 отступа + 3×106 + 2×10 =
// 358 при ширине экрана 390. Крупнее (140) влезали только два, и человек скроллил за третьим —
// хотя предложений ровно три, и сравнивать их надо взглядом, а не памятью.
// Пропорция кадра — та же, что отдаёт примерка (768×1376): фигура ложится без обрезки и полей.
const STAGE_W = 94;
const STAGE_H_PX = Math.round(STAGE_W * (1376 / 768));
const CARD_W = STAGE_W + 12;

// Свой образ рисуется коллажем на манекене — той же сценой, что плитка лукбука (D-119), а не
// кадром примерки. Пропорция у сцены своя (226×284), поэтому ширина у таких карточек другая:
// РОВНЯЕМ ПО ВЫСОТЕ, а не по ширине. Полный кадр на фигуре узкий, разложенный образ шире — это
// разные вещи по природе, и подгонять их под одну ширину значило бы одну из двух обрезать.
const OWN_W = Math.round(STAGE_H_PX * (226 / 284));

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
  /** Перечитать слейт: рендер образа доехал по вебсокету, и карточке нужна свежая ссылка. */
  onRendered: () => void;
  /** §3.3: на ком рендерить. `null` — ещё грузим; `chosen_url` пуст — человек не выбирал. */
  model: TryOnModel | null;
  /** Открыть экран выбора модели. Сам выбор живёт там (`ModelPickerScreen`), лента только зовёт. */
  onPickModel: () => void;
  /** `null` — ещё грузится. Пустой слейт от «не загрузился» отличается именно так. */
  slate: DailySlate | null;
  /** Свои сохранённые образы — те же, что в лукбуке, порядком «последние первыми» (сервер отдаёт
   *  `ORDER BY id DESC`). `null` — ещё грузятся.
   *
   *  Зачем они здесь (owner 2026-08-26: «мне не нравится, что в ленте нет моих же образов»): вся
   *  витрина отдавалась одной алгоритмической догадке, а собранное руками пряталось за ссылкой.
   *  Асимметрия реальная — человек не видит в гардеробе того, что сам же и сделал. */
  looks: Look[] | null;
  lookCount: number;
  looksKnown: boolean;
  onOpenLooks: () => void;
  /** Тап по своему образу — в конструктор, ровно как из лукбука: там он и переименовывается, и
   *  удаляется. Второй путь удаления из ленты не заводим — это те самые два похожих глагола
   *  рядом, от которых уже уходили. */
  onOpenOwnLook: (lookId: number) => void;
  /** Тап по карточке. `url` не пуст — открывать во весь экран; пуст — рендера ещё нет, и
   * смотреть не на что, ведём в конструктор. */
  onOpenLook: (lookId: number, url: string | null, hint?: LookHint) => void;
  onCompose: () => void;
  onAdd: (bucket: WardrobePickerBucket) => void;
}

/** «Верх» и «Низ» → «в категориях «Верх» и «Низ»». Списком через «и», а не запятыми: групп
 * максимум две, и запятая тут выглядела бы как обрезанное перечисление. */
function missingPhrase(groups: string[]): string {
  const names = groups
    .map((g) => BUCKET_LABEL[g as WardrobeBucket])
    .filter(Boolean)
    .map((n) => `«${n}»`);
  if (names.length === 0) return '';
  if (names.length === 1) return `в категории ${names[0]}`;
  return `в категориях ${names.slice(0, -1).join(', ')} и ${names[names.length - 1]}`;
}

export const TodayStrip = memo(function TodayStrip({
  slate,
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
}: TodayStripProps) {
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
  const waiting = looks.some((l) => !l.tryon_result_url);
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
  const hasCards = daily != null || own.length > 0;

  const seen = useRef<string | null>(null);
  const state =
    slate == null
      ? null
      : looks.length > 0
        ? 'ready'
        : missing.length > 0
          ? 'deficit'
          : weather != null
            ? 'weather_exhausted'
            : 'no_weather';
  useEffect(() => {
    if (state == null || seen.current === state) return;
    seen.current = state;
    track('client:daily_seen', { state, count: looks.length, own: own.length });
  }, [state, looks.length, own.length]);

  return (
    <View style={styles.wrap}>
      <View style={styles.head}>
        <View style={styles.headText}>
          {/* «Сегодня» здесь больше не стоит: с 2026-08-26 в ленте лежат и свои образы, собранные
              когда угодно, и заголовок про сегодняшний день начинал врать на второй карточке.
              Строка погоды ушла вместе с ним — она объясняет ОДНО предложение, а не архив, и
              теперь стоит подписью под первой карточкой, где ей и место. */}
          <Text style={styles.title}>Твои образы</Text>
        </View>
        <Pressable
          onPress={() => {
            haptics.tick();
            onOpenLooks();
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

      {slate == null && ownLooks == null ? (
        <View style={styles.reelPad}>
          {/* Один скелетон, а не три: образ дня теперь один (SLATE_SIZE=1, owner 2026-08-26).
              Три обещали бы витрину, которой на месте не окажется. */}
          <View style={styles.reelRow}>
            <Skeleton width={CARD_W} height={STAGE_H_PX + 34} rounded={radius.lg} />
          </View>
        </View>
      ) : hasCards ? (
        <>
          {/* Ветвление развязано (гейт UX 2026-08-26). Раньше «лента ИЛИ приглашение» решалось
              одним только слейтом, и в день, когда системе нечего предложить, вместе с её
              карточкой пропали бы и все собственные образы человека — экран сказал бы «добавь
              вещей» тому, у кого их полный шкаф. Теперь приглашение — строка ПОД лентой. */}
          <Reel
            daily={daily}
            own={own}
            onOpenLook={onOpenLook}
            onOpenOwnLook={onOpenOwnLook}
            weatherText={weatherText}
          />
          {/* Приглашение выбрать фигуру — ПОД лентой, а не вместо неё.
              Раньше оно ленту заменяло, и рассуждение было верным: «модель не выбрана — рендерить
              не на ком». Владелец это правило снял 2026-08-26: образ дня теперь рисуется всем, у
              кого он собирается, на средней фигуре, если своя не выбрана. С прежней веткой мы
              платили за кадр, который человек НИКОГДА не увидит, — причём именно тот человек,
              которого этот кадр и должен был привести в гардероб. */}
          {daily != null && model != null && model.chosen_url == null ? (
            <Invitation
              text="Образ показан на средней фигуре. Выбери свою, чтобы примерка была ближе к тебе"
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
          <Pressable
            onPress={() => {
              haptics.tick();
              track('client:tap', { target: 'daily_compose' });
              onCompose();
            }}
            style={({ pressed }) => [styles.composeRow, pressed ? styles.pressed : null]}
            accessibilityRole="button"
            accessibilityLabel="Собрать образ самой"
          >
            <Ionicons name="add" size={17} color={color.primaryDeep} />
            <Text style={styles.composeRowText}>Собрать образ самой</Text>
          </Pressable>
          {/* Свои образы есть, а сегодняшнего предложения нет. Тексты те же, что и когда лента
              пуста целиком: причина одна и та же, меняется только место — строкой под лентой, а
              не вместо неё. */}
          {/* `hidden` — не то же самое, что «нечего показать» (D-121). Человек сам убрал карточку;
              сказать ему после этого «в шкафу нет ничего подходящего» значило бы соврать, причём
              сразу после его собственного действия. */}
          {slate != null && daily == null && slate.hidden !== true ? (
            missing.length > 0 ? (
              <Invitation
                text={`Пока не хватает вещей ${missingPhrase(missing)}, чтобы собрать образ на сегодня`}
                action="Добавить"
                a11y="Добавить вещь"
                target="daily_add"
                onPress={() => onAdd(missing[0] as WardrobePickerBucket)}
              />
            ) : (
              <Nothing hasWeather={weather != null} onCompose={onCompose} />
            )
          ) : null}
        </>
      ) : missing.length > 0 ? (
        <Invitation
          text={`Пока не хватает вещей ${missingPhrase(missing)}, чтобы собрать образ`}
          action="Добавить"
          a11y="Добавить вещь"
          target="daily_add"
          onPress={() => onAdd(missing[0] as WardrobePickerBucket)}
        />
      ) : (
        <Nothing hasWeather={weather != null} onCompose={onCompose} />
      )}
    </View>
  );
});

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
            onPress={() => {
              haptics.tick();
              track('client:tap', { target: 'daily_look_open' });
              onOpenLook(daily.id, daily.tryon_result_url ?? null, {
                badge: daily.weather_badge ?? null,
                weather: weatherText,
                daily: true,
              });
            }}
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
                <Img uri={daily.tryon_result_url} style={styles.render} />
                {/* Единственный видимый сигнал «это генерация, а не буквальное фото». На шторке
                    примерки человек сам нажал кнопку и знает, что смотрит; ленту видят мельком,
                    и без метки рендер читался бы как снимок (гейт UX). Меткой «это сегодняшнее»
                    искорка НЕ работает и работать не может: она стоит на любой карточке с
                    примеркой, включая собранные руками. */}
                <View style={styles.madeBadge} pointerEvents="none">
                  <Ionicons name="sparkles" size={10} color={color.onAccent} />
                </View>
              </View>
            ) : (
              // Цепочка идёт от минуты до трёх. Вырезки здесь показывать нельзя (владелец их
              // забраковал), пустоту тоже: первое открытие каждый день выглядело бы сломанным.
              // Спиннер поверх скелета добавляет то единственное, чего скелету не хватает на
              // трёхминутной операции: признак, что работа ИДЁТ, а не встала.
              <View style={[styles.stage, styles.waiting]}>
                <Skeleton width={STAGE_W} height={STAGE_H_PX} rounded={radius.md} />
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
      {/* Приглашение, а не стена. «Шкаф слишком пуст» — главная жалоба на конкурентов; здесь
          названа конкретная нехватка, и обещания числа образов НЕТ: счётчик, который потом не
          сойдётся, убивает доверие не медленнее кардигана при +30. */}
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

function Nothing({ hasWeather, onCompose }: { hasWeather: boolean; onCompose: () => void }) {
  return (
    <View style={styles.note}>
      <Text style={styles.noteText}>
        {hasWeather
          ? // Четвёртое состояние: вещи есть, скелет набран, всё срезала погода. Кнопки «добавь
            // категорию» здесь НЕТ намеренно — предикат дефицита погоду не знает и не может
            // назвать, чего именно не хватило. Пустота без действия честнее фальшивой кнопки.
            'В шкафу пока нет ничего подходящего под такую погоду'
          : 'Пока нечего предложить — собери образ сама'}
      </Text>
      {hasWeather ? null : (
        <Pressable
          onPress={() => {
            haptics.tick();
            onCompose();
          }}
          style={({ pressed }) => [styles.noteBtn, pressed ? styles.pressed : null]}
          accessibilityRole="button"
          accessibilityLabel="Собрать образ"
        >
          <Text style={styles.noteBtnText}>Собрать</Text>
        </Pressable>
      )}
    </View>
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
  card: { width: CARD_W, alignItems: 'center' },
  ownCard: { width: OWN_W, alignItems: 'center' },
  stage: { width: STAGE_W, height: STAGE_H_PX },
  ownStage: { width: OWN_W, height: STAGE_H_PX, alignItems: 'center', justifyContent: 'center' },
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
  render: {
    width: STAGE_W,
    height: STAGE_H_PX,
    borderRadius: radius.md,
    backgroundColor: color.surface,
  },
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
  cardPressed: { opacity: 0.82 },
  // Пунктир — язык «сюда можно положить», уже занятый на этом экране плиткой «+ новый шкаф»
  // (`WardrobeDrawerTile`) и пустым слотом композера: он отличает действие от содержимого.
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
