import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useState } from 'react';
import {
  FlatList,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getLooks } from '../../api/wardrobe';
import { Button } from '../../components/ui/Button';
import { LookStage } from '../../components/wardrobe/LookStage';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { haptics } from '../../lib/haptics';
import { gridTileWidth } from '../../lib/narrowLayout';
import type { RootStackParamList } from '../../navigation/types';
import { color, font, radius, shadow, space } from '../../theme';
import type { Look } from '../../types/wardrobe';

function pluralItems(n: number): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return `${n} вещь`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return `${n} вещи`;
  return `${n} вещей`;
}

/** Лукбук (Ателье): 2-колоночная галерея плит с compact-сценами. «Собрать образ» НЕ создаёт лук на
 * сервере — композер открывается в draft-режиме и создаёт его лениво при первом размещении, так что
 * «трупов» (пустых безымянных луков) больше не рождается; старые прячем из выдачи.
 *
 * D-119: СОРТ КАРТОЧКИ ОДИН. Раньше их было два: примеренный образ показывался самим фотокадром
 * примерки, остальные — коллажем. Отсюда шли обе беды сразу.
 *
 * Первая — видимая: у кадра высоту задавала пропорция 768×1376, у коллажа его содержимое, и ряд из
 * двух плиток не сходился по низу (владелец: «карточки разные»). Второй сорт карточки не «плохо
 * настроен», его нечем было привести к первому — это разные способы мерить высоту.
 *
 * Вторая — смысловая: лукбук — это список СОБРАННЫХ образов, и вещи в нём человек узнаёт по своим
 * же вещам. Фотокадр примерки отвечает на другой вопрос («как это на мне»), и ему место внутри
 * образа, где рядом есть переключатель. Метка «Примерен» на карточке остаётся: она и была
 * ответом на инцидент 2026-08-01, и снимать её нельзя.
 */

/** Ширина плитки: экран минус поля минус зазор колонки, пополам. Считается здесь, а не внутри
 *  сцены: сцена не знает, в какую колонку её положили, а высота плитки обязана быть общей.
 *
 *  M-04: раньше `TILE_W` считался ОДИН РАЗ на импорте модуля, через `Dimensions.get('window')`.
 *  Снимок берётся при старте приложения и живёт вечно — в леттербокс-окне (Android вписывает
 *  портретный лок в повёрнутый экран, ~194 dp) лукбук продолжал раскладывать плитки по 187 dp,
 *  и вторая колонка уезжала за край. Теперь размер считается из живой ширины окна; формула та
 *  же, поэтому на телефоне в портрете плитки прежние до пикселя. */
const COLUMN_GAP = 14;
/** Пропорция сцены. Высота плитки — из неё, а не из содержимого: одинакова у всех образов,
 *  поэтому ряд сходится по низу и скелетон загрузки может её знать заранее. */
