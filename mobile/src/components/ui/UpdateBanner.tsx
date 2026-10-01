import { Ionicons } from '@expo/vector-icons';
import { useEffect, useState } from 'react';
import { checkAppUpdate, openStore } from '../../lib/appUpdate';
import { track } from '../../lib/telemetry';
import { setBannerEligible, useBannerShown } from '../../store/bannerReveal';
import { color } from '../../theme';
import { BannerSlot } from './BannerSlot';
import { FeedBanner } from './FeedBanner';

/**
 * «Вышла новая версия» — обе платформы, кнопка ведёт в магазин (owner 2026-07-30 → 2026-08-31).
 *
 * Тон осознанно тихий: это не авария и не блокер — приложение продолжает работать, просто
 * перестанет получать обновления по воздуху. Поэтому плашка, а не модалка: она не крадёт
 * первый экран и не требует реакции немедленно.
 *
 * ⚠️ ЗАКРЫТЬ ЕЁ НЕЛЬЗЯ (owner 2026-08-31), и это не недосмотр. Крестик тут был вреден: отложенное
 * обновление означает установку, отрезанную от OTA НАВСЕГДА — то есть человек одним касанием
 * убирал единственный сигнал о том, что его приложение больше не чинится. Плашка висит, пока
 * версия действительно старая; поставил новую — исчезла сама. Выключатель есть, но серверный:
 * пустой `APP_UPDATE_<PLATFORM>_VERSION` гасит её у всех разом.
 *
 * iOS теперь тоже показывает её: магазин про обновление знает, но человек об этом узнаёт, только
 * когда сам откроет App Store, а автообновление часто выключено или ограничено Wi-Fi.
 *
 * С 2026-10-01 (D-172) плашка въезжает после ~10 с листания, а не висит с первого кадра, и
 * нажимается целиком, как плашка уведомлений: одна семья, одно поведение.
 *
 * Текст («Данные и баллы сохранятся») остаётся верным и для магазина: обновление поверх
 * установки ничего не стирает.
 */
export function UpdateBanner(): React.JSX.Element | null {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    void checkAppUpdate().then((upd) => {
      if (alive && upd) setUrl(upd.url);
    });
    return () => {
      alive = false;
    };
  }, []);

  // D-172: въезд после ~10 с листания, в покое колоды (`store/bannerReveal.ts`).
  useEffect(() => {
    setBannerEligible('update', url != null);
  }, [url]);
  const shown = useBannerShown('update') && url != null;

  return (
    <BannerSlot shown={shown}>
      {url ? (
        <FeedBanner
          tone="give"
          icon={<Ionicons name="arrow-down-circle-outline" size={18} color={color.giveDeep} />}
          title="Вышла новая версия"
          // Одна мысль (owner 2026-08-31): длинный текст рвался на три строки и налезал на
          // кнопку. Оставлено то единственное, что снимает страх ставить поверх — про сохранность.
          body="Данные и баллы сохранятся"
          cta="Обновить"
          onPress={() => {
            // D-172: до 01.10 тапы этой плашки не считались вовсе — проверить гипотезу владельца
            // («висит всегда, не тыкают») было не на чем.
            track('client:tap', { target: 'update_banner' });
            void openStore(url);
          }}
          accessibilityLabel="Вышла новая версия. Данные и баллы сохранятся"
          accessibilityHint="Откроет магазин приложений"
        />
      ) : null}
    </BannerSlot>
  );
}