const TILE_RATIO = 284 / 226;
export function LooksScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const insets = useSafeAreaInsets();
  const { width: winW } = useWindowDimensions();
  const tileW = gridTileWidth(winW, space.gutter, COLUMN_GAP, 2);
  const tileH = Math.round(tileW * TILE_RATIO);
  const [looks, setLooks] = useState<Look[] | null>(null);
  const [loadError, setLoadError] = useState(false);

  const load = useCallback(() => {
    setLoadError(false);
    getLooks()
      .then((ls) => setLooks(ls.filter((l) => l.items.length > 0 || (l.title ?? '') !== '')))
      // Честная ошибка вместо фальшивого «Собери образ» (critique P1); фейл рефетча — тихий.
      .catch(() => setLooks((prev) => (prev == null ? (setLoadError(true), null) : prev)));
  }, []);

  // Reload on focus — a look edited in the composer reflects its new items/title on return.
  useFocusEffect(load);

  const create = useCallback(() => {
    haptics.tick();
    nav.navigate('LookComposer', {}); // draft — сервер не трогаем до первой вещи
  }, [nav]);

  const empty = looks != null && looks.length === 0;

  return (
    <Screen title="Образы" onBack={() => nav.goBack()}>
      <View style={styles.body}>
        {looks == null && loadError ? (
          <View style={styles.emptyWrap}>
            <Text style={styles.emptyTitle}>Не получилось загрузить</Text>
            <Text style={styles.emptyBody}>Проверь связь и попробуй ещё раз.</Text>
            <View style={styles.retryWrap}>
              <Button label="Повторить" onPress={load} />
            </View>
          </View>
        ) : looks == null ? (
          <View style={styles.loading}>
            {/* Скелетон ростом с плитку. Пока сортов карточки было два, «правильной» высоты у него
                не существовало вовсе, и он честно не совпадал ни с одним. */}
            <View style={styles.loadRow}>
              <Skeleton height={tileH} rounded={radius.lg} style={styles.loadCell} />
              <Skeleton height={tileH} rounded={radius.lg} style={styles.loadCell} />
            </View>
          </View>
        ) : empty ? (
          <View style={styles.emptyWrap}>
            <Text style={styles.emptyTitle}>Собери образ</Text>
            <Text style={styles.emptyBody}>
              Составь наряд из вещей гардероба — верх, низ, обувь и аксессуары. Потом примеришь его
              целиком.
            </Text>
          </View>
        ) : (
          <FlatList
            data={looks}
            style={styles.list}
            keyExtractor={(l) => String(l.id)}
            numColumns={2}
            columnWrapperStyle={styles.column}
            contentContainerStyle={[styles.listContent, { paddingBottom: insets.bottom + 108 }]}
            showsVerticalScrollIndicator={false}
            renderItem={({ item, index }) => (
              <Pressable
                style={({ pressed }) => [
                  styles.card,
                  { width: tileW, transform: [{ rotate: `${index % 2 ? 1 : -1}deg` }] },
                  pressed ? styles.cardPressed : null,
                ]}
                onPress={() => nav.navigate('LookComposer', { lookId: item.id })}
                accessibilityRole="button"
                accessibilityLabel={
                  item.tryon_result_url
                    ? `${item.title ?? 'Образ без названия'}, примерен`
                    : (item.title ?? 'Образ без названия')
                }
              >
                {/* Метки «Примерен» здесь БОЛЬШЕ НЕТ (owner 2026-08-26): «убери чип примерки
                    вообще». Метку когда-то добавили как починку инцидента 2026-08-01 — человек не
                    видел, что оплаченный кадр никуда не делся, и платил второй раз. Снимать её
                    можно было только потому, что кадр теперь открывается ВНУТРИ образа сразу, без
                    лишнего тапа (D-119). Единственный оставшийся след — метка для скринридера ниже:
                    она невидима, места не занимает и остаётся единственным способом узнать из
                    списка, что примерка уже куплена. */}
                <View style={[styles.cardStage, { width: tileW, height: tileH }]}>
                  <LookStage
                    items={item.items}
                    compact
                    width={tileW}
                    mannequin={item.mannequin}
                  />
                </View>
                <Text style={styles.cardTitle} numberOfLines={1}>
                  {item.title ?? 'Без названия'}
                </Text>
                <Text style={styles.cardCount}>{pluralItems(item.items.length)}</Text>
              </Pressable>
            )}
          />
        )}

        {/* Плавающая графит-пилюля — единый паттерн CTA гардероба (Ателье). */}
        <View
          style={[styles.pillWrap, { paddingBottom: Math.max(insets.bottom, space.md) }]}
          pointerEvents="box-none"
        >
          <Pressable
            onPress={create}
            style={({ pressed }) => [styles.pill, pressed ? styles.pillPressed : null]}
            accessibilityRole="button"
            accessibilityLabel="Собрать образ"
          >
            <Text style={styles.pillText}>+ Собрать образ</Text>
          </Pressable>
        </View>
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { flex: 1 },
  loading: { paddingHorizontal: space.gutter, paddingTop: 8 },
  loadRow: { flexDirection: 'row', gap: COLUMN_GAP },
  loadCell: { flex: 1 },
  list: { flex: 1 },
  listContent: { padding: space.gutter, gap: 16 },
  column: { gap: COLUMN_GAP },
  card: { gap: 6 }, // ширина — из живой ширины окна (см. gridTileWidth)
  cardPressed: { opacity: 0.85 },
  // Плита ровно в размер сцены: сцена сама занимает всю плитку, и обёртке нечего добавлять,
  // кроме фона, рамки и угла. Размер задан числом, а не содержимым, — в этом вся правка.
  cardStage: {
    // width/height приходят из компонента: они зависят от живой ширины окна.
    position: 'relative',
    overflow: 'hidden',
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
  },
  cardTitle: { fontFamily: font.bold, fontSize: 15, color: color.ink, paddingHorizontal: 4 },
  cardCount: {
    fontFamily: font.regular,
    fontSize: 13,
    color: color.muted,
    paddingHorizontal: 4,
    paddingBottom: 2,
  },
  emptyWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: 10,
  },
  emptyTitle: {
    fontFamily: font.display,
    fontSize: 22,
    letterSpacing: -0.5,
    color: color.ink,
    textAlign: 'center',
  },
  emptyBody: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
  },
  retryWrap: { alignSelf: 'stretch', marginTop: 12 },
  pillWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
  },
  pill: {
    minHeight: 52,
    paddingHorizontal: 28,
    borderRadius: radius.pill,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
    ...shadow.float,
  },
  pillPressed: { backgroundColor: color.btnBgHover },
  pillText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
});
